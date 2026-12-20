"""Business repair router.

Endpoint:
  POST /api/business/{business_id}/repair — restore durability to 100%

Pricing: $CITY per 1% missing durability, table -20% reduced from baseline:
  Tier1 L1: 4, Tier1 L10: 88
  Tier2 L1: 20, Tier2 L10: 440
  Tier3 L1: 96, Tier3 L10: 2080

Active modifiers (stacking multiplicatively):
  • Patron buff «Ремонтный допуск» (-25%)
  • T3 resource buff Gold Bill (-20%)
  • Tech Umbrella alliance contract (-30%)

Split out of server.py (was ~1856-1971). Wrapped in try/except so repair
NEVER returns HTML 500 — always JSON 4xx/5xx — fixing the
'Unexpected token I, Internal S...' frontend bug.
"""
from datetime import datetime, timezone
import logging
import uuid as uuid_mod

from fastapi import APIRouter, HTTPException, Depends

from core.dependencies import get_current_user
from core.models import User
from core.helpers import get_user_identifiers as _helper_gui, is_owner, get_user_filter
from business_config import BUSINESSES, TIER3_BUFFS, BUSINESS_KEY_MAP

logger = logging.getLogger(__name__)

# $CITY cost per 1% durability restored (already -20% from v3 baseline)
REPAIR_COST_PER_PCT = {
    # Flat $CITY cost per 1% durability, by business echelon (tier) — independent
    # of level: T1 = 1, T2 = 5, T3 = 20.
    1: 1,
    2: 5,
    3: 20,
}


def _resolve_business_config(business_type: str) -> dict:
    cfg = BUSINESSES.get(business_type)
    if cfg:
        return cfg
    mapped = BUSINESS_KEY_MAP.get(business_type, business_type)
    return BUSINESSES.get(mapped, {})


def _tx_doc(user: dict, business_id: str, q: dict, deb: dict, now_iso: str, op_id: str) -> dict:
    """History row of a repair (visible to the player and the admin)."""
    btype, level, missing = q["btype"], q["level"], q["missing"]
    biz_name = (_resolve_business_config(btype) or {}).get("name", {})
    if isinstance(biz_name, dict):
        biz_name_ru = biz_name.get("ru") or biz_name.get("en") or btype
    else:
        biz_name_ru = str(biz_name) if biz_name else btype
    description = f"Ремонт бизнеса «{biz_name_ru}» (ур. {level}) на {round(missing, 1)}%"
    if q["kits"]:
        description += f", ремкомплектов: {q['kits']}"
    return {
        "id": str(uuid_mod.uuid4()),
        "operation_id": op_id,
        "user_id": user.get("id"),
        "user_username": user.get("username") or user.get("display_name") or user.get("email") or "",
        "user_wallet": user.get("wallet_address"),
        "type": "repair",
        "tx_type": "repair",
        "amount": -q["cost_ton"],
        "amount_ton": -q["cost_ton"],
        "amount_city": -q["cost_city"],
        "from_address": user.get("wallet_address") or user.get("email") or user.get("id"),
        "to_address": "admin_treasury",
        "business_id": business_id,
        "description": description,
        "status": "completed",
        "details": {
            "business_id": business_id,
            "business_type": btype,
            "business_name": biz_name_ru,
            "level": level,
            "missing_pct": round(missing, 1),
            "cost_city": q["cost_city"],
            "cost_ton": round(q["cost_ton"], 6),
            "repair_kits": q["kits"],
            "from_bonus": round(deb.get("from_bonus", 0), 6),
            "from_real": round(deb.get("from_real", 0), 6),
        },
        "created_at": now_iso,
        "completed_at": now_iso,
    }


def create_repair_router(db):
    """Factory: build the repair router bound to the given Motor db."""
    router = APIRouter(prefix="/api", tags=["business-repair"])

    async def get_user_identifiers(current_user):
        return await _helper_gui(db, current_user)

    async def get_user_patron_buff(user_ids: set, target_business: dict = None) -> dict:
        """Return TIER3_BUFFS entry if any of user's businesses has an active
        patron giving a buff. If `target_business` is provided, prefer the
        buff from that specific business's active contract.
        Empty dict otherwise.
        """
        if not user_ids:
            return {}
        # Lazy import to avoid circular at module load
        from game_systems import resolve_business_buff

        # Priority 1: the specific business under repair
        if target_business is not None and target_business.get("id"):
            contract = await db.contracts.find_one(
                {"vassal_business_id": target_business["id"], "status": "active"},
                {"_id": 0},
            )
            patron_doc = None
            if target_business.get("patron_id"):
                patron_doc = await db.businesses.find_one(
                    {"id": target_business["patron_id"]}, {"_id": 0}
                )
            buff = resolve_business_buff(target_business, contract, patron_doc)
            if buff:
                return buff

        id_list = list(user_ids)
        # Fallback: any owned business with patron_buff/contract_buff
        async for biz in db.businesses.find({"owner": {"$in": id_list}}, {"_id": 0}):
            contract = await db.contracts.find_one(
                {"vassal_business_id": biz.get("id"), "status": "active"},
                {"_id": 0},
            )
            patron_doc = None
            if biz.get("patron_id"):
                patron_doc = await db.businesses.find_one(
                    {"id": biz["patron_id"]}, {"_id": 0}
                )
            buff = resolve_business_buff(biz, contract, patron_doc)
            if buff:
                return buff
        return {}

    async def _quote(business: dict, user: dict, ids: set) -> dict:
        """Price of repairing ``business`` from the durability it has in this snapshot."""
        try:
            current_dur = float(business.get("durability", 100))
        except (TypeError, ValueError):
            current_dur = 100.0
        if current_dur >= 100:
            raise HTTPException(status_code=400, detail="Бизнес не нуждается в ремонте")

        missing = 100 - current_dur
        btype = business.get("business_type", "") or ""
        try:
            level = int(business.get("level", 1) or 1)
        except (TypeError, ValueError):
            level = 1
        level = max(1, min(10, level))
        config = _resolve_business_config(btype) or {}
        tier = int(config.get("tier", 1) or 1)
        tier = max(1, min(3, tier))

        from business_config import (repair_cost_per_pct_city as _rcp, repair_cost_breakdown as _rcb,
                                     calculate_repair_cost as _crc)

        cost_per_pct = _rcp(btype, tier, level)            # admin value or tier default
        _rb = _rcb(cost_per_pct, current_dur)             # every % below 50 % costs ×2
        cost_city = round(_rb["cost"], 2)                  # 0.3 $CITY per 1% stays exact
        # ТЗ M10: the repair kits calculate_repair_cost declares are really taken (see below)
        kits = int(_crc(btype, level, missing).get("repair_kits", 0) or 0)

        # Patron Tier3 buff (-25% repair) — prefer per-business contract buff
        try:
            owner_buff = await get_user_patron_buff(ids, target_business=business)
            if owner_buff.get("effect", {}).get("type") == "repair_cost_multiplier":
                cost_city = round(cost_city * owner_buff["effect"]["value"])
        except Exception as e:
            logger.warning(f"repair: patron buff lookup failed: {e}")

        # T3 resource buff (Gold Bill -20%)
        try:
            now_utc = datetime.now(timezone.utc)
            from core.effects import resource_buffs as _resource_buffs  # tier-3 + skin buffs
            for rb in _resource_buffs(user, business):        # a skin only if it stands on this business
                if rb.get("effect_type") != "repair_cost_multiplier":
                    continue
                expires = rb.get("expires_at") or ""
                if expires:
                    try:
                        exp_dt = datetime.fromisoformat(expires.replace('Z', '+00:00'))
                        if exp_dt <= now_utc:
                            continue
                    except (ValueError, TypeError):
                        continue
                cost_city = round(cost_city * float(rb.get("effect_value", 1.0)))
        except Exception as e:
            logger.warning(f"repair: resource buff calc failed: {e}")

        # Alliance level bonus (repair −5 %)
        try:
            from game_systems import alliance_effect as _ae
            _am = _ae(user, "repair_cost_multiplier")
            if _am != 1.0:
                cost_city = round(cost_city * _am, 2)
        except Exception as e:
            logger.warning(f"repair: alliance bonus failed: {e}")

        # Founder Pass investor perk (−% repair)
        try:
            import founder_pass as _fp
            _rp = float((await _fp.user_perks(db, user.get("id"))).get("repair_discount_pct") or 0)
            if _rp > 0:
                cost_city = round(cost_city * (1 - _rp / 100.0))
        except Exception as e:
            logger.warning(f"repair: founder perk failed: {e}")

        # Tech Umbrella contract (-30%)
        try:
            active_contract = await db.contracts.find_one(
                {"vassal_business_id": business.get("id"), "status": "active", "type": "tech_umbrella"},
                {"_id": 0}
            )
            if active_contract:
                cost_city = round(cost_city * 0.70)
        except Exception as e:
            logger.warning(f"repair: contract lookup failed: {e}")

        return {"current_dur": current_dur, "missing": missing, "btype": btype, "level": level,
                "cost_per_pct": cost_per_pct, "rb": _rb, "cost_city": cost_city,
                "cost_ton": cost_city / 1000.0, "kits": kits}

    class _Stale(Exception):
        """The durability changed (economic tick) between the quote and the commit — quote again."""

    @router.post("/business/{business_id}/repair")
    async def repair_business(business_id: str, current_user: User = Depends(get_current_user)):
        """Repair business to full durability. Cost in $CITY (+ repair kits from level 2 / tier 2 on).

        ТЗ M9: one MongoDB transaction does the compare-and-set of the durability that was priced
        (durability < 100 and equal to the value read), the money debit (guarded split), the repair
        kits debit (guarded $inc) and the journal. Twenty parallel repairs of one business — one
        repair, one debit; a tick in between makes us re-price from the fresh durability.

        NOTE: wrapped in try/except so any unexpected failure yields a
        JSON 500 with `detail` rather than an HTML Internal Server Error.
        """
        try:
            from core import atomic
            from core.balance import debit_user_split as _split
            for attempt in range(3):
                business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
                if not business:
                    raise HTTPException(status_code=404, detail="Бизнес не найден")

                ui = await get_user_identifiers(current_user)
                if not ui["user"] or not is_owner(business, ui["ids"]):
                    raise HTTPException(status_code=403, detail="Это не ваш бизнес")
                user = ui["user"]
                q = await _quote(business, user, ui["ids"])
                cost_city, cost_ton, kits = q["cost_city"], q["cost_ton"], q["kits"]

                # Clear refusals before the transaction (re-checked with guards inside it)
                bonus_bal = float(user.get("bonus_balance", 0) or 0)
                real_bal = float(user.get("balance_ton", 0) or 0)
                if bonus_bal + real_bal + 1e-9 < cost_ton:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Недостаточно средств. Нужно {cost_city} $CITY ({cost_ton:.3f} GRAM)"
                    )
                have_kits = float((user.get("resources") or {}).get("repair_kits", 0) or 0)
                if kits and have_kits + 1e-9 < kits:
                    raise HTTPException(status_code=400, detail={
                        "code": "repair_kits_required", "need": kits, "have": int(have_kits),
                        "message": f"Недостаточно ремкомплектов: нужно {kits}, на складе {int(have_kits)}"})

                ufilter = get_user_filter(user)
                now_iso = datetime.now(timezone.utc).isoformat()
                op_id = f"repair:{business_id}:{business.get('last_repair') or ''}:{q['current_dur']}"

                async def work(store):
                    # CAS: the durability we priced, still below 100 (a parallel repair already set 100)
                    cas = {"id": business_id, "durability": business.get("durability")}
                    changed = await store.businesses.update_one(cas, {"$set": {
                        "durability": 100, "last_wear_update": now_iso, "last_repair": now_iso,
                        "work_status": "active", "is_active": True}})
                    if not changed.modified_count:
                        raise _Stale()
                    if kits:
                        took = await store.users.update_one(
                            {**ufilter, "resources.repair_kits": {"$gte": kits}},
                            {"$inc": {"resources.repair_kits": -kits}})
                        if not took.modified_count:
                            raise HTTPException(status_code=400, detail={
                                "code": "repair_kits_required", "need": kits, "have": int(have_kits),
                                "message": f"Недостаточно ремкомплектов: нужно {kits}"})
                        await store.resource_transactions.insert_one({
                            "_id": op_id + ":kits", "id": op_id + ":kits", "type": "repair",
                            "user_id": user.get("id"), "business_id": business_id,
                            "resource_type": "repair_kits", "amount": -kits, "operation_id": op_id,
                            "created_at": now_iso})
                    deb = await _split(store, ufilter, cost_ton) if cost_ton > 0 else \
                        {"ok": True, "from_bonus": 0.0, "from_real": 0.0}
                    if not deb.get("ok"):
                        raise HTTPException(
                            status_code=400,
                            detail=f"Недостаточно средств. Нужно {cost_city} $CITY ({cost_ton:.3f} GRAM)"
                        )
                    import ledger as _ledger
                    await _ledger.record(store, "repair", cost_ton, real_ton=deb["from_real"],
                                         user_id=user.get("id"), ref=op_id, operation_id=op_id)
                    await store.transactions.insert_one(_tx_doc(user, business_id, q, deb, now_iso, op_id))
                    return deb

                try:
                    _deb = await atomic.run(db, work)
                    break
                except _Stale:
                    fresh = await db.businesses.find_one({"id": business_id}, {"_id": 0, "durability": 1})
                    try:
                        fresh_dur = float((fresh or {}).get("durability", 100))
                    except (TypeError, ValueError):
                        fresh_dur = 100.0
                    if fresh_dur >= 100:            # someone else repaired it first
                        raise HTTPException(status_code=409, detail="Бизнес уже отремонтирован")
                    continue                         # the tick wore it meanwhile: price again
            else:
                raise HTTPException(status_code=409, detail="Состояние бизнеса изменилось, повторите ремонт")

            from_bonus, from_real = _deb["from_bonus"], _deb["from_real"]
            # Get fresh balances after deduction (so frontend can update instantly)
            updated_user = await db.users.find_one(
                get_user_filter(user), {"_id": 0, "balance_ton": 1, "bonus_balance": 1}
            )
            new_balance = float(updated_user.get("balance_ton", 0) or 0) if updated_user else max(0.0, real_bal - from_real)
            new_bonus_balance = float(updated_user.get("bonus_balance", 0) or 0) if updated_user else max(0.0, bonus_bal - from_bonus)

            logger.info(f"Business {business_id} repaired by {user.get('username')} for {cost_city} $CITY")

            try:
                import quests as _quests
                _quests.fire(user, "repair", 1)
            except Exception:
                pass
            _rb = q["rb"]
            return {
                "status": "repaired",
                "cost_city": cost_city,
                "cost_paid": cost_ton,
                "cost_ton": round(cost_ton, 4),
                "repair_kits_spent": kits,
                "missing_pct": round(q["missing"], 1),
                "cost_per_pct": q["cost_per_pct"],
                "base_pct": round(_rb["base_pct"], 1),
                "double_pct": round(_rb["double_pct"], 1),
                "new_durability": 100,
                "new_balance": round(new_balance, 4),
                "new_bonus_balance": round(new_bonus_balance, 4),
                "spent": {"from_bonus": round(from_bonus, 6), "from_real": round(from_real, 6)},
            }
        except HTTPException:
            raise
        except Exception as e:
            logger.exception(f"repair_business failed for {business_id}: {e}")
            raise HTTPException(status_code=500, detail=f"Ошибка ремонта: {e}")

    return router
