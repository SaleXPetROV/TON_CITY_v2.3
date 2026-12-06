"""Business management routes (detail, upgrade, collect income).

Split from server.py — was `# ==================== BUSINESS MANAGEMENT ROUTES ====================`
section. Repair moved separately to `routes/repair.py`.
"""
from datetime import datetime, timedelta, timezone
import logging
import uuid as uuid_mod

from fastapi import APIRouter, HTTPException, Depends

from core.dependencies import get_current_user
from core.models import User
from core.helpers import (
    get_user_identifiers as _helper_gui,
    is_owner,
    get_user_filter,
    resolve_business_config,
    translate_resource_name,
)
from business_config import BUSINESSES, RESOURCE_TYPES, PATRON_BONUSES
from game_systems import (
    BusinessEconomics,
    IncomeCollector,
    PatronageSystem,
    get_production,
    get_consumption_breakdown,
    get_storage_capacity,
    get_user_production_buff,
)

logger = logging.getLogger(__name__)

REPAIR_COST_PER_PCT = {
    # Flat $CITY cost per 1% durability, by business echelon (tier) — independent
    # of level: T1 = 1, T2 = 5, T3 = 20.
    1: 1,
    2: 5,
    3: 20,
}


def create_business_mgmt_router(db):
    router = APIRouter(prefix="/api", tags=["business-mgmt"])

    async def get_user_identifiers(current_user):
        return await _helper_gui(db, current_user)

    @router.get("/business/{business_id}")
    async def get_business_details(business_id: str, current_user: User = Depends(get_current_user)):
        """Get detailed business information (config, production, patron, upgrade, repair cost)."""
        business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
        if not business:
            raise HTTPException(status_code=404, detail="Бизнес не найден")

        # Patron info
        patron_info = None
        patron_bonus = 1.0
        if business.get("patron_id"):
            patron_biz = await db.businesses.find_one({"id": business["patron_id"]}, {"_id": 0})
            if patron_biz:
                patron_type = PatronageSystem.get_patron_type(patron_biz.get("business_type"))
                patron_config = resolve_business_config(patron_biz.get("business_type"))
                patron_info = {
                    "id": patron_biz["id"],
                    "owner": patron_biz.get("owner"),
                    "type": patron_type,
                    "name": patron_config.get("name", {}),
                    "icon": patron_config.get("icon", ""),
                    "level": patron_biz.get("level", 1),
                    "bonus_type": PATRON_BONUSES.get(patron_type, {}).get("type"),
                }
                patron_bonus = PatronageSystem.get_patron_bonus_multiplier(
                    patron_type, patron_biz.get("level", 1), "income"
                )

        # Active resource-buff multiplier from owner (+8% from neuro_core, etc.)
        owner_user = await db.users.find_one({"$or": [
            {"id": business.get("owner")},
            {"wallet_address": business.get("owner")},
            {"telegram_id": business.get("owner")},
            {"username": business.get("owner")},
            {"email": business.get("owner")},
        ]}, {"active_resource_buffs": 1, "available_skins": 1, "skin_perks": 1, "skin_on": 1, "alliance_effects": 1, "_id": 0})
        user_buff_mult = get_user_production_buff(owner_user, business) if owner_user else 1.0

        # Production & pending income
        biz_type = business.get("business_type", "")
        biz_level = business.get("level", 1)
        production = BusinessEconomics.calculate_effective_production(business, patron_bonus, user_buff_mult)
        production["base_production"] = get_production(biz_type, biz_level)
        production["consumption_breakdown"] = get_consumption_breakdown(biz_type, biz_level)
        pending = IncomeCollector.calculate_pending_income(business, patron_bonus=patron_bonus, user_buff_multiplier=user_buff_mult)

        # Upgrade & repair
        can_upgrade, upgrade_cost = BusinessEconomics.can_upgrade(business)
        cur_dur = business.get("durability", 100)
        missing = 100 - cur_dur
        cfg = resolve_business_config(biz_type)
        tier = cfg.get("tier", 1)
        from business_config import repair_cost_per_pct_city as _rcp, repair_cost_breakdown as _rcb
        cost_per_pct = _rcp(biz_type, tier, biz_level)                       # admin value or tier default
        _rb = _rcb(cost_per_pct, cur_dur)                                    # every % below 50 % costs ×2
        base_cost_city = _rb["cost"]  # keep precise float; frontend rounds for display

        # Collect applied repair discount buffs for transparency in UI.
        applied_repair_buffs = []
        repair_mult = 1.0
        # 1) Patron/contract buff (per-business): Ремонтный допуск (-25%)
        try:
            from business_config import TIER3_BUFFS as _T3
            from game_systems import resolve_business_buff as _rbb
            _contract = await db.contracts.find_one(
                {"vassal_business_id": business.get("id"), "status": "active"}, {"_id": 0}
            )
            _patron_doc = None
            if business.get("patron_id"):
                _patron_doc = await db.businesses.find_one({"id": business["patron_id"]}, {"_id": 0})
            _per_biz_buff = _rbb(business, _contract, _patron_doc)
            if _per_biz_buff and _per_biz_buff.get("effect", {}).get("type") == "repair_cost_multiplier":
                v = float(_per_biz_buff["effect"].get("value", 1.0))
                repair_mult *= v
                applied_repair_buffs.append({
                    "id": _per_biz_buff.get("id"),
                    "name": _per_biz_buff.get("name"),
                    "icon": _per_biz_buff.get("icon"),
                    "percent": round((1 - v) * 100, 1),
                    "source": "patron",
                })
        except Exception:
            pass
        # 2) T3 resource buff on owner: Золотой стандарт (-20%)
        try:
            if owner_user:
                from datetime import datetime as _dt, timezone as _tz
                now_u = _dt.now(_tz.utc)
                from core.effects import resource_buffs as _resource_buffs  # tier-3 + skin buffs
                for rb in _resource_buffs(owner_user, business):
                    if rb.get("effect_type") != "repair_cost_multiplier":
                        continue
                    exp_raw = rb.get("expires_at")
                    if exp_raw:
                        try:
                            exp_dt = _dt.fromisoformat(str(exp_raw).replace('Z', '+00:00'))
                            if exp_dt <= now_u:
                                continue
                        except (ValueError, TypeError):
                            continue
                    v = float(rb.get("effect_value", 1.0))
                    repair_mult *= v
                    applied_repair_buffs.append({
                        "id": rb.get("resource_id"),
                        "name": rb.get("buff_name"),
                        "icon": rb.get("buff_icon"),
                        "percent": round((1 - v) * 100, 1),
                        "source": "resource",
                    })
        except Exception:
            pass
        # Alliance level bonus (repair −5 %)
        try:
            if owner_user:
                from game_systems import alliance_effect as _ae
                _am = _ae(owner_user, "repair_cost_multiplier")
                if _am != 1.0:
                    repair_mult *= _am
                    applied_repair_buffs.append({"id": "alliance_repair", "name": f"Альянс [{owner_user.get('alliance_tag') or ''}]",
                                                 "icon": "🛡️", "percent": round((1 - _am) * 100, 1), "source": "alliance"})
        except Exception:
            pass
        # Founder Pass investor perk (−% repair)
        try:
            if owner_user:
                import founder_pass as _fp
                _rp = float((await _fp.user_perks(db, owner_user.get("id"))).get("repair_discount_pct") or 0)
                if _rp > 0:
                    repair_mult *= (1 - _rp / 100.0)
                    applied_repair_buffs.append({"id": "founder_repair", "name": "Founder Pass", "icon": "💎",
                                                 "percent": round(_rp, 1), "source": "founder_pass"})
        except Exception:
            pass
        # 3) Tech Umbrella contract (-30%)
        try:
            _ta_contract = await db.contracts.find_one(
                {"vassal_business_id": business.get("id"), "status": "active", "type": "tech_umbrella"},
                {"_id": 0},
            )
            if _ta_contract:
                repair_mult *= 0.70
                applied_repair_buffs.append({
                    "id": "tech_umbrella",
                    "name": "Технический зонтик",
                    "icon": "🛡️",
                    "percent": 30.0,
                    "source": "contract",
                })
        except Exception:
            pass

        final_cost_city = round(base_cost_city * repair_mult, 2)
        repair_cost = {
            "cost_city": final_cost_city,
            "base_cost_city": round(base_cost_city, 2),
            "cost_per_pct": cost_per_pct,
            "base_pct": round(_rb["base_pct"], 1),
            "double_pct": round(_rb["double_pct"], 1),
            "double_factor": _rb["double_factor"],
            "missing_pct": round(missing, 1),
            "cost_ton": round(final_cost_city / 1000, 4),
            "discount_percent": round((1 - repair_mult) * 100, 1),
            "applied_buffs": applied_repair_buffs,
        }

        config = resolve_business_config(business.get("business_type"))

        return {
            "business": {
                **business,
                "config": {
                    "name": config.get("name"),
                    "tier": config.get("tier"),
                    "icon": config.get("icon"),
                    "produces": config.get("produces"),
                    "consumes": config.get("consumes", []),
                    "is_patron": config.get("is_patron", False),
                },
            },
            "patron": patron_info,
            "production": production,
            "pending_income": pending,
            "upgrade": {
                "can_upgrade": can_upgrade,
                "next_level": business.get("level", 1) + 1 if can_upgrade else None,
                "cost": upgrade_cost,
            },
            "repair": repair_cost,
        }

    @router.post("/business/{business_id}/upgrade")
    async def upgrade_business(business_id: str, current_user: User = Depends(get_current_user)):
        """Upgrade business to next level."""
        business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
        from rental import assert_not_rented as _anr
        _anr(business)                     # a rented business can't be upgraded
        if not business:
            raise HTTPException(status_code=404, detail="Бизнес не найден")

        ui = await get_user_identifiers(current_user)
        if not ui["user"] or not is_owner(business, ui["ids"]):
            raise HTTPException(status_code=403, detail="Это не ваш бизнес")
        user = ui["user"]

        # ── Level-0 (застолблённый) → Level-1: paid strictly in $CITY from the
        # REAL balance (bonus forbidden); removes the auto market lot; marks the
        # user as graduated (no more level-0 claims ever). ──
        if int(business.get("level", 1) or 0) == 0:
            _cfg = BUSINESSES.get(business.get("business_type"), {})
            _map_price_ton = float(
                business.get("zero_map_price")
                or _cfg.get("base_cost_ton")
                or _cfg.get("price_ton")
                or 0
            )
            cost_city = round(_map_price_ton * 1000.0, 2)
            real_ton = float(user.get("balance_ton", 0) or 0)
            if real_ton * 1000.0 + 1e-6 < cost_city:
                raise HTTPException(status_code=400, detail={
                    "code": "zero_upgrade_need_real",
                    "message": "Для перехода 0→1 нужен реальный баланс $CITY (бонусный не принимается)",
                    "need_city": cost_city,
                    "have_city": round(real_ton * 1000.0, 2),
                })
            # Pay FIRST, atomically: the balance is checked by the database in the same step (two parallel
            # upgrades can't both spend the same money), then claim the business; if the claim loses, refund.
            _charge = cost_city / 1000.0
            _paid = await db.users.find_one_and_update(
                {**get_user_filter(user), "balance_ton": {"$gte": _charge - 1e-9}},
                {"$inc": {"balance_ton": -_charge}})
            if not _paid:
                raise HTTPException(status_code=400, detail={
                    "code": "zero_upgrade_need_real",
                    "message": "Для перехода 0→1 нужен реальный баланс $CITY (бонусный не принимается)",
                    "need_city": cost_city,
                    "have_city": round(real_ton * 1000.0, 2),
                })
            # The upgrade does not touch the shift: a running shift simply continues
            # at level 1, and an idle business stays idle until the player starts one.
            _res = await db.businesses.find_one_and_update(
                {"id": business_id, "level": 0},
                {"$set": {"level": 1, "on_sale": False},
                 "$unset": {"is_zero_business": "", "zero_map_price": "", "zero_listing_id": "", "listing_id": "", "expires_at": "", "zero_lease_warned": "", "lease_ton_bonus": ""}},
            )
            if not _res:
                await db.users.update_one(get_user_filter(user), {"$inc": {"balance_ton": _charge}})     # refund
                raise HTTPException(status_code=409, detail="Бизнес больше недоступен для улучшения")
            await db.users.update_one(get_user_filter(user), {"$set": {"has_graduated_zero": True}})
            _lid = business.get("zero_listing_id")
            if _lid:
                await db.land_listings.delete_one({"id": _lid})
            await db.land_listings.delete_many({"business_id": business_id, "is_zero_business": True})
            await db.plots.update_one(
                {"id": business.get("plot_id")},
                {"$unset": {"on_sale": "", "listing_id": ""}, "$set": {"business.level": 1}},
            )
            await db.admin_stats.update_one(
                {"type": "treasury"},
                {"$inc": {"upgrade_income": cost_city, "total_tax": cost_city * 0.1}},
                upsert=True,
            )
            try:
                import ledger as _ledger
                await _ledger.record(db, "business_upgrade", cost_city / 1000.0, user_id=user.get("id"), ref=business_id,
                                     note="Улучшение 0 → 1")
            except Exception:
                pass
            try:
                await db.businesses.update_one(
                    {"id": business_id},
                    {"$set": {"storage.capacity": get_storage_capacity(business.get("business_type"), 1)}},
                )
            except Exception:
                pass
            tx = {
                "id": str(uuid_mod.uuid4()),
                "user_id": user.get("id"),
                "type": "business_upgrade",
                "amount": -(cost_city / 1000.0),
                "amount_city": -cost_city,
                "details": {
                    "business_id": business_id,
                    "business_type": business.get("business_type"),
                    "new_level": 1,
                    "cost_city": cost_city,
                    "zero_to_one": True,
                },
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            await db.transactions.insert_one(tx.copy())
            try:
                from routes.partner_programs import check_partner_conditions
                await check_partner_conditions(db, user.get("id"))
            except Exception as _e:
                logger.debug(f"check_partner_conditions (upgrade 0->1) failed: {_e}")
            try:
                import quests as _quests
                _quests.fire(user, "upgrade", 1)
            except Exception:
                pass
            return {
                "status": "upgraded",
                "new_level": 1,
                "shift_ends_at": business.get("shift_ends_at"),
                "cost_paid": {"city": cost_city},
                "new_balance": (real_ton - cost_city / 1000.0) * 1000,
            }

        can_upgrade, cost = BusinessEconomics.can_upgrade(business)
        if not can_upgrade:
            raise HTTPException(status_code=400, detail="Достигнут максимальный уровень")

        _up_bonus = float(user.get("bonus_balance", 0) or 0)
        _up_real = float(user.get("balance_ton", 0) or 0)
        if (_up_bonus + _up_real) * 1000 < cost.get("city", cost.get("ton", 0)):
            raise HTTPException(status_code=400, detail="Недостаточно $CITY для улучшения")

        # The resource of the upgrade: only the player's own units. The reward unit (`<res>_tutorial`, the tier-3
        # resource of the guide / «Путь новичка») is never spent on an upgrade — it is only a buff (owner's rule).
        _take_reg = _take_tut = 0
        if cost.get("resource_type") and cost.get("resource_amount", 0) > 0:
            _res_all = user.get("resources", {}) or {}
            _reg = int(float(_res_all.get(cost["resource_type"], 0) or 0))
            current_resource = _reg
            _take_reg = min(_reg, int(cost["resource_amount"]))
            _take_tut = 0
            if current_resource < cost["resource_amount"]:
                res_name = translate_resource_name(cost["resource_type"])
                # Structured detail so the frontend can localize into the user's
                # selected language (resource name + need/have).
                raise HTTPException(
                    status_code=400,
                    detail={
                        "code": "insufficient_resource",
                        "resource": cost["resource_type"],
                        "need": cost["resource_amount"],
                        "have": int(current_resource),
                        "message": f"Недостаточно {res_name}: нужно {cost['resource_amount']}, есть {int(current_resource)}",
                    },
                )

        upgrade_data = BusinessEconomics.upgrade_business(business)

        upgrade_city_cost = cost.get("city", cost.get("ton", 0))
        upgrade_ton_cost = upgrade_city_cost / 1000.0
        # Bonus funds first, then real balance.
        _up_from_bonus = min(_up_bonus, upgrade_ton_cost)
        _up_from_real = upgrade_ton_cost - _up_from_bonus

        # 1) pay money + resource in ONE conditional step: the database checks that everything is still there
        #    (parallel upgrades of several businesses can't spend the same balance / units twice)
        _flt = dict(get_user_filter(user))
        _inc = {}
        if _up_from_bonus > 0:
            _flt["bonus_balance"] = {"$gte": _up_from_bonus - 1e-9}
            _inc["bonus_balance"] = -_up_from_bonus
        if _up_from_real > 0:
            _flt["balance_ton"] = {"$gte": _up_from_real - 1e-9}
            _inc["balance_ton"] = -_up_from_real
        if cost.get("resource_type") and cost.get("resource_amount", 0) > 0 and _take_reg:
            _rk = f"resources.{cost['resource_type']}"
            _flt[_rk] = {"$gte": _take_reg}
            _inc[_rk] = -_take_reg
        if _inc:
            if not await db.users.find_one_and_update(_flt, {"$inc": _inc}):
                raise HTTPException(status_code=409, detail="Баланс или ресурсы изменились — обновите страницу и попробуйте ещё раз")
        # 2) claim the level we priced (a parallel upgrade of the SAME business can't be paid twice); refund on loss
        _claim = await db.businesses.update_one({"id": business_id, "level": business.get("level")}, {"$set": upgrade_data})
        if _claim.modified_count != 1:
            if _inc:
                await db.users.update_one(get_user_filter(user), {"$inc": {k: -v for k, v in _inc.items()}})
            raise HTTPException(status_code=409, detail="Бизнес уже улучшается — обновите страницу")

        await db.admin_stats.update_one(
            {"type": "treasury"},
            {"$inc": {"upgrade_income": upgrade_city_cost, "total_tax": upgrade_city_cost * 0.1}},
            upsert=True,
        )
        try:
            import ledger as _ledger
            await _ledger.record(db, "business_upgrade", upgrade_ton_cost, real_ton=_up_from_real, user_id=user.get("id"),
                                 ref=business_id, note=f"Улучшение до ур. {upgrade_data.get('level', '')}")
        except Exception:
            pass

        logger.info(
            f"Business {business_id} upgraded to level {upgrade_data['level']} by {user.get('username')}"
        )

        tx = {
            "id": str(uuid_mod.uuid4()),
            "user_id": user.get("id"),
            "type": "business_upgrade",
            "amount": -upgrade_ton_cost,
            "amount_city": -upgrade_city_cost,
            "details": {
                "business_id": business_id,
                "business_type": business.get("business_type"),
                "new_level": upgrade_data["level"],
                "cost_city": upgrade_city_cost,
            },
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.transactions.insert_one(tx.copy())

        try:
            from routes.partner_programs import check_partner_conditions
            await check_partner_conditions(db, user.get("id"))
        except Exception as _e:
            logger.debug(f"check_partner_conditions (upgrade) failed: {_e}")

        try:
            import quests as _quests
            _quests.fire(user, "upgrade", 1)
        except Exception:
            pass
        return {
            "status": "upgraded",
            "new_level": upgrade_data["level"],
            "new_capacity": upgrade_data.get("storage.capacity", 0),
            "cost_paid": cost,
            "new_balance": (user.get("balance_ton", 0) - upgrade_ton_cost) * 1000,
        }

    @router.get("/business/{business_id}/upgrade-cost")
    async def get_upgrade_cost(business_id: str, current_user: User = Depends(get_current_user)):
        """Get upgrade cost details for a business (production/storage before & after)."""
        business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
        if not business:
            raise HTTPException(status_code=404, detail="Бизнес не найден")

        # Level-0 (застолблённый) → Level-1 special case: cost = current map price
        # in $CITY (paid from real balance). Normal cost table starts at level 2.
        if int(business.get("level", 1) or 0) == 0:
            _cfg = BUSINESSES.get(business.get("business_type"), {})
            _map_ton = float(business.get("zero_map_price") or _cfg.get("base_cost_ton") or _cfg.get("price_ton") or 0)
            _bt0 = business.get("business_type", "")
            return {
                "can_upgrade": True,
                "current_level": 0,
                "next_level": 1,
                "cost": {"city": round(_map_ton * 1000.0, 2)},
                "resource_meta": None,
                "current_production": get_production(_bt0, 1),
                "next_production": get_production(_bt0, 1),
                "current_storage": get_storage_capacity(_bt0, 1),
                "next_storage": get_storage_capacity(_bt0, 1),
                "current_consumption": get_consumption_breakdown(_bt0, 1),
                "next_consumption": get_consumption_breakdown(_bt0, 1),
                "zero_to_one": True,
            }

        can_upgrade, cost = BusinessEconomics.can_upgrade(business)
        current_level = business.get("level", 1)
        biz_type = business.get("business_type", "")
        next_level = current_level + 1 if can_upgrade else None

        current_production = get_production(biz_type, current_level)
        next_production = get_production(biz_type, next_level) if next_level else None
        current_storage = get_storage_capacity(biz_type, current_level)
        next_storage = get_storage_capacity(biz_type, next_level) if next_level else None

        resource_meta = None
        if cost and cost.get("resource_type"):
            rt = cost["resource_type"]
            meta = RESOURCE_TYPES.get(rt, {})
            resource_meta = {
                "id": rt,
                "name_ru": meta.get("name_ru", rt),
                "name_en": meta.get("name_en", rt),
                "icon": meta.get("icon", "📦"),
            }

        current_consumption = get_consumption_breakdown(biz_type, current_level)
        next_consumption = get_consumption_breakdown(biz_type, next_level) if next_level else None

        # what the player has of the upgrade resource (own units only: the reward unit does not count for an upgrade)
        resource_have = None
        if cost and cost.get("resource_type"):
            _u = await db.users.find_one({"id": current_user.id}, {"_id": 0, "resources": 1}) or {}
            _r = _u.get("resources") or {}
            resource_have = int(float(_r.get(cost["resource_type"], 0) or 0))

        return {
            "can_upgrade": can_upgrade,
            "resource_have": resource_have,
            "current_level": current_level,
            "next_level": next_level,
            "cost": cost,
            "resource_meta": resource_meta,
            "current_production": current_production,
            "next_production": next_production,
            "current_storage": current_storage,
            "next_storage": next_storage,
            "current_consumption": current_consumption,
            "next_consumption": next_consumption,
        }

    @router.post("/business/{business_id}/collect")
    async def collect_business_income(business_id: str, current_user: User = Depends(get_current_user)):
        """Collect accumulated income from business."""
        business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
        if not business:
            raise HTTPException(status_code=404, detail="Бизнес не найден")

        ui = await get_user_identifiers(current_user)
        if not ui["user"] or not is_owner(business, ui["ids"]):
            raise HTTPException(status_code=403, detail="Это не ваш бизнес")

        patron_wallet = None
        if business.get("patron_id"):
            patron_biz = await db.businesses.find_one({"id": business["patron_id"]}, {"_id": 0})
            if patron_biz:
                patron_wallet = patron_biz.get("owner")

        collection = IncomeCollector.collect_income(business, patron_wallet)

        if collection.get("halted"):
            raise HTTPException(status_code=400, detail="Производство остановлено - нужен ремонт")

        if collection["collected"] <= 0:
            return {"status": "nothing_to_collect", "hours": collection["hours"]}

        user_filter = get_user_filter(ui["user"])
        await db.users.update_one(
            user_filter,
            {"$inc": {
                "balance_ton": collection["player_receives"],
                "total_income": collection["player_receives"],
            }},
        )

        if patron_wallet and collection["patron_receives"] > 0:
            await db.users.update_one(
                {"wallet_address": patron_wallet},
                {"$inc": {
                    "balance_ton": collection["patron_receives"],
                    "total_income": collection["patron_receives"],
                }},
            )

        await db.admin_stats.update_one(
            {"type": "treasury"},
            {"$inc": {
                "business_tax": collection["treasury_receives"],
                "total_tax": collection["treasury_receives"],
            }},
            upsert=True,
        )

        await db.businesses.update_one(
            {"id": business_id},
            {"$set": {"last_collection": datetime.now(timezone.utc).isoformat()}},
        )

        logger.info(f"Collected {collection['collected']} GRAM from business {business_id}")

        try:
            import quests as _quests
            _quests.fire(ui["user"], "collect", 1)
        except Exception:
            pass
        return {
            "status": "collected",
            "gross_income": collection["collected"],
            "player_receives": collection["player_receives"],
            "treasury_tax": collection["treasury_receives"],
            "patron_tax": collection["patron_receives"],
            "hours_accumulated": collection["hours"],
        }

    return router
