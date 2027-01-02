"""Приёмка по ТЗ «53 проблемы экономики»: M11–M19 и L1–L8.

Каждый тест проверяет критерий «Тесты и приёмка» пункта и, где он есть, сценарий матрицы 8.2.
Падение теста = дефект кода (тесты не помечены xfail/skip намеренно).
"""
import asyncio
import os
import re
import sys
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI, HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tzkit import rs, assert_no_negatives  # noqa: E402

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND.parent
UTC = timezone.utc


# ─────────────────────────── общие помощники ───────────────────────────
async def fund(db, name, units, asset="real"):
    from core import wallet
    await db.wallet_accounts.insert_one({"_id": wallet.key("account", name, asset), "account": name,
                                         "asset": asset, "available": units})


async def account(db, name, asset="real"):
    row = await db.wallet_accounts.find_one({"account": name, "asset": asset})
    return (row or {}).get("available", 0)


def lot(key, seller, price=0.003, amount=100, created="2026-12-17T00:00:00+00:00", resource="energy"):
    return {"id": key, "status": "active", "resource_type": resource, "seller_id": seller,
            "price_per_unit": price, "amount": amount, "created_at": created}


def tasks_app(db, uid="u", admin=None):
    from routes.tasks import create_tasks_router
    app = FastAPI()
    routers = create_tasks_router(db, lambda: SimpleNamespace(id=uid), lambda: admin or SimpleNamespace(id="adm"))
    app.include_router(routers[0])
    app.include_router(routers[1])
    return app


def client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
def recipes_restore(monkeypatch):
    """Опубликованные версии рецептов меняют общие таблицы процесса — вернуть их после теста."""
    import business_config as bc
    from core import recipe_versions
    saved = deepcopy((bc.BUSINESS_LEVELS, bc.UPGRADE_COSTS_TABLE, bc.DURABILITY_OVERRIDES))
    monkeypatch.setattr(recipe_versions, "_loaded", None)
    yield recipe_versions
    recipe_versions.install(saved)


# ═══════════════════════════════ M11 ═══════════════════════════════
def _max_stack_effects(monkeypatch, crit_hit):
    """Самый сильный легальный набор: T3 «Нейро-ядро» + «Фишка удачи», альянс +5 %, патрон «Стахановец»,
    скин с максимальным процентом (skin_perks.MAX_PCT) на выпуск и на расход."""
    import skin_perks
    from core import production as p
    from routes.buffs import RESOURCE_BUFFS
    monkeypatch.delenv("GRAM_PRODUCTION_CAPS", raising=False)
    cfg = p.configuration({}, False)
    now = datetime(2026, 12, 18, 12, tzinfo=UTC)
    pct = Decimal(str(skin_perks.MAX_PCT)) / 100
    monkeypatch.setattr(skin_perks, "skin_buffs", lambda user, business=None, wearing=None: [
        {"effect_type": "production_multiplier", "effect_value": float(1 + pct)},
        {"effect_type": "consumption_multiplier", "effect_value": float(1 - pct)}])
    buffs = []
    for key in ("neuro_core", "luck_chip"):
        d = RESOURCE_BUFFS[key]
        buffs.append({"resource_id": key, "effect_type": d["effect_type"], "effect_value": d["effect_value"],
                      "activated_at": (now - timedelta(hours=1)).isoformat(),
                      "expires_at": (now + timedelta(days=1)).isoformat()})
    user = {"id": "u", "active_resource_buffs": buffs, "alliance_effects": {"production_multiplier": 1.05}}
    business = {"id": "b", "business_type": "helios", "level": 1}
    patron = p.patron_buff(business, None, {"patron_buff": "stakhanovets"}, cfg, now)
    effects = p.effective_buffs(user, business, patron, cfg, now)
    return p, cfg, effects, now, user, business, patron


@pytest.mark.tz("M11")
def test_m11_caps_hold_for_strongest_stack_in_default_configuration(monkeypatch):
    """Кандидаты ТЗ: выпуск ≤1,3× базы, входы ≥0,8×, crit ≤10 %. Проверяем ровно тот выбор, который делает
    production_batch.plan_business (capped if cfg['enforce_caps'] else legacy) в конфигурации по умолчанию."""
    p, cfg, effects, *_ = _max_stack_effects(monkeypatch, False)
    for seed in (f"run-{i}" for i in range(200)):
        capped = p.modifiers(effects, seed, "b", capped=True)
        legacy = p.modifiers(effects, seed, "b", capped=False)
        out, cost, chance = capped if cfg["enforce_caps"] else legacy
        assert out <= p.MAX_OUTPUT, f"выпуск {out}× > 1,3× (caps_applied={cfg['enforce_caps']})"
        assert cost >= p.MIN_INPUT, f"входы {cost}× < 0,8× (caps_applied={cfg['enforce_caps']})"
        assert chance <= p.MAX_CRIT


@pytest.mark.tz("M11")
def test_m11_plan_business_records_capped_effects(monkeypatch):
    """Через настоящий план тика: production_effects, сохраняемые на бизнесе, не превышают caps."""
    from core import production_batch as pb
    p, cfg, effects, now, user, business, patron = _max_stack_effects(monkeypatch, False)
    business.update(status="active", durability=100, last_tick=(now - timedelta(minutes=1)).isoformat(),
                    shift_ends_at=(now + timedelta(hours=5)).isoformat())
    user["resources"] = {"biomass": 1000}
    fields, stats, events, notes = {}, {"cap_differences": 0, "tax": 0.0, "maintenance": 0.0}, [], []
    try:
        pb.plan_business(business, user, fields, patron, 10_000, 0,
                         {"_id": "period", "as_of": now.isoformat(), "seed": "seed"}, cfg, stats, events, notes)
    except (KeyError, TypeError):
        pass  # остаток плана требует полного окружения тика; effects уже записаны выше
    fx = fields["production_effects"]
    assert fx["output"] <= float(p.MAX_OUTPUT), fx
    assert fx["inputs"] >= float(p.MIN_INPUT), fx


@pytest.mark.tz("M11")
def test_m11_buff_expires_and_restart_does_not_extend(monkeypatch):
    from core import production as p
    from routes.buffs import RESOURCE_BUFFS
    monkeypatch.delenv("GRAM_PRODUCTION_CAPS", raising=False)
    cfg = p.configuration({}, False)
    start = datetime(2026, 12, 1, tzinfo=UTC)
    d = RESOURCE_BUFFS["neuro_core"]
    # «перезапуск» записал expires_at на месяц вперёд — срок всё равно считается от activated_at
    user = {"id": "u", "active_resource_buffs": [{"resource_id": "neuro_core", "effect_type": d["effect_type"],
            "effect_value": d["effect_value"], "activated_at": start.isoformat(),
            "expires_at": (start + timedelta(days=30)).isoformat()}]}
    biz = {"id": "b", "business_type": "helios", "level": 1}
    live = p.effective_buffs(user, biz, {}, cfg, start + timedelta(days=1))
    assert live.output == Decimal(str(d["effect_value"]))
    after = p.effective_buffs(user, biz, {}, cfg, start + timedelta(days=d["duration_days"], seconds=1))
    assert after.output == 1 and after.expires_at is None


# ═══════════════════════════════ M12 ═══════════════════════════════
@pytest.mark.tz("M12")
def test_m12_snapshot_api_reference_willy_tick_match():
    import business_config as bc
    from server_parts import server
    from core import production
    from willy.seed import generated
    answers = {a["key"]: a["text"] for a in generated()}
    cfg = production.configuration({}, False)
    assert set(bc.BUSINESSES) == set(bc.BUSINESS_LEVELS)

    async def verify():
        summary = await server.get_economy_config()
        matrix = {e["business_type"]: e for e in bc.get_business_config_matrix()}
        for key in bc.BUSINESS_LEVELS:
            api = await server.get_business_levels(key)
            for row in matrix[key]["levels"]:
                lvl = row["level"]
                tick = production.recipe_for({"business_type": key, "level": lvl}, cfg)
                src = bc.get_consumption_breakdown(key, lvl)
                assert tick["output"] == row["production"] == api["levels"][lvl]["production"]["raw"]
                # матрица админки показывает объединение входов всех уровней: сравниваем ненулевые
                assert {r: q for r, q in row["consumption"].items() if q} == src == tick["inputs"] \
                    == api["levels"][lvl]["consumption"]["breakdown"], (key, lvl)
            l1 = bc.get_consumption_breakdown(key, 1)
            assert summary["businesses"][key]["consumes"] == bc.BUSINESSES[key]["consumes"] == l1
            for res, qty in l1.items():
                assert f"({qty} в сутки)" in answers["biz:" + key], key
    asyncio.run(verify())


@pytest.mark.tz("M12")
@pytest.mark.parametrize("patch", [
    {"consumption": {"1": {"unknown_res": 5}}},
    {"consumption": {"1": {"biomass": -3}}},
    {"production": {"11": 5}},
    {"production": {"1": 0}},
    {"storage": {"2": "NaN"}},
])
def test_m12_invalid_config_blocks_publication(recipes_restore, patch):
    import business_config as bc
    versions = recipes_restore

    async def run(db):
        await versions.sync(db, bootstrap=True)
        before = bc.get_business_config_entry("helios")
        with pytest.raises(HTTPException) as exc:
            await versions.publish(db, "admin", 0, "helios", patch)
        assert exc.value.status_code in (404, 409, 422)
        assert (await db.recipe_head.find_one({"_id": "active"}))["version"] == 0
        assert await db.recipe_versions.count_documents({}) == 1
        assert bc.get_business_config_entry("helios") == before
    rs(run)


@pytest.mark.tz("M12")
def test_m12_invalid_table_blocks_start():
    import business_config as bc
    table = deepcopy(bc.BUSINESS_LEVELS["helios"])
    del table["production"][7]
    with pytest.raises(ValueError):
        bc.validate_recipe("helios", table)
    table = deepcopy(bc.BUSINESS_LEVELS["helios"])
    table["consumption"][3] = {"biomass": -1}
    with pytest.raises(ValueError):
        bc.validate_recipe("helios", table)


@pytest.mark.tz("M12", "M14")
def test_m12_published_recipe_reaches_stored_willy_answers(recipes_restore):
    """После публикации рецепта Вилли (ответы хранятся в willy_answers) показывает тот же расход, что API и тик."""
    import business_config as bc
    from willy import seed as wseed
    versions = recipes_restore

    async def run(db):
        await versions.sync(db, bootstrap=True)
        await wseed.seed(db)
        old = bc.get_consumption_breakdown("helios", 1)["biomass"]
        await versions.publish(db, "admin", 0, "helios", {"consumption": {"1": {"biomass": old + 7}}})
        assert bc.get_consumption_breakdown("helios", 1)["biomass"] == old + 7
        stored = await db.willy_answers.find_one({"key": "biz:helios"})
        assert f"({old + 7} в сутки)" in stored["text"], stored["text"]
    rs(run)


# ═══════════════════════════════ M13 ═══════════════════════════════
def _startable(stock):
    import business_config as bc
    out = []
    for key in bc.BUSINESS_LEVELS:
        if bc.BUSINESSES[key]["tier"] == 2 and all(r in stock for r in bc.get_consumption_breakdown(key, 1)):
            out.append(key)
    return out


@pytest.mark.tz("M13")
def test_m13_no_direct_chips_repair_kits_cycle():
    import business_config as bc
    chips = bc.get_consumption_breakdown("chips_factory", 1)
    kits = bc.get_consumption_breakdown("repair_shop", 1)
    assert not ("repair_kits" in chips and "chips" in kits)


@pytest.mark.tz("M13")
def test_m13_pair_starts_on_t1_inputs_with_zero_chips_and_kits():
    """ТЗ: при нулевом запасе обоих товаров минимум один бизнес пары запускается на T1 inputs."""
    import business_config as bc
    t1 = {r for r, m in bc.RESOURCE_TYPES.items() if m.get("tier") == 1}
    pair = {k: bc.get_consumption_breakdown(k, 1) for k in ("chips_factory", "repair_shop")}
    assert any(set(inputs) <= t1 for inputs in pair.values()), pair


@pytest.mark.tz("M13")
def test_m13_cold_market_has_start_path_without_counterparty():
    """ТЗ: «Обеспечить один путь старта без работающего контрагента». Только T1 на рынке — хоть один T2 стартует,
    и выпуск этого T2 реально нужен другому бизнесу (спрос не исчез)."""
    import business_config as bc
    t1 = {r for r, m in bc.RESOURCE_TYPES.items() if m.get("tier") == 1}
    starters = _startable(t1)
    assert starters, "все T2 требуют другой T2 — пустой рынок блокирует второй эшелон"
    produced = {bc.BUSINESSES[k]["produces"] for k in starters}
    consumers = {r for k in bc.BUSINESS_LEVELS for r in bc.get_consumption_breakdown(k, 1)}
    assert produced & consumers


@pytest.mark.tz("M13")
def test_m13_plan_cycle_starts_repair_shop_on_t1_stock_only():
    """Тот же критерий через планировщик смены: склад только с T1, chips и repair_kits = 0."""
    import business_config as bc
    from core import production as p
    cfg = p.configuration({}, False)
    stock = {r: 100_000 for r, m in bc.RESOURCE_TYPES.items() if m.get("tier") == 1}
    reasons = {}
    for key in ("chips_factory", "repair_shop"):
        biz = {"id": key, "business_type": key, "level": 1}
        cycle = p.plan_cycle(biz, dict(stock), p.recipe_for(biz, cfg), 60 * p.MINUTE_US, p.ONE, p.ONE, 10**12)
        reasons[key] = (cycle.produced, cycle.reason)
    assert any(prod > 0 for prod, _ in reasons.values()), reasons


# ═══════════════════════════════ M14 ═══════════════════════════════
@pytest.mark.tz("M14")
def test_m14_two_workers_same_version_restart_and_rollback(recipes_restore):
    import business_config as bc
    versions = recipes_restore
    base = bc.get_production("helios", 1)

    async def run(db):
        assert await versions.sync(db, bootstrap=True) == 0
        # worker A публикует; worker B ещё держит версию 0 в памяти
        assert await versions.publish(db, "admin-a", 0, "helios", {"production": {"1": base + 11}}) == 1
        stale_b = (db.name, 0)
        versions._loaded = stale_b
        versions.install(deepcopy(versions.BASE))
        assert bc.get_production("helios", 1) == base
        from core import production_tick
        await production_tick._configuration(db)           # тик worker B синхронизирует версию
        assert versions._loaded == (db.name, 1)
        assert bc.get_production("helios", 1) == base + 11
        # перезапуск: память пуста — версия читается из MongoDB
        versions._loaded = None
        versions.install(deepcopy(versions.BASE))
        assert await versions.sync(db, bootstrap=True) == 1
        assert bc.get_production("helios", 1) == base + 11
        # конкурентная публикация на одной версии — принимается одна
        res = await asyncio.gather(*(versions.publish(db, "a", 1, "helios", {"production": {"1": base + n}})
                                     for n in (21, 22, 23, 24, 25)), return_exceptions=True)
        assert sum(r == 2 for r in res) == 1
        assert all(getattr(r, "status_code", 0) == 409 for r in res if r != 2)
        # rollback восстанавливает версию 1 как новую версию 3
        assert await versions.publish(db, "admin", 2, restore=1) == 3
        assert bc.get_production("helios", 1) == base + 11
        row = await db.recipe_versions.find_one({"_id": 3})
        assert row["restored_from"] == 1 and row["updated_by"] == "admin" and row["created_at"]
    rs(run)


@pytest.mark.tz("M14")
def test_m14_api_middleware_syncs_published_version(recipes_restore, monkeypatch):
    """Любой /api/ запрос другого worker'а подхватывает активную версию (middleware recipe_sync)."""
    import business_config as bc
    from server_parts import server
    versions = recipes_restore
    base = bc.get_production("helios", 1)

    async def run(db):
        monkeypatch.setattr(server, "db", db)
        await versions.sync(db, bootstrap=True)
        await versions.publish(db, "admin", 0, "helios", {"production": {"1": base + 5}})
        versions._loaded = (db.name, 0)
        versions.install(deepcopy(versions.BASE))
        monkeypatch.setattr(server.app.state, "recipe_sync", True, raising=False)
        async with client(server.app) as api:
            r = await api.get(f"/api/economy/business-levels/helios")
        assert bc.get_production("helios", 1) == base + 5, r.status_code
    rs(run)


# ═══════════════════════════════ M15 ═══════════════════════════════
async def _b2b_world(db, pct=100):
    await db.b2b_partners.insert_one({"id": "p", "partner_code": "pc", "yield_percent": pct, "sales_percent": pct,
                                      "telegram_user_id": "777", "username": "partner"})
    await db.users.insert_many([
        {"id": "pa", "telegram_chat_id": "777", "b2b_is_partner": True, "b2b_partner_ref_id": "p"},
        {"id": "ref", "b2b_partner_id": "p"},
        {"id": "alt", "b2b_partner_id": "p"},
        {"id": "buyer"}])


@pytest.mark.tz("M15")
def test_m15_yield_never_exceeds_collected_commission():
    import b2b_partners as b2b

    async def run(db):
        await _b2b_world(db, pct=100)
        paid = await b2b.credit_yield(db, "ref", 1.0, 0.07, "buyer")
        assert 0 < paid <= 0.07
        assert (await db.b2b_partners.find_one({}))["earn_total"] <= 0.07
    rs(run)


@pytest.mark.tz("M15")
def test_m15_linked_buyer_and_seller_create_no_income():
    import b2b_partners as b2b

    async def run(db):
        await _b2b_world(db)
        await db.user_devices.insert_many([{"user_id": "ref", "kind": "id", "dev": "D1"},
                                           {"user_id": "buyer", "kind": "id", "dev": "D1"}])
        assert await b2b.credit_yield(db, "ref", 1.0, 0.07, "buyer") == 0
        assert not await db.b2b_earnings.count_documents({})
    rs(run)


@pytest.mark.tz("M15")
def test_m15_partner_alt_account_creates_no_income():
    """Покупатель — второй аккаунт самого партнёра (общее устройство с его игровым аккаунтом)."""
    import b2b_partners as b2b

    async def run(db):
        await _b2b_world(db, pct=10)
        await db.user_devices.insert_many([{"user_id": "pa", "kind": "id", "dev": "D9"},
                                           {"user_id": "alt", "kind": "id", "dev": "D9"}])
        land = await b2b.credit_land_sale(db, "alt", 1.0)
        yld = await b2b.credit_yield(db, "ref", 1.0, 0.07, "alt")
        assert land == 0 and yld == 0, (land, yld)
        assert not await db.b2b_earnings.count_documents({})
    rs(run)


@pytest.mark.tz("M15")
def test_m15_payout_has_period_cap():
    """ТЗ: cap на программу/период/пользователя. 1000 одинаковых событий не дают неограниченный доход."""
    import b2b_partners as b2b

    async def run(db):
        await _b2b_world(db, pct=50)
        for i in range(200):
            await db.users.insert_one({"id": f"b{i}"})
        total = 0.0
        for i in range(200):
            total += await b2b.credit_yield(db, "ref", 1.0, 0.07, f"b{i}")
        per_event = 0.07
        assert total < per_event * 200, "нет лимита выплат партнёру за период/программу"
    rs(run)


# ═══════════════════════════════ M16 / L7 ═══════════════════════════════
async def _task_world(db, monkeypatch, energy=1000):
    import core.notify
    monkeypatch.setattr(core.notify, "notify_user", AsyncMock())
    await db.operation_receipts.create_index("actor")
    await db.users.insert_one({"id": "u", "resources": {"energy": energy}, "bonus_balance": 0})
    await db.tasks.insert_one({"id": "t", "action_type": "partner_quest", "reward_city": 10,
                               "reward_resources": {"energy": 2}, "quest_kind": "local", "active": True})


@pytest.mark.tz("M16", "L7")
def test_m16_l7_twenty_verifies_full_warehouse_then_free(monkeypatch):
    async def run(db):
        await _task_world(db, monkeypatch)
        async with client(tasks_app(db)) as api:
            full = await asyncio.gather(*(api.post("/api/tasks/t/verify") for _ in range(20)))
            assert all(r.status_code == 409 for r in full), {r.status_code for r in full}
            detail = full[0].json()["detail"]
            assert detail["code"] == "warehouse_full" and detail["need"] > detail["free"]   # UI: причина
            u = await db.users.find_one({})
            assert u["resources"]["energy"] == 1000 and u["bonus_balance"] == 0
            assert not await db.task_completions.count_documents({})
            await db.users.update_one({}, {"$set": {"resources.energy": 0}})
            ok = await asyncio.gather(*(api.post("/api/tasks/t/verify") for _ in range(20)))
            assert all(r.status_code == 200 for r in ok), [r.text for r in ok]
        u = await db.users.find_one({})
        assert u["resources"]["energy"] == 2 and u["bonus_balance"] == pytest.approx(0.01)
        assert await db.task_completions.count_documents({}) == 1
        assert await db.transactions.count_documents({"tx_type": "task_reward"}) == 1
        await assert_no_negatives(db)
    rs(run)


@pytest.mark.tz("M16")
def test_m16_daily_once_per_period_and_next_period(monkeypatch):
    from datetime import date
    from core import timeutil, notify
    import ads, city_pass, leagues, quests

    async def run(db):
        state = {"today": date(2026, 12, 18)}
        monkeypatch.setattr(timeutil, "msk_today", lambda: state["today"])
        monkeypatch.setattr(quests, "has_daily_done", AsyncMock(return_value=True))
        monkeypatch.setattr(ads, "daily_gate", AsyncMock(return_value={"ok": True}))
        monkeypatch.setattr(notify, "notify_user", AsyncMock())
        monkeypatch.setattr(leagues, "activity_bg", Mock())
        monkeypatch.setattr(city_pass, "xp_bg", Mock())
        await db.operation_receipts.create_index("actor")
        await db.users.insert_one({"id": "u", "bonus_balance": 0})
        await db.tasks_config.insert_one({"key": "daily_rewards", "rewards": [10, 20, 30], "require_bio_link": False})
        async with client(tasks_app(db)) as api:
            first = await asyncio.gather(*(api.post("/api/tasks/daily/claim") for _ in range(20)))
            assert sum(r.status_code == 200 for r in first) >= 1
            assert (await db.users.find_one({}))["bonus_balance"] == pytest.approx(0.01)
            assert (await api.post("/api/tasks/daily/claim")).status_code == 400
            state["today"] = date(2026, 12, 19)
            second = await asyncio.gather(*(api.post("/api/tasks/daily/claim") for _ in range(20)))
            assert sum(r.status_code == 200 for r in second) >= 1
        assert (await db.users.find_one({}))["bonus_balance"] == pytest.approx(0.03)
        assert await db.transactions.count_documents({"user_id": "u"}) == 2
    rs(run)


@pytest.mark.tz("M16")
def test_m16_failed_grant_is_retried_safely(monkeypatch):
    """Ошибка посреди выдачи откатывает claim; повтор выдаёт награду ровно один раз."""
    import routes.tasks as rt

    async def run(db):
        await _task_world(db, monkeypatch, energy=0)
        original = rt.credit_task_reward_bonus
        calls = {"n": 0}

        async def flaky(*a, **kw):
            calls["n"] += 1
            await original(*a, **kw)
            if calls["n"] == 1:
                raise RuntimeError("crash after credit")
        monkeypatch.setattr(rt, "credit_task_reward_bonus", flaky)
        async with client(tasks_app(db)) as api:
            with pytest.raises(RuntimeError):
                await api.post("/api/tasks/t/verify")
            u = await db.users.find_one({})
            assert u["bonus_balance"] == 0 and not u["resources"].get("energy")
            assert not await db.task_completions.count_documents({})
            rows = await asyncio.gather(*(api.post("/api/tasks/t/verify") for _ in range(20)))
            assert all(r.status_code == 200 for r in rows)
        u = await db.users.find_one({})
        assert u["bonus_balance"] == pytest.approx(0.01) and u["resources"]["energy"] == 2
    rs(run)


@pytest.mark.tz("M16")
def test_m16_ad_task_approval_pays_once(monkeypatch):
    """Повторяемое рекламное задание: 20 параллельных approve одной заявки — одна выплата."""
    async def run(db):
        import core.notify
        monkeypatch.setattr(core.notify, "notify_user", AsyncMock())
        await db.users.insert_one({"id": "u", "bonus_balance": 0})
        await db.tasks.insert_one({"id": "ad", "action_type": "ad_tiktok", "reward_city": 100, "active": True})
        await db.task_ad_submissions.insert_one({"id": "s1", "task_id": "ad", "user_id": "u", "status": "pending",
                                                 "url": "https://example.invalid/v"})
        async with client(tasks_app(db)) as api:
            await asyncio.gather(*(api.post("/api/admin/tasks/ad-submissions/s1/approve") for _ in range(20)))
        u = await db.users.find_one({})
        assert u["bonus_balance"] == pytest.approx(0.1), u["bonus_balance"]
        assert await db.transactions.count_documents({"user_id": "u"}) == 1
    rs(run)


# ═══════════════════════════════ M17 ═══════════════════════════════
async def _trade(db, buyer, seller, units, price_city, ts):
    import market_analytics as ma
    await ma.record_trade(db, resource="energy", units=units, total_ton=units * price_city / 1000,
                          source="p2p", buyer_id=buyer, seller_id=seller, ts=ts)


@pytest.mark.tz("M17")
def test_m17_linked_trades_do_not_move_price_and_low_volume_is_estimate():
    from core import market_price_reference as ref

    async def run(db):
        now = datetime(2026, 12, 18, 6, tzinfo=UTC)
        day = now - timedelta(days=1)
        # кольцо связанных аккаунтов (общий отпечаток устройства), цена ×1,9
        await db.fingerprints.insert_many([{"user_id": u, "visitor_id": "V"} for u in ("x1", "x2", "x3", "x4")])
        for i in range(40):
            await _trade(db, ("x1", "x3")[i % 2], ("x2", "x4")[i % 2], 50, 5.7, day)
        report = await ref.calculate_daily(db, now)
        q = report["prices"]["energy"]
        assert q["price_city"] == q["base_city"] == 3.0
        assert q["estimated"] is True and q["units"] == 0
    rs(run)


@pytest.mark.tz("M17")
def test_m17_real_trades_move_price_with_daily_cap():
    from core import market_price_reference as ref

    async def run(db):
        now = datetime(2026, 12, 18, 6, tzinfo=UTC)
        for i in range(12):
            await _trade(db, f"b{i % 4}", f"s{i % 3}", 10, 4.5, now - timedelta(days=1 + i % 5))
        q = (await ref.calculate_daily(db, now))["prices"]["energy"]
        assert q["estimated"] is False and q["median_city"] == 4.5
        assert q["price_city"] <= 3.0 * 1.10 + 1e-9 and q["capped"] is True
    rs(run)


@pytest.mark.tz("M17")
def test_m17_payback_marks_estimates_and_matches_formula():
    import payback

    async def run(db):
        out = await payback.for_type(db, "helios", 1)
        assert out["market"]["estimated"] is True and out["market"]["guaranteed"] is False
        assert all(s["day"]["status"] == "insufficient_history" and s["day"]["profit_city"] is None
                   for s in out["scenarios"].values())
        # идеальный ориентир = формула ideal_day (выпуск × цена − налог − входы − ремонт)
        taxes = payback._rates(None)
        prices = {r: v / 1000 for r, v in (await payback.table_city(db)).items()}
        ideal = payback.ideal_day("helios", 1, prices, taxes)
        assert out["day"] == ideal
    rs(run)


# ═══════════════════════════════ M18 ═══════════════════════════════
async def _mm_world(db, monkeypatch, sellers):
    from server_parts import server
    import core.sale_notify
    import market_maker as mm
    monkeypatch.setattr(server, "db", db)
    monkeypatch.setattr(server.quest_engine, "fire_sale", Mock())
    monkeypatch.setattr(core.sale_notify, "notify_sale", AsyncMock())
    await db.operation_receipts.create_index([("actor", 1), ("created_at", -1)])
    await db.users.insert_many([{"id": s, "balance_ton": 0, "bonus_balance": 0} for s in sellers])
    await db.businesses.insert_many([{"id": "b-" + s, "level": 1, "owner": s, "business_type": "helios"}
                                     for s in sellers])
    await db.market_listings.create_index([("status", 1), *mm.BUY_ORDER])
    await db.market_listings.create_index("id")
    return server, mm


@pytest.mark.tz("M18")
def test_m18_best_price_first_among_5000_and_treasury_cap(monkeypatch):
    async def run(db):
        s, mm = await _mm_world(db, monkeypatch, ["old", "new"])
        await fund(db, "treasury:city", 30_000)
        # бюджет Города — бонусный: 30 $CITY = 0.03 GRAM = 10 ед. по 0.003
        await mm.save_config(db, {"player_limits_enabled": False, "bonus_daily_cap_city": 30,
                                  "per_newbie_daily_cap_city": 1000, "buy_discount_pct": 0,
                                  "max_player_share_pct": 100})
        await db.market_listings.insert_many([lot(f"o{i:04d}", "old", price=.0035, amount=1,
                                                  created="2026-01-01T00:00:00+00:00") for i in range(4995)])
        await db.market_listings.insert_many([lot(k, "new", price=.003, amount=5, created="2026-12-17T10:00:00+00:00")
                                              for k in ("n-c", "n-a", "n-b", "n-e", "n-d")])
        out = await mm.run_buy_side(db, s._admin_buyout_apply_sale)
        assert out["bought"] == 2, out
        sold = sorted([x["id"] async for x in db.market_listings.find({"status": "sold"})])
        assert sold == ["n-a", "n-b"]                               # детерминированно: цена, время, id
        assert await db.market_listings.count_documents({"seller_id": "old", "status": "active"}) == 4995
        assert await account(db, "treasury:city") == 30_000         # Город не платит real
        spent = (await db.mm_daily.find_one({"day": mm._day()}))["bonus_spent_ton"]
        assert spent == pytest.approx(0.03)                           # бюджет выбран ровно до предела
        await assert_no_negatives(db, ("users", "wallet_accounts"))
    rs(run)


@pytest.mark.tz("M18")
def test_m18_stock_target_scales_with_demand_and_sellers(monkeypatch):
    """ТЗ: целевой запас считать от дневного спроса, активных продавцов и бюджета, а не фиксированные 1000 ед."""
    async def run(db):
        sellers = [f"s{i}" for i in range(50)]
        s, mm = await _mm_world(db, monkeypatch, sellers)
        await fund(db, "treasury:city", 100 * 10**6)
        await mm.save_config(db, {"player_limits_enabled": False, "bonus_daily_cap_city": 100_000,
                                  "per_newbie_daily_cap_city": 100_000, "buy_discount_pct": 0,
                                  "max_player_share_pct": 100})
        now = datetime.now(UTC)
        await db.mm_trades.insert_many([{"id": f"d{i}", "side": "sell", "resource": "energy", "units": 3000,
                                         "total_ton": 9.0, "ts": (now - timedelta(days=i + 1)).isoformat()}
                                        for i in range(7)])
        await db.market_listings.insert_many([lot("L" + x, x, amount=100) for x in sellers])
        out = await mm.run_buy_side(db, s._admin_buyout_apply_sale)
        stock = (await db.mm_inventory.find_one({"resource": "energy"}) or {}).get("amount", 0)
        assert stock > 1000, f"город купил {stock} ед. при спросе 3000/сутки и 50 продавцах: {out['skipped']}"
    rs(run)


# ═══════════════════════════════ M19 ═══════════════════════════════
@pytest.mark.tz("M19")
def test_m19_public_plots_are_paginated(monkeypatch):
    from server_parts import server

    async def run(db):
        monkeypatch.setattr(server, "db", db)
        await db.plots.insert_many([{"id": f"p{i}", "x": i % 100, "y": i // 100, "price": 1.0} for i in range(3000)])
        body = await server.get_all_plots()
        assert len(body["plots"]) <= 1000, f"публичный /api/plots вернул {len(body['plots'])} записей без page size"
        assert any(k in body for k in ("next_cursor", "cursor", "next", "page"))
    rs(run)


@pytest.mark.tz("M19")
def test_m19_public_businesses_dto_hides_private_fields(monkeypatch):
    from server_parts import server

    async def run(db):
        monkeypatch.setattr(server, "db", db)
        await db.plots.insert_one({"id": "p", "x": 1, "y": 1, "price": 1, "zone": "outskirts"})
        await db.businesses.insert_one({"id": "b", "plot_id": "p", "owner": "u", "business_type": "helios", "level": 1,
                                        "storage": {"items": {"energy": 500}}, "balance_ton": 9,
                                        "device_id": "D", "operation_id": "secret"})
        body = await server.get_all_businesses()
        row = body["businesses"][0]
        leaked = {"storage", "balance_ton", "device_id", "operation_id", "_id"} & set(row)
        assert not leaked, f"публичный DTO отдаёт приватные поля: {leaked}"
        assert len(body["businesses"]) <= 1000 and any(k in body for k in ("next_cursor", "cursor", "next", "page"))
    rs(run)


@pytest.mark.tz("M19")
def test_m19_spoilage_selects_only_non_empty_warehouses_in_batches(monkeypatch):
    import background_tasks as bt
    seen = []

    class Users:
        def __init__(self, coll):
            self.coll = coll

        def find(self, flt=None, projection=None, *a, **kw):
            seen.append((flt, projection))
            return self.coll.find(flt or {}, projection, *a, **kw)

        def __getattr__(self, name):
            return getattr(self.coll, name)

    class Db:
        def __init__(self, db):
            self.db = db

        def __getattr__(self, name):
            return Users(self.db.users) if name == "users" else getattr(self.db, name)

        def __getitem__(self, name):
            return self.__getattr__(name)

    async def run(db):
        await db.users.insert_many([{"id": f"u{i}"} for i in range(50)])
        monkeypatch.setattr(bt, "_get_shared_db", lambda: Db(db))
        await bt.process_warehouse_spoilage()
        assert seen, "spoilage не читает users"
        flt, projection = seen[0]
        assert flt, "spoilage сканирует всех пользователей ({}), а не только с непустым складом"
        assert projection and set(projection) - {"_id"}, "нет проекции — грузятся полные документы"
    rs(run)


# ═══════════════════════════════ L1 ═══════════════════════════════
RETIRED = [("get", "/api/warehouses/rentals"), ("post", "/api/warehouses/create-rental"),
           ("post", "/api/warehouses/rent/x"), ("post", "/api/admin/withdrawals/w1/reject"),
           ("post", "/api/plots/confirm-purchase"), ("post", "/api/businesses/confirm-build")]


@pytest.mark.tz("L1")
def test_l1_openapi_has_no_retired_routes():
    from server_parts import server
    paths = server.app.openapi()["paths"]
    for _, path in RETIRED:
        pattern = re.sub(r"/(x|w1)$", "/{", path)
        assert not any(p.startswith(pattern) if pattern.endswith("{") else p == path for p in paths), path


@pytest.mark.tz("L1")
def test_l1_old_contracts_get_410_and_change_nothing(monkeypatch):
    from server_parts import server
    from core.dependencies import get_current_user

    async def run(db):
        monkeypatch.setattr(server, "db", db)
        await db.users.insert_one({"id": "u", "balance_ton": 5, "bonus_balance": 1})
        await db.transactions.insert_one({"id": "w1", "tx_type": "withdrawal", "status": "pending", "user_id": "u"})
        user = SimpleNamespace(id="u", is_admin=True, email=None, wallet_address=None)
        overrides = {get_current_user: lambda: user, server.get_current_user: lambda: user,
                     server.get_current_admin: lambda: user}
        server.app.dependency_overrides.update(overrides)
        try:
            async with client(server.app) as api:
                for method, path in RETIRED:
                    r = await api.request(method.upper(), path, json={} if method == "post" else None)
                    assert r.status_code in (404, 410), (path, r.status_code, r.text)
        finally:
            for k in overrides:
                server.app.dependency_overrides.pop(k, None)
        u = await db.users.find_one({"id": "u"})
        assert (u["balance_ton"], u["bonus_balance"]) == (5, 1)
        assert (await db.transactions.find_one({"id": "w1"}))["status"] == "pending"
    rs(run)


@pytest.mark.tz("L1")
def test_l1_no_calls_to_removed_functions():
    """Функции удалены из кода; клиент не вызывает старые URL (декларации 410 и блок-лист туториала не в счёт)."""
    hits = []
    for f in BACKEND.rglob("*.py"):
        if "tests" in f.parts:
            continue
        text = f.read_text(encoding="utf-8", errors="ignore")
        for name in ("credit_user_balance", "rent_warehouse("):
            if name in text:
                hits.append(f"{f.relative_to(ROOT)}: {name}")
    for f in (ROOT / "frontend" / "src").rglob("*"):
        if f.suffix not in (".js", ".jsx", ".ts", ".tsx") or "node_modules" in f.parts or "__tests__" in f.parts:
            continue
        text = f.read_text(encoding="utf-8", errors="ignore")
        for name in ("plots/confirm-purchase", "businesses/confirm-build", "warehouses/create-rental",
                     "warehouses/rent/", "warehouses/rentals", "/reject"):
            if name in text and (name != "/reject" or "admin/withdrawals" in text and re.search(r"withdrawals/[^'\"`]*/reject", text)):
                hits.append(f"{f.relative_to(ROOT)}: {name}")
    assert not hits, hits


@pytest.mark.tz("L1")
def test_l1_admin_credit_requires_2fa_second_admin_and_posting(monkeypatch):
    monkeypatch.setenv("ADMIN_TWO_PERSON", "1")
    from server_parts import server
    from core import adjustments

    async def run(db):
        monkeypatch.setattr(server, "db", db)
        await db.users.insert_many([{"id": "op", "is_2fa_enabled": False}, {"id": "u", "balance_ton": 0}])
        with pytest.raises(HTTPException) as exc:
            await server.finance_admin(SimpleNamespace(id="op"))
        assert exc.value.status_code == 403
        await fund(db, "pool:adjustments", 10**6)
        p = await adjustments.propose(db, "op", "u", {"ticket": "T-1", "asset": "real", "delta": 0.5,
                                                      "reason": "support refund"})
        with pytest.raises(HTTPException) as exc:
            await adjustments.approve(db, "op", p["id"])
        assert exc.value.detail == "second_admin_required"
        assert (await db.users.find_one({"id": "u"}))["balance_ton"] == 0
        await adjustments.approve(db, "second", p["id"])
        assert (await db.users.find_one({"id": "u"}))["balance_ton"] == pytest.approx(0.5)
        assert await db.wallet_ledger.count_documents({}) >= 2
        assert await db.platform_ledger.count_documents({"operation_id": p["id"]}) == 1
    rs(run)


# ═══════════════════════════════ L2 ═══════════════════════════════
@pytest.mark.tz("L2")
def test_l2_hundred_quest_claims_stay_under_daily_cap(monkeypatch):
    import quests
    import leagues

    async def run(db):
        monkeypatch.setattr(quests, "_DB", db)
        monkeypatch.setattr(quests, "track", AsyncMock())
        monkeypatch.setattr(leagues, "activity_bg", Mock())
        templates = [{"id": f"q{i}", "kind": "daily", "reward_city": 100, "reward_xp": 0} for i in range(100)]
        monkeypatch.setattr(quests, "get_templates", AsyncMock(return_value=templates))
        await db.tasks_config.insert_one({"key": "quest_limits", "daily_bonus_cap_city": 300})
        await db.users.insert_one({"id": "u", "bonus_balance": 0.0})
        pk = quests.period_key("daily")
        await db.user_quests.insert_many([{"user_id": "u", "quest_id": f"q{i}", "period_key": pk, "status": "ready",
                                           "kind": "daily"} for i in range(100)])
        res = await asyncio.gather(*(quests.claim("u", f"q{i}", "ru") for i in range(100)), return_exceptions=True)
        granted = sum(r["granted"]["city"] for r in res if isinstance(r, dict))
        u = await db.users.find_one({})
        assert granted <= 300 and u["bonus_balance"] <= 0.3 + 1e-9, (granted, u["bonus_balance"])
    rs(run)


async def _alliance(db, members, treasury=0.0, deposits=None):
    await db.alliances.insert_one({"id": "A", "tag": "TAG", "name": "Al", "status": "active", "leader_id": members[0],
                                   "treasury_city": treasury, "members_count": len(members)})
    await db.alliance_members.insert_many([{"user_id": u, "alliance_id": "A", "role": "leader" if i == 0 else "member"}
                                           for i, u in enumerate(members)])
    now = datetime.now(UTC).isoformat()
    for u, amount in (deposits or {}).items():
        await db.alliance_log.insert_one({"alliance_id": "A", "kind": "deposit", "user_id": u,
                                          "amount_city": amount, "created_at": now})


@pytest.mark.tz("L2")
def test_l2_hundred_alliance_deposits_stay_under_daily_cap():
    import alliances

    async def run(db):
        await db.admin_settings.insert_one({"type": "alliances", "deposit_daily_cap_city": 1000, "deposit_min_city": 10})
        await db.users.insert_one({"id": "u", "balance_ton": 1000.0, "bonus_balance": 0.0})
        await _alliance(db, ["u"])
        await asyncio.gather(*(alliances.deposit(db, "u", 1000) for _ in range(100)), return_exceptions=True)
        a = await db.alliances.find_one({})
        u = await db.users.find_one({})
        assert a["treasury_city"] <= 1000, a["treasury_city"]
        assert u["balance_ton"] >= 1000.0 - 1.0 - 1e-9
    rs(run)


@pytest.mark.tz("L2")
@pytest.mark.parametrize("n", [1, 3, 7, 100])
def test_l2_disband_never_pays_more_than_treasury(monkeypatch, n):
    import alliances

    async def run(db):
        monkeypatch.setattr(alliances, "_notify", Mock())
        members = [f"m{i}" for i in range(n)]
        await db.users.insert_many([{"id": m, "bonus_balance": 0.0} for m in members])
        treasury = 1000.01
        deposits = {m: 1.0 / 3 + i * 0.07 for i, m in enumerate(members)}
        await _alliance(db, members, treasury, deposits)
        a = await db.alliances.find_one({}, {"_id": 0})
        calls = await asyncio.gather(*(alliances.disband(db, a) for _ in range(5)), return_exceptions=True)
        assert sum(isinstance(c, dict) for c in calls) == 1
        paid = sum([u["bonus_balance"] async for u in db.users.find({})]) * 1000
        assert paid <= treasury + 1e-6
        assert (await db.alliances.find_one({}))["status"] == "disbanded"
        assert await db.transactions.count_documents({"tx_type": "alliance_disband"}) <= n
    rs(run)


# ═══════════════════════════════ L3 ═══════════════════════════════
@pytest.mark.tz("L3")
def test_l3_city_resale_revenue_is_posted_once(monkeypatch):
    """Покупка у City Market: выручка Города отражается в ledger/казне ровно один раз, повтор не дублирует."""
    from server_parts import server
    import core.sale_notify
    import market_maker as mm

    async def run(db):
        monkeypatch.setattr(server, "db", db)
        monkeypatch.setattr(server.quest_engine, "fire_sale", Mock())
        monkeypatch.setattr(core.sale_notify, "notify_sale", AsyncMock())
        monkeypatch.setattr(server, "_get_buyer_free_warehouse", AsyncMock(return_value=1000))
        await db.operation_receipts.create_index([("actor", 1), ("created_at", -1)])
        await db.users.insert_one({"id": "a", "balance_ton": 10, "bonus_balance": 0})
        await db.businesses.insert_one({"id": "ba", "level": 1, "owner": "a", "business_type": "helios"})
        await db.mm_inventory.insert_one({"resource": "energy", "amount": 100, "cost_ton": 0.3})
        await fund(db, "treasury:city", 0)
        await db.market_listings.insert_one({**lot("C", mm.CITY_MARKET_ID, price=0.004, amount=100),
                                             "is_city_market": True})
        req = server.BuyFromMarketRequest(listing_id="C", amount=10, request_id="r1")
        user = SimpleNamespace(id="a", wallet_address=None)
        first = await server.buy_from_market(req, user)
        assert first == await server.buy_from_market(req, user)
        gross = 0.04
        income = [e async for e in db.platform_ledger.find({"dir": "in"})]
        booked = sum(e["ton"] for e in income)
        treasury = await account(db, "treasury:city") / 1e6
        assert booked == pytest.approx(gross) or treasury == pytest.approx(gross - first["tax"]), \
            f"ledger in={booked}, казна Города={treasury}, оплачено {gross}"
        assert len(income) == len({e.get("ref") for e in income})
    rs(run)


@pytest.mark.tz("L3")
def test_l3_ledger_entries_carry_operation_id_and_are_idempotent():
    import ledger

    async def run(db):
        for _ in range(2):
            await ledger.record(db, "repair", 0.5, user_id="u", ref="op-1")
        rows = await db.platform_ledger.find({}).to_list(10)
        assert len(rows) == 1, f"повтор события создал {len(rows)} проводки"
        assert {"operation_id", "asset"} <= set(rows[0]), sorted(rows[0])
    rs(run)


# ═══════════════════════════════ L4 ═══════════════════════════════
def _shipment(**kw):
    return {"id": "sh", "contract_id": "c", "resource": "energy", "qty": 10.0, "qty_left": 10.0,
            "seller_id": "s", "buyer_id": "u", "status": "in_transit", **kw}


@pytest.mark.tz("L4")
def test_l4_unload_respects_capacity(monkeypatch):
    import deliveries
    from core import warehouse

    async def run(db):
        monkeypatch.setattr(warehouse, "room_for", AsyncMock(return_value=3.0))
        monkeypatch.setattr(deliveries, "_notify", AsyncMock())
        await db.users.insert_one({"id": "u", "resources": {}})
        await db.shipments.insert_one(_shipment())
        assert await deliveries._unload(db, _shipment(), datetime.now(UTC)) == "waiting_room"
        assert (await db.users.find_one({}))["resources"]["energy"] == 3
        assert (await db.shipments.find_one({}))["qty_left"] == 7
    rs(run)


@pytest.mark.tz("L4")
def test_l4_repeated_unload_is_idempotent(monkeypatch):
    import deliveries
    from core import warehouse

    async def run(db):
        monkeypatch.setattr(warehouse, "room_for", AsyncMock(return_value=1000.0))
        monkeypatch.setattr(deliveries, "_notify", AsyncMock())
        await db.users.insert_one({"id": "u", "resources": {}})
        await db.shipments.insert_one(_shipment())
        sh = await db.shipments.find_one({}, {"_id": 0})
        await asyncio.gather(*(deliveries._unload(db, dict(sh), datetime.now(UTC)) for _ in range(20)))
        assert (await db.users.find_one({}))["resources"]["energy"] == 10
    rs(run)


@pytest.mark.tz("L4")
def test_l4_gate_cargo_ages_by_utc_timestamp(monkeypatch):
    """Груз у ворот не хранится бесконечно: возраст/порча считаются по UTC времени, игрок может быть офлайн."""
    import deliveries
    from core import warehouse

    async def run(db):
        monkeypatch.setattr(warehouse, "room_for", AsyncMock(return_value=0.0))
        monkeypatch.setattr(deliveries, "_notify", AsyncMock())
        now = datetime(2026, 12, 18, tzinfo=UTC)
        await db.users.insert_one({"id": "u", "resources": {}})
        await db.shipments.insert_one(_shipment(status="waiting_room", qty=100.0, qty_left=100.0,
                                                waiting_since=(now - timedelta(days=30)).isoformat()))
        await deliveries.tick(db, now)
        sh = await db.shipments.find_one({})
        assert sh["qty_left"] < 100 or sh["status"] not in ("waiting_room",), \
            "груз 30 суток у ворот без лимита и порчи — бесконечный внешний склад"
    rs(run)


# ═══════════════════════════════ L5 ═══════════════════════════════
@pytest.mark.tz("L5")
def test_l5_one_contract_feeds_only_its_businesses():
    import business_config as bc
    import deliveries

    async def run(db):
        need = bc.get_consumption_breakdown("helios", 1)
        res, qty = next(iter(need.items()))
        await db.tender_contracts.insert_one({"id": "c1", "status": "ACTIVE", "buyer_id": "u",
                                              "resource_type": res, "daily_amount": qty})
        await db.businesses.insert_many([{"id": f"h{i}", "owner": "u", "business_type": "helios", "level": 1}
                                         for i in range(3)])
        fed = await deliveries.contract_fed_business_ids(db)
        assert len(fed) <= 1, f"один контракт на {qty} {res}/сутки запускает авто-смену у {sorted(fed)}"
    rs(run)


# ═══════════════════════════════ L6 ═══════════════════════════════
@pytest.mark.tz("L6")
def test_l6_twenty_collects_one_reward():
    from core.dependencies import get_current_user
    from routes.trash import create_trash_router

    async def run(db):
        app = FastAPI()
        app.include_router(create_trash_router(db))
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="u")
        await db.users.insert_one({"id": "u", "resources": {}})
        await db.trash_piles.insert_one({"id": "p", "status": "ready", "user_id": "u",
                                         "reward_resource": "scrap", "reward_qty": 2})
        async with client(app) as api:
            rows = await asyncio.gather(*(api.post("/api/trash/p/collect") for _ in range(20)))
        assert sum(r.status_code == 200 for r in rows) >= 1
        assert (await db.users.find_one({}))["resources"]["scrap"] == 2
        assert await db.resource_transactions.count_documents({"type": "trash_collect"}) == 1
    rs(run)


@pytest.mark.tz("L6")
def test_l6_admin_lot_removal_returns_once_and_replays(monkeypatch):
    from server_parts import server
    import core.notify

    async def run(db):
        monkeypatch.setattr(server, "db", db)
        monkeypatch.setattr(core.notify, "notify_user_background", Mock())
        await db.users.insert_one({"id": "s", "resources": {"energy": 0}})
        await db.market_listings.insert_one(lot("L", "s", amount=7))
        admin = SimpleNamespace(id="adm")
        rows = await asyncio.gather(*(server.admin_delete_market_listing("L", admin, "fraud review", 7)
                                      for _ in range(20)), return_exceptions=True)
        ok = [r for r in rows if isinstance(r, dict)]
        assert ok and all(r == ok[0] for r in ok)
        again = await server.admin_delete_market_listing("L", admin, "fraud review", 7)
        assert again == ok[0]
        assert (await db.users.find_one({}))["resources"]["energy"] == 7
        assert await db.resource_transactions.count_documents({}) == 1
    rs(run)


# ═══════════════════════════════ L8 ═══════════════════════════════
async def _founder_world(db):
    import founder_pass as fp
    await db.game_settings.insert_one({"type": fp.SETTINGS_TYPE, "enabled": True, "visibility": "all"})
    await db.users.insert_one({"id": "inv", "balance_ton": 1000.0, "bonus_balance": 0.0, "username": "inv"})
    return fp


@pytest.mark.tz("L8")
def test_l8_liabilities_visible_and_reserve_covers_them(monkeypatch):
    import minigame_rewards
    from core import liabilities

    async def run(db):
        monkeypatch.setattr(minigame_rewards, "notify_admin", AsyncMock())
        fp = await _founder_world(db)
        out = await fp.buy(db, {"id": "inv", "username": "inv"}, "silver")
        hold = await db.founder_pass_holdings.find_one({"id": out["holding"]["id"]})
        game = await liabilities.commitments(db, 0)
        assert game["founder_ceiling"] == pytest.approx(hold["max_payout"])          # видно в dashboard
        reserve = await account(db, "pool:founder") / 1e6
        assert reserve >= game["founder_ceiling"], \
            f"продан Pass с обязательством {game['founder_ceiling']} GRAM, фонд выплат {reserve} GRAM"
    rs(run)


@pytest.mark.tz("L8")
def test_l8_zero_eligible_profit_means_zero_variable_payout():
    from core import adjustments

    async def run(db):
        await db.users.insert_one({"id": "inv", "balance_ton": 0})
        await db.founder_pass_holdings.insert_one({"id": "fp", "user_id": "inv", "max_payout": 300, "share_pct": 0.4,
                                                   "price": 100, "status": "active", "paid_total": 0})
        await fund(db, "pool:founder", 10**9)
        # отчёт прибыли за период: eligible net profit = 0
        p = await adjustments.propose(db, "op", "inv", {"ticket": "Q4", "asset": "real", "delta": 50,
                                                        "reason": "quarterly yield"}, "founder_payout", "fp")
        try:
            await adjustments.approve(db, "second", p["id"])
        except HTTPException:
            pass
        assert (await db.users.find_one({}))["balance_ton"] == 0, \
            "выплата доли прибыли проведена без расчёта eligible profit по опубликованной формуле"
    rs(run)


@pytest.mark.tz("L8")
def test_l8_payout_only_from_funded_reserve_and_within_cap():
    from core import adjustments

    async def run(db):
        await db.users.insert_one({"id": "inv", "balance_ton": 0})
        await db.founder_pass_holdings.insert_one({"id": "fp", "user_id": "inv", "max_payout": 100, "status": "active"})
        await fund(db, "pool:founder", 30 * 10**6)
        p = await adjustments.propose(db, "op", "inv", {"ticket": "A", "asset": "real", "delta": 40,
                                                        "reason": "quarterly yield"}, "founder_payout", "fp")
        with pytest.raises(HTTPException):
            await adjustments.approve(db, "second", p["id"])
        assert (await db.users.find_one({}))["balance_ton"] == 0
        await assert_no_negatives(db, ("users", "wallet_accounts"))
    rs(run)
