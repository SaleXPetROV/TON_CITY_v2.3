"""«My businesses»: the list, active buffs, warehouse, what a business earns."""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends

from business_config import BUSINESSES, get_production, TIER3_BUFFS, get_warehouse_weight, get_consumption_breakdown
from game_systems import (
    BusinessEconomics, buff_multiplier, resolve_business_buff, get_user_production_buff, PatronageSystem,
)
from core.fast_json import ready
from core.helpers import resolve_owner_keys, owner_businesses_query, get_businesses_query
from core import warehouse as warehouse_rules
from core.business_rules import (
    SHIFT_DURATION_HOURS, auto_operates as _auto_operates, shift_is_active as _shift_is_active,
)
from api.access import get_current_user
from api.base import db, logger, resolve_business_config
from api.catalog import get_user_identifiers
from api.models import User

api_router = APIRouter(prefix="/api")


# ==================== MY BUSINESSES ROUTES ====================

async def get_user_active_buff(user_id: str) -> dict:
    """Get the highest-priority active TIER3 buff for a user.

    Considers both:
      • per-business `contract_buff` on the user's businesses (active + non-expired contract)
      • patron's `patron_buff` via `patron_id` linkage
    Returns the first matching buff dict (TIER3_BUFFS entry) or {}.
    """
    if not user_id:
        return {}
    # Pull all of the user's businesses + their active contracts in two queries.
    owner_keys = await resolve_owner_keys(db, user_id)
    user_bizs = await db.businesses.find(owner_businesses_query(owner_keys), {"_id": 0}).to_list(50)
    biz_ids = [b.get("id") for b in user_bizs if b.get("id")]
    contracts_by_biz = {}
    if biz_ids:
        async for c in db.contracts.find(
            {"vassal_business_id": {"$in": biz_ids}, "status": "active"}, {"_id": 0}
        ):
            contracts_by_biz[c["vassal_business_id"]] = c

    for biz in user_bizs:
        contract = contracts_by_biz.get(biz.get("id"))
        patron_doc = None
        if biz.get("patron_id"):
            patron_doc = await db.businesses.find_one({"id": biz["patron_id"]}, {"_id": 0})
        buff = resolve_business_buff(biz, contract, patron_doc)
        if buff:
            return buff
    return {}


async def get_user_active_buffs_all(user_id: str, _db=None) -> list:
    """Return list of all active buffs across user's businesses (deduped by id).

    Includes BOTH sources:
      • patron/contract (TIER3_BUFFS entries via resolve_business_buff)
      • user-activated T3 resource buffs (active_resource_buffs with effect_type)

    Each item has shape: {"id", "name", "effect": {"type", "value"}, "source": "patron"|"resource"}
    """
    if not user_id:
        return []
    _d = _db if _db is not None else db        # the economic tick passes its own handle
    owner_keys = await resolve_owner_keys(_d, user_id)
    user_bizs = await _d.businesses.find(owner_businesses_query(owner_keys), {"_id": 0}).to_list(50)
    biz_ids = [b.get("id") for b in user_bizs if b.get("id")]
    contracts_by_biz = {}
    if biz_ids:
        async for c in _d.contracts.find(
            {"vassal_business_id": {"$in": biz_ids}, "status": "active"}, {"_id": 0}
        ):
            contracts_by_biz[c["vassal_business_id"]] = c
    seen, out = set(), []
    for biz in user_bizs:
        contract = contracts_by_biz.get(biz.get("id"))
        patron_doc = None
        if biz.get("patron_id"):
            patron_doc = await _d.businesses.find_one({"id": biz["patron_id"]}, {"_id": 0})
        buff = resolve_business_buff(biz, contract, patron_doc)
        if buff and buff.get("id") and buff["id"] not in seen:
            seen.add(buff["id"])
            out.append({**buff, "source": "patron"})

    # Include user-activated T3 resource buffs
    user_doc = await _d.users.find_one(
        {"$or": [{"id": user_id}, {"wallet_address": user_id}, {"email": user_id}]},
        {"_id": 0, "active_resource_buffs": 1, "available_skins": 1, "skin_perks": 1, "skin_on": 1, "alliance_effects": 1, "alliance_tag": 1},
    )
    if user_doc:
        from datetime import datetime as _dt, timezone as _tz
        from core.effects import resource_buffs as _resource_buffs          # tier-3 + skin account buffs
        now_u = _dt.now(_tz.utc)
        # the account's buffs: a skin's sale-tax / withdrawal buff while it still stands on one of his businesses
        # (looked up by id — user_bizs is capped at 50; no query for players without such a skin)
        import skin_perks as _sp
        _wearing = set()
        _on_ids = _sp.account_skin_business_ids(user_doc)
        if _on_ids:
            async for b in _d.businesses.find({**owner_businesses_query(owner_keys), "id": {"$in": _on_ids}},
                                              {"_id": 0, "id": 1, "skin_group": 1}):
                _wearing.add((b.get("id"), b.get("skin_group")))
        for rb in _resource_buffs(user_doc, wearing=_wearing):
            if not isinstance(rb, dict):
                continue
            effect_type = rb.get("effect_type")
            effect_value = rb.get("effect_value")
            if not effect_type or effect_value is None:
                continue
            exp_raw = rb.get("expires_at")
            if exp_raw:
                try:
                    exp_dt = _dt.fromisoformat(str(exp_raw).replace('Z', '+00:00'))
                    if exp_dt <= now_u:
                        continue
                except (ValueError, TypeError):
                    continue
            rid = rb.get("resource_id") or f"res_{effect_type}"
            if rid in seen:
                continue
            seen.add(rid)
            out.append({
                "id": rid,
                "name": rb.get("buff_name") or rid,
                "icon": rb.get("buff_icon", ""),
                "description": rb.get("buff_description", ""),
                "effect": {"type": effect_type, "value": float(effect_value)},
                "source": "skin" if rb.get("source") == "skin" else "resource",
            })
    # Founder Pass investor perks (−% sale tax / withdrawal fee / repair) while the player has an active share
    try:
        import founder_pass as _fp
        _uid_fp = user_id
        if user_doc is not None:
            _u_id = await _d.users.find_one({"$or": [{"id": user_id}, {"wallet_address": user_id}, {"email": user_id}]},
                                            {"_id": 0, "id": 1})
            _uid_fp = (_u_id or {}).get("id") or user_id
        for _b in _fp.perk_buffs(await _fp.user_perks(_d, _uid_fp)):
            if _b["id"] not in seen:
                seen.add(_b["id"])
                out.append(_b)
    except Exception:
        pass
    # Alliance level bonuses (market tax −1 p.p., repair, production, storage) — alliances.effects_for_level
    try:
        for _et, _v in ((user_doc or {}).get("alliance_effects") or {}).items():
            _bid = f"alliance_{_et}"
            if _bid not in seen:
                seen.add(_bid)
                out.append({"id": _bid, "name": f"Альянс [{(user_doc or {}).get('alliance_tag') or ''}]", "icon": "🛡️",
                            "description": "", "effect": {"type": _et, "value": float(_v)}, "source": "alliance"})
    except Exception as _e:
        logger.debug(f"alliance buffs skipped: {_e}")
    return out


def _buff_value_for(buffs, effect_type, default=1.0):
    """Find the strongest matching effect among the list of buffs.

    For additive reductions (e.g. trade_tax_reduction) we sum across multiple sources
    (patron + resource buffs stacking) instead of picking a single best.
    """
    additive_types = ("trade_tax_reduction",)
    if effect_type in additive_types:
        total = 0.0
        found = False
        for b in buffs or []:
            eff = (b or {}).get("effect") or {}
            if eff.get("type") != effect_type:
                continue
            try:
                total += float(eff.get("value", 0.0))
                found = True
            except (TypeError, ValueError):
                continue
        return total if found else default

    # Founder Pass perks and skin buffs (skin_perks.py) stack ON TOP of the best resource / patron buff (multiplied; a skin crit chance is added),
    # they don't compete with it — the same as the production tick multiplies a skin buff with a tier-3 one.
    founder, skin_add = 1.0, 0.0
    best = None
    for b in buffs or []:
        eff = (b or {}).get("effect") or {}
        if eff.get("type") != effect_type:
            continue
        src = (b or {}).get("source")
        if src == "skin" and effect_type == "crit_chance_bonus":       # a chance adds
            try:
                skin_add += float(eff.get("value", 0.0))
            except (TypeError, ValueError):
                pass
            continue
        if src in ("founder_pass", "skin"):
            try:
                founder *= float(eff.get("value", 1.0))
            except (TypeError, ValueError):
                pass
            continue
        try:
            v = float(eff.get("value", default))
        except (TypeError, ValueError):
            continue
        if best is None:
            best = v
        else:
            # For multipliers like 0.70 (smaller = better) keep the best for the user;
            # For bonuses like trade_slots_bonus (additive, larger = better) keep max.
            if effect_type in ("trade_slots_bonus", "crit_chance_bonus", "free_cycle_chance"):
                best = max(best, v)
            else:
                best = min(best, v) if v < 1.0 else max(best, v)
    if best is None:
        best = default * founder if founder != 1.0 else default
        return best + skin_add if skin_add else best
    return best * founder + skin_add


@api_router.get("/my/active-buff-multipliers")
async def my_active_buff_multipliers(current_user: User = Depends(get_current_user)):
    """Aggregated multipliers from currently active buffs (patron+resource), used by UI for previews
    (sale tax, withdrawal fee, repair cost, trade slots, etc.). Stacking is multiplicative for
    *_multiplier types and additive (max) for *_bonus types — matching the actual server math.
    """
    ui = await get_user_identifiers(current_user)
    primary = ui.get("primary_id")
    buffs = await get_user_active_buffs_all(primary) if primary else []

    mult_types = {
        "repair_cost_multiplier",
        "consumption_multiplier",
        "production_multiplier",
        "trade_fee_multiplier",
        "withdrawal_fee_multiplier",
        "wear_reduction",
        "storage_multiplier",
    }
    add_types = {"trade_slots_bonus", "crit_chance_bonus", "free_cycle_chance"}
    # Additive percentage-point reductions on tax rate.
    reduction_types = {"trade_tax_reduction"}

    multipliers = {t: 1.0 for t in mult_types}
    bonuses = {t: 0.0 for t in add_types}
    reductions = {t: 0.0 for t in reduction_types}

    contributing = {t: [] for t in (mult_types | add_types | reduction_types)}

    for b in buffs:
        eff = (b or {}).get("effect") or {}
        et = eff.get("type")
        try:
            v = float(eff.get("value"))
        except (TypeError, ValueError):
            continue
        item = {
            "id": b.get("id"),
            "name": b.get("name"),
            "icon": b.get("icon"),
            "value": v,
            "source": b.get("source", "patron"),
        }
        if et in mult_types:
            multipliers[et] *= v
            contributing[et].append(item)
        elif et in add_types:
            bonuses[et] = max(bonuses[et], v)
            contributing[et].append(item)
        elif et in reduction_types:
            reductions[et] += v
            contributing[et].append(item)

    return {
        "multipliers": {k: round(v, 4) for k, v in multipliers.items()},
        "bonuses": {k: round(v, 4) for k, v in bonuses.items()},
        "reductions": {k: round(v, 4) for k, v in reductions.items()},
        "contributing": contributing,
    }


@api_router.get("/my/businesses")
async def get_my_businesses_full(current_user: User = Depends(get_current_user)):
    """Thin wrapper that surfaces the SPECIFIC failure to the client.

    The global exception handler masks any unexpected error as a generic
    'internal error', which hides WHY the "My Businesses" page failed to load.
    Here we log the full traceback (tag [MYBIZ]) and return the concrete error
    type + message in the 500 detail so the UI notification can show exactly
    what broke."""
    try:
        return ready(await _get_my_businesses_full_impl(current_user))
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("[MYBIZ] /api/my/businesses FAILED for user=%s",
                         getattr(current_user, "id", None))
        raise HTTPException(
            status_code=500,
            detail=f"/api/my/businesses failed: {type(e).__name__}: {e}",
        )


async def _get_my_businesses_full_impl(current_user: User):
    """Get all user's businesses with full details"""
    # Search using unified helper
    ui = await get_user_identifiers(current_user)
    if not ui["user"]:
        return {"businesses": [], "summary": {"total_businesses": 0, "total_pending_income": 0, "total_hourly_income": 0, "total_daily_income": 0}}
    
    query = get_businesses_query(ui["ids"])
    # Trial Center feature has been removed. Any legacy is_trial docs left in the
    # DB must NOT appear here (nor count toward the 3-business/plot limits).
    query = {"$and": [query, {"is_trial": {"$ne": True}}]}
    businesses = await db.businesses.find(query, {"_id": 0}).to_list(50)

    # ── DRIFT-TOLERANT SANITIZATION ─────────────────────────────────────────
    # Long-lived accounts can accumulate slightly "off" numeric values in Mongo
    # (a resource amount, storage capacity, durability or level stored as None
    # or a non-numeric string). The heavy income/warehouse math below calls
    # float()/int()/comparisons on those values and would raise → HTTP 500 →
    # the "My Businesses" page shows NOTHING and the app throws a load error.
    # We coerce every numeric field back to a safe number up-front so EVERY
    # account renders its real businesses. (This mirrors the User-model
    # coercion that fixed the endless-99% /auth/me crash.)
    def _num(v, default=0.0):
        try:
            if v is None or v == "":
                return default
            return float(v)
        except (ValueError, TypeError):
            return default

    def _sanitize_resource_map(m):
        if not isinstance(m, dict):
            return {}
        return {k: _num(v, 0.0) for k, v in m.items()}

    if isinstance(ui.get("user"), dict):
        ui["user"]["resources"] = _sanitize_resource_map(ui["user"].get("resources", {}))

    for _b in businesses:
        if not isinstance(_b, dict):
            continue
        _st = _b.get("storage")
        if isinstance(_st, dict):
            _st["capacity"] = _num(_st.get("capacity", 0), 0.0)
            _st["items"] = _sanitize_resource_map(_st.get("items", {}))
        else:
            _b["storage"] = {"capacity": 0.0, "items": {}}
        # durability / level / xp used in comparisons & arithmetic below.
        _b["durability"] = _num(_b.get("durability", 100), 100.0)
        _lvl = _b.get("level", 1)
        try:
            _b["level"] = int(float(_lvl)) if _lvl not in (None, "") else 1
        except (ValueError, TypeError):
            _b["level"] = 1
        _b["xp"] = _num(_b.get("xp", 0), 0.0)
    # ─────────────────────────────────────────────────────────────────────────

    # Active resource-buff multiplier (e.g. neuro_core +8%) applies to all owner's businesses; a buffed skin adds its
    # own on the one business it stands on (skin_perks.skin_mult below)
    import skin_perks as _sp
    user_buff_mult = get_user_production_buff(ui["user"])
    from core.effects import leave_penalty as _leave_penalty, leave_penalty_mult as _leave_penalty_mult
    _leave_mult = _leave_penalty_mult(ui["user"])

    # Resource-buff consumption multiplier (e.g. bio_module -10%). Stacks with patron's (e.g. lean_production -5%).
    user_cons_mult = 1.0
    try:
        now_u = datetime.now(timezone.utc)
        from core.effects import resource_buffs as _resource_buffs          # tier-3 + skin buffs
        for rb in _resource_buffs(ui["user"]):
            if not isinstance(rb, dict):
                continue
            if rb.get("effect_type") != "consumption_multiplier":
                continue
            exp_raw = rb.get("expires_at")
            if exp_raw:
                try:
                    exp_dt = datetime.fromisoformat(str(exp_raw).replace('Z', '+00:00'))
                    if exp_dt <= now_u:
                        continue
                except (ValueError, TypeError):
                    continue
            try:
                user_cons_mult *= float(rb.get("effect_value", 1.0))
            except (TypeError, ValueError):
                pass
    except Exception:
        user_cons_mult = 1.0

    # Pre-fetch alliance/contract buffs for all vassal businesses (avoid N+1).
    # Map: vassal_business_id -> active buff dict (TIER3_BUFFS entry) or {} if none.
    biz_buff_map: dict[str, dict] = {}
    biz_ids = [b["id"] for b in businesses if b.get("id")]
    active_contracts_by_biz: dict[str, dict] = {}
    if biz_ids:
        async for c in db.contracts.find(
            {"vassal_business_id": {"$in": biz_ids}, "status": "active"},
            {"_id": 0},
        ):
            active_contracts_by_biz[c["vassal_business_id"]] = c

    # Cache patron business docs (lookup by id)
    patron_biz_cache: dict[str, dict] = {}

    async def _get_patron_biz(pid: str):
        if not pid:
            return None
        if pid in patron_biz_cache:
            return patron_biz_cache[pid]
        doc = await db.businesses.find_one({"id": pid}, {"_id": 0})
        patron_biz_cache[pid] = doc
        return doc

    for _biz in businesses:
        contract_doc = active_contracts_by_biz.get(_biz.get("id"))
        patron_doc = await _get_patron_biz(_biz.get("patron_id")) if _biz.get("patron_id") else None
        biz_buff_map[_biz["id"]] = resolve_business_buff(_biz, contract_doc, patron_doc)

    # Calculate global weighted warehouse totals (personal + business storage)
    try:
        from boosters import auto_shift_active as _auto_shift_active
        _auto_shift_on = _auto_shift_active(ui["user"])
    except Exception:
        _auto_shift_on = False
    # Boosters / buffs in force, shown in the business info with the time left.
    # Account-wide ones act on EVERY business of the player (level 0 included).
    _acct_buffs = []
    try:
        _u = ui["user"] or {}
        _nowb = datetime.now(timezone.utc)
        def _future(ts):
            try:
                _d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
                _d = _d if _d.tzinfo else _d.replace(tzinfo=timezone.utc)
                return _d.isoformat() if _d > _nowb else None
            except Exception:
                return None
        if _future(_u.get("auto_shift_until")):
            _acct_buffs.append({"kind": "auto_shift", "icon": "🔁", "until": _future(_u.get("auto_shift_until"))})
        if _future(_u.get("decay_protected_until")):
            _acct_buffs.append({"kind": "warehouse_guard", "icon": "🛡️", "until": _future(_u.get("decay_protected_until"))})
        for _rb in (_u.get("active_resource_buffs") or []):
            if isinstance(_rb, dict) and _future(_rb.get("expires_at")):
                from routes.buffs import RESOURCE_BUFFS as _RB
                _rid = str(_rb.get("resource_id") or "").replace("_tutorial", "")
                _cfg = _RB.get(_rid, {})
                _acct_buffs.append({"kind": "resource", "resource": _rid, "icon": _rb.get("icon") or _cfg.get("icon") or "💎",
                                    "name": _rb.get("name") or _cfg.get("name"),
                                    "effect_type": _rb.get("effect_type") or _cfg.get("effect_type"),
                                    "effect_value": _rb.get("effect_value") if _rb.get("effect_value") is not None else _cfg.get("effect_value"),
                                    "until": _future(_rb.get("expires_at"))})
    except Exception as _be:
        logger.debug(f"active buffs: {_be}")
    # ONE warehouse rule for the whole game (core/warehouse.py): weighted
    # resources + active market lots vs. buffed business storage (min 50).
    _wh = await warehouse_rules.user_warehouse(db, ui["user"], businesses=businesses, buff_map=biz_buff_map)
    total_warehouse_used = _wh["used"]
    total_warehouse_capacity = _wh["capacity"]

    # Pre-fetch active alliance counts per T3 business owned by the user (for "n/25" badge)
    t3_biz_ids = [
        b["id"] for b in businesses
        if b.get("id") and BUSINESSES.get(b.get("business_type", ""), {}).get("tier", 1) == 3
    ]
    active_alliances_per_biz: dict = {}
    if t3_biz_ids:
        for tid in t3_biz_ids:
            active_alliances_per_biz[tid] = await db.contracts.count_documents(
                {"patron_business_id": tid, "status": {"$in": ["active", "proposed"]}}
            )

    result = []
    total_hourly = 0
    # M11: stacked multipliers after the server caps, the same rule as the tick
    from core import production as _production
    try:
        import blackout as _bk_fx
        _fx_cfg = _production.effect_configuration(await _bk_fx.district_multipliers(db))
    except Exception as _fe:
        logger.debug(f"production effects: {_fe}")
        _fx_cfg = None
    
    for biz in businesses:
        try:
            config = resolve_business_config(biz.get("business_type"))

            # Resolve alliance/contract buff for this business (storage/production/consumption)
            biz_buff = biz_buff_map.get(biz.get("id"), {})
            prod_mult_from_buff = buff_multiplier(biz_buff, "production_multiplier", 1.0)
            cons_mult_from_buff = buff_multiplier(biz_buff, "consumption_multiplier", 1.0)
            storage_mult_from_buff = buff_multiplier(biz_buff, "storage_multiplier", 1.0)

            # Get patron info if exists (NOTE: legacy PATRONAGE_EFFECTS production bonus disabled per spec —
            # patron value comes from the chosen TIER3_BUFFS only, not from the T3-type's auto +5..15%).
            patron_bonus = 1.0
            patron_info = None
            if biz.get("patron_id"):
                patron = await _get_patron_biz(biz["patron_id"])
                if patron:
                    patron_type = PatronageSystem.get_patron_type(patron.get("business_type"))
                    # patron_bonus intentionally left at 1.0 — disabled by design.
                    patron_config_info = resolve_business_config(patron.get("business_type"))
                    # Surface the patron's currently-chosen buff so the UI can show it
                    # even when no alliance contract is active for this vassal yet.
                    pb_id = patron.get("patron_buff")
                    pb_data = TIER3_BUFFS.get(pb_id) if pb_id else None
                    patron_info = {
                        "id": patron["id"],
                        "type": patron_type,
                        "name": patron_config_info.get("name", {}),
                        "icon": patron_config_info.get("icon", ""),
                        "level": patron.get("level", 1),
                        "patron_buff": {
                            "id": pb_data.get("id"),
                            "name": pb_data.get("name"),
                            "icon": pb_data.get("icon"),
                            "description": pb_data.get("description"),
                            "effect": pb_data.get("effect"),
                        } if pb_data else None,
                    }

            # Calculate production — fold alliance buff's production_multiplier into user_buff_mult
            biz_type = biz.get("business_type", "")
            biz_level = biz.get("level", 1)
            effective_user_buff = user_buff_mult * prod_mult_from_buff * _sp.skin_mult(ui["user"], biz, "production_multiplier")
            biz_cons_mult = user_cons_mult * _sp.skin_mult(ui["user"], biz, "consumption_multiplier")
            if _fx_cfg and _fx_cfg["enforce_caps"]:      # M11: the preview obeys the tick's caps
                effective_user_buff = min(effective_user_buff, float(_production.MAX_OUTPUT))
                biz_cons_mult = max(biz_cons_mult, float(_production.MIN_INPUT) / (cons_mult_from_buff or 1.0))
            effective_user_buff *= _leave_mult           # left an alliance: after the cap, the same as the tick
            production = BusinessEconomics.calculate_effective_production(biz, patron_bonus, effective_user_buff)
            production["base_production"] = get_production(biz_type, biz_level)
            # Show buffed consumption breakdown (patron × user resource buff, e.g. lean_production × bio_module)
            _raw_consumption = get_consumption_breakdown(biz_type, biz_level) or {}
            total_cons_mult = cons_mult_from_buff * biz_cons_mult
            if total_cons_mult != 1.0:
                production["consumption_breakdown"] = {
                    r: round(v * total_cons_mult, 4) for r, v in _raw_consumption.items()
                }
            else:
                production["consumption_breakdown"] = _raw_consumption
            production["consumption_multiplier"] = total_cons_mult
            production["consumption_multiplier_patron"] = cons_mult_from_buff
            production["consumption_multiplier_resource"] = biz_cons_mult
            # Attach buff info for UI transparency
            production["alliance_buff"] = {
                "id": biz_buff.get("id"),
                "name": biz_buff.get("name"),
                "icon": biz_buff.get("icon"),
                "description": biz_buff.get("description"),
                "effect": biz_buff.get("effect"),
            } if biz_buff else None
            total_hourly += production.get("income_after_tax", 0)

            # Storage info — apply Глубокие закрома (storage_multiplier) from active buff
            storage = biz.get("storage", {})
            capacity = storage.get("capacity", 0)
            if storage_mult_from_buff != 1.0:
                capacity = int(capacity * storage_mult_from_buff)
            items = storage.get("items", {})
            # business.storage.items are NOT added to total_warehouse_used (already in user.resources)
            biz_items_used = sum(float(v) * get_warehouse_weight(res) for res, v in items.items() if v > 0)

            # Working/Idle status
            # Local fullness: this business's produced items fill its own capacity
            is_storage_full = (biz_items_used >= capacity) if capacity > 0 else False
            # Global fullness: total weighted city warehouse is full
            is_global_full = total_warehouse_capacity > 0 and total_warehouse_used >= total_warehouse_capacity
            durability = biz.get("durability", 100)

            # Determine WHY a business would be idle (used only for the label).
            consumption = get_consumption_breakdown(biz_type, biz_level)
            user_resources = ui["user"].get("resources", {}) if ui.get("user") else {}
            has_resources = True
            # [quests/onboarding] names + shortfall of every missing input, used by
            # the "your business is idle — buy X on the market" hint in the UI.
            missing_resources = []
            _total_cons = cons_mult_from_buff * biz_cons_mult
            if consumption:
                for resource, daily_amount in consumption.items():
                    needed_for_tick = (daily_amount * _total_cons) / 24.0
                    available = user_resources.get(resource, 0)
                    if needed_for_tick > 0 and available < needed_for_tick:
                        has_resources = False
                        try:
                            missing_resources.append({
                                "resource": resource,
                                "available": round(float(available or 0), 2),
                                "needed_per_hour": round(float(needed_for_tick), 2),
                                "needed_per_day": round(float(daily_amount * _total_cons), 2),
                            })
                        except (TypeError, ValueError):
                            missing_resources.append({"resource": resource})

            # Source of truth = the economic tick. The tick (background_tasks) is what
            # ACTUALLY produces/consumes and writes `is_active`/`work_status` every
            # minute, accounting for resources AND the running storage cap. Trusting it
            # here keeps the displayed badge consistent with real production (fixes the
            # "business is clearly working but shows Простаивает" desync). We fall back
            # to a live computation only when the business has never ticked yet.
            stored_active = biz.get("is_active")
            if durability <= 0:
                work_status = "stopped"
                work_status_reason = "durability_zero"
            elif stored_active is True:
                work_status = "working"
                work_status_reason = None
            elif stored_active is False:
                work_status = "idle"
                if not has_resources:
                    work_status_reason = "no_resources"
                elif is_storage_full or is_global_full:
                    work_status_reason = "storage_full"
                else:
                    # Tick idled it but resources/space look fine now — likely a
                    # transient supply-chain gap; surface the generic reason.
                    work_status_reason = "no_resources"
            else:
                # Never ticked → live fallback.
                if is_storage_full or is_global_full:
                    work_status = "idle"
                    work_status_reason = "storage_full"
                elif not has_resources:
                    work_status = "idle"
                    work_status_reason = "no_resources"
                else:
                    work_status = "working"
                    work_status_reason = None

            # ── LIVE WAREHOUSE overlay ──────────────────────────────────
            # The player's WHOLE warehouse (resources + active market lots) is
            # the rule: when it is full, every business is idle; as soon as space
            # frees up, a business with a running shift and inputs works again.
            # The tick applies this to production every minute; here we apply it
            # to the badge immediately, so it never shows "working" over a full
            # warehouse or keeps "idle" after the player made room.
            if durability > 0:
                if is_global_full:
                    work_status = "idle"
                    work_status_reason = "storage_full"
                elif (stored_active is False and biz.get("work_status_reason") == "storage_full"
                      and has_resources):
                    work_status = "working"
                    work_status_reason = None

            # ── WORK SHIFT (8h) overlay ─────────────────────────────────
            # A business only "works" while its 8h shift is running. When the
            # shift is over it is idle (простаивает) regardless of resources,
            # and it stops wearing until the owner starts a new shift.
            _shift_active = _shift_is_active(biz)
            _shift_ends_at = biz.get("shift_ends_at")
            _shift_remaining = 0
            if _shift_active and _shift_ends_at:
                try:
                    _end_dt = datetime.fromisoformat(str(_shift_ends_at).replace("Z", "+00:00"))
                    if _end_dt.tzinfo is None:
                        _end_dt = _end_dt.replace(tzinfo=timezone.utc)
                    _shift_remaining = max(0, int((_end_dt - datetime.now(timezone.utc)).total_seconds()))
                except (ValueError, TypeError):
                    _shift_remaining = 0
            if not _shift_active and durability > 0:
                work_status = "idle"
                # auto-shift on: the business waits for inputs / free space and
                # restarts by itself — show that reason instead of «shift ended»
                if _auto_shift_on and biz.get("auto_wait_reason") in ("no_resources", "storage_full"):
                    work_status_reason = biz.get("auto_wait_reason")
                else:
                    work_status_reason = "shift_ended"

            result.append({
                **biz,
                "config": {
                    "name": config.get("name"),
                    "tier": config.get("tier"),
                    "icon": config.get("icon"),
                    "produces": config.get("produces"),
                    "base_cost_ton": config.get("base_cost_ton"),
                },
                "production": production,
                "production_effects": (_production.preview(ui["user"], biz, biz_buff, cfg=_fx_cfg)
                                       if _fx_cfg and biz.get("level") != 0 and not biz.get("is_zero_business")
                                       else biz.get("production_effects")),
                "pending_income": 0,
                "patron": patron_info,
                "patron_buff": biz.get("patron_buff"),
                "patron_buff_data": TIER3_BUFFS.get(biz.get("patron_buff"), {}) if biz.get("patron_buff") else None,
                "contract_buff": biz.get("contract_buff"),
                "contract_id": biz.get("contract_id"),
                "contract_buff_data": TIER3_BUFFS.get(biz.get("contract_buff"), {}) if biz.get("contract_buff") else None,
                "active_buff": biz_buff or None,
                # everything that acts on this business now, with the end time (shown in the business info)
                "active_buffs": _acct_buffs + ([{
                    "kind": "business", "icon": "🤝", "name": (biz_buff or {}).get("name"),
                    "effect_type": ((biz_buff or {}).get("effect") or {}).get("type"),
                    "effect_value": ((biz_buff or {}).get("effect") or {}).get("value"),
                    "until": (active_contracts_by_biz.get(biz.get("id")) or {}).get("expires_at"),
                }] if biz_buff else []),
                "shift_active": _shift_active,
                "shift_ends_at": _shift_ends_at,
                # the frontend uses this instead of re-implementing the shift rule
                "auto_operates": _auto_operates(biz),
                "shift_started_at": biz.get("shift_started_at"),
                "shift_remaining_seconds": _shift_remaining,
                "shift_duration_hours": SHIFT_DURATION_HOURS,
                "storage_info": {
                    "capacity": int(capacity),
                    # Proportional share of global weighted usage — floor integer, capped at capacity
                    "used": min(
                        int(total_warehouse_used * capacity / total_warehouse_capacity) if total_warehouse_capacity > 0 and capacity > 0 else int(biz_items_used),
                        int(capacity)
                    ),
                    "items": {k: int(v) for k, v in items.items() if int(v) > 0},
                    "items_used_weighted": int(biz_items_used),
                    "is_full": is_global_full,
                },
                "work_status": work_status,
                "work_status_reason": work_status_reason,
                # Also filled when the shift ended: a player can't START a shift
                # without inputs, so the hint must explain that too.
                "missing_resources": missing_resources if not has_resources else [],
                "active_alliances_count": active_alliances_per_biz.get(biz.get("id"), 0) if biz.get("id") in t3_biz_ids else None,
                "max_alliances": 25 if biz.get("id") in t3_biz_ids else None,
            })
    
        except Exception as _be:
            # One malformed business must NOT blow up the whole page with a
            # 500 (the 'My Businesses shows nothing' bug). Log the concrete
            # cause (tag [MYBIZ]) and render this business in a minimal safe
            # form so every OTHER business still loads.
            logger.exception("[MYBIZ] per-business render FAILED id=%s type=%s",
                             biz.get("id"), biz.get("business_type"))
            _cfg_fb = resolve_business_config(biz.get("business_type")) or {}
            result.append({
                **biz,
                "config": {
                    "name": _cfg_fb.get("name"),
                    "tier": _cfg_fb.get("tier"),
                    "icon": _cfg_fb.get("icon"),
                    "produces": _cfg_fb.get("produces"),
                    "base_cost_ton": _cfg_fb.get("base_cost_ton"),
                },
                "production": {},
                "pending_income": 0,
                "patron": None,
                "active_buff": None,
                "storage_info": {"capacity": 0, "used": 0, "items": {}, "items_used_weighted": 0, "is_full": False},
                "work_status": "idle",
                "work_status_reason": "render_error",
                "render_error": f"{type(_be).__name__}: {_be}",
            })
            continue
    return {
        "businesses": result,
        "summary": {
            "total_businesses": len(result),
            "total_pending_income": 0,
            "total_hourly_income": round(total_hourly, 6),
            "total_daily_income": round(total_hourly * 24, 4),
            "total_warehouse_capacity": int(total_warehouse_capacity),
            "total_warehouse_used": int(total_warehouse_used),
            "leave_penalty": _leave_penalty(ui["user"]),  # {pct, until, blocked}: left an alliance, every business makes less
        },
        # Surface user-activated T3 resource buffs so the per-business UI can show every
        # buff source (alliance, patron, user-resource buff) in one place.
        "active_resource_buffs": [
            {
                "id": rb.get("id") or rb.get("resource_id"),
                "resource_id": rb.get("resource_id"),
                "name": rb.get("name"),
                "icon": rb.get("icon"),
                "description": rb.get("description"),
                "effect_type": rb.get("effect_type"),
                "effect_value": rb.get("effect_value"),
                "expires_at": rb.get("expires_at"),
            }
            for rb in (ui["user"].get("active_resource_buffs") or [])
            if isinstance(rb, dict)
        ],
    }

@api_router.post("/my/collect-all", include_in_schema=False)
async def collect_all_income(current_user: User = Depends(get_current_user)):
    raise HTTPException(status_code=410, detail="LEGACY_INCOME_DISABLED")
