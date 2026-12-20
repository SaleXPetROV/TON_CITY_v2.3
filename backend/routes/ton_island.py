"""GRAM Island routes — map, plots, buildings.

Split from server.py (was `# ==================== GRAM ISLAND ROUTES ====================`
section at lines 1041-1581, ~540 lines).
"""
from datetime import datetime, timezone
from core.dtutils import to_aware
from core.referral_qualification import purchase as referral_purchase
import logging
import os
import uuid

from fastapi import APIRouter, HTTPException, Depends

from core.dependencies import get_current_user
from core.models import User
from core.helpers import (
    get_user_identifiers as _helper_gui,
    is_owner,
    get_user_filter,
    resolve_business_config,
)
from business_config import BUSINESSES, PATRON_BONUSES, TIER_TAXES, RESOURCE_WEIGHTS, RESOURCE_TYPES
from ton_island import generate_ton_island_map, ZONES
from game_systems import get_production, get_consumption_breakdown, get_storage_capacity

LIMIT_TEXT = {   # the per-player business limit (owned + rented + rented out + empty lots)
    "ru": "У вас уже {n} из {m} бизнесов (считаются свои, арендованные, сданные в аренду и пустые участки). Продайте один, чтобы купить новый.",
    "en": "You already have {n} of {m} businesses (your own, rented, rented out and empty lots count). Sell one to buy a new one.",
    "es": "Ya tienes {n} de {m} negocios (cuentan los propios, alquilados, cedidos en alquiler y los terrenos vacíos). Vende uno para comprar otro.",
    "zh": "您已拥有 {n}/{m} 个企业（自有、租入、租出的企业及空地都计入）。出售一个才能购买新的。",
    "fr": "Vous avez déjà {n} entreprises sur {m} (les vôtres, louées, mises en location et les terrains vides comptent). Vendez-en une pour en acheter une nouvelle.",
    "de": "Sie haben bereits {n} von {m} Unternehmen (eigene, gemietete, vermietete und leere Grundstücke zählen). Verkaufen Sie eines, um ein neues zu kaufen.",
    "ja": "すでにビジネスが {n}/{m} 件あります（所有・賃借・賃貸中のビジネスと空き区画を数えます）。新しく買うには1つ売却してください。",
    "ko": "이미 사업체 {n}/{m}개를 보유 중입니다(소유·임차·임대 중인 사업체와 빈 부지 포함). 새로 사려면 하나를 판매하세요.",
    "id": "Anda sudah punya {n} dari {m} bisnis (milik sendiri, disewa, disewakan, dan lahan kosong dihitung). Jual satu untuk membeli yang baru.",
}

logger = logging.getLogger(__name__)



from core.zero_trial import trial_requested, claim as claim_trial


def create_ton_island_router(db):
    async def register_trial(business, user, session):
        from zero_business import create_zero_listing
        lid, _ = await create_zero_listing(db, business, user["id"], user.get("username"), uuid,
                                           datetime, timezone, session=session)
        await db.businesses.update_one({"id": business["id"]}, {"$set": {"zero_listing_id": lid}}, session=session)
        await db.plots.update_one({"id": business["plot_id"]}, {"$set": {
            "listing_id": lid, "business.zero_listing_id": lid}}, session=session)
        return lid

    router = APIRouter(prefix="/api", tags=["ton-island"])

    async def get_user_identifiers(current_user):
        return await _helper_gui(db, current_user)

    # (REMOVED) the tutorial tier-3 reward used to switch its bonus on by itself on the first business purchase.
    # The player activates it himself (Resources → «Усилители»).


    @router.get("/config")
    async def get_app_config():
        """Get application configuration"""
        deposit_address = ""

        # PRIORITY 1: Check distribution smart contract address first
        contract_settings = await db.admin_settings.find_one({"type": "distribution_contract"}, {"_id": 0})
        if contract_settings and contract_settings.get("contract_address"):
            deposit_address = contract_settings.get("contract_address", "")

        # PRIORITY 2: Fallback to admin_wallets (direct wallet addresses)
        if not deposit_address:
            admin_wallet = await db.admin_wallets.find_one({}, {"_id": 0, "address": 1})
            deposit_address = admin_wallet.get("address", "") if admin_wallet else ""

        # PRIORITY 3: Fallback to game_settings
        if not deposit_address:
            game_settings = await db.game_settings.find_one({"type": "ton_wallet"}, {"_id": 0})
            if game_settings:
                deposit_address = game_settings.get("receiver_address", "") or game_settings.get("receiver_address_display", "")

        return {
            "support_telegram": os.environ.get("SUPPORT_TELEGRAM", "https://telegram.me/support"),
            "deposit_address": deposit_address,
            "businesses": {k: {
                "name": v["name"],
                "tier": v["tier"],
                "icon": v["icon"],
                "produces": v["produces"],
                "consumes": get_consumption_breakdown(k, 1),
                "is_patron": v.get("is_patron", False),
                "patron_type": v.get("patron_type"),
                "description": v["description"],
                "base_production": get_production(k, 1),
            } for k, v in BUSINESSES.items()},
            "tier_taxes": TIER_TAXES,
            "resource_weights": RESOURCE_WEIGHTS,
            "zones": ZONES,
            "patron_bonuses": PATRON_BONUSES,
        }

    @router.get("/island")
    async def get_ton_island():
        """Get GRAM Island map data"""
        # The game runs on the NEW city map: if the database still has the old island,
        # switch right now (once, locked across processes) before answering.
        try:
            from city_switch import ensure_new_city_map
            await ensure_new_city_map(db)
        except Exception as _se:
            logger.error(f"city map switch: {_se}")
        # Check if island exists in DB
        island = await db.islands.find_one({"id": "ton_island"}, {"_id": 0})

        if not island:
            # Generate and store — a fresh database starts with the NEW city map
            from city_island import build_city_island
            island = build_city_island()
            await db.islands.insert_one(island.copy())

        # Merge ownership data from plots collection
        plots = await db.plots.find({"island_id": "ton_island", "archived": {"$ne": True}}, {"_id": 0}).to_list(None)
        from core.plots import prefer_owned
        plots_map = prefer_owned(plots)                     # a cell with 2 records: the owned one wins

        # Merge businesses data
        businesses = await db.businesses.find({"island_id": "ton_island"}, {"_id": 0, "storage": 0, "produced_total": 0}).to_list(None)
        businesses_map = {(b["x"], b["y"]): b for b in businesses}

        cells = island.get("cells", [])

        # Collect unique owner IDs to batch load avatars
        owner_ids = set()
        for cell in cells:
            x, y = cell["x"], cell["y"]
            plot = plots_map.get((x, y))
            if plot and plot.get("owner"):
                owner_ids.add(plot.get("owner"))

        # Load user avatars
        users_with_avatars = {}
        if owner_ids:
            users = await db.users.find(
                {"$or": [{"id": {"$in": list(owner_ids)}}, {"wallet_address": {"$in": list(owner_ids)}}]},
                {"_id": 0, "id": 1, "wallet_address": 1, "avatar": 1, "username": 1, "alliance_tag": 1}
            ).to_list(None)                       # every owner (was capped at 100 -> missing names)
            for u in users:
                users_with_avatars[u.get("id")] = u
                if u.get("wallet_address"):
                    users_with_avatars[u.get("wallet_address")] = u

        for cell in cells:
            x, y = cell["x"], cell["y"]
            plot = plots_map.get((x, y))
            if plot:
                cell["owner"] = plot.get("owner")
                # ALWAYS resolve the CURRENT username/avatar from user data so a
                # player who renames themselves in Settings shows their latest
                # name on the map (falls back to the denormalized value).
                owner_user = users_with_avatars.get(plot.get("owner"))
                cell["owner_username"] = (owner_user.get("username") if owner_user else None) or plot.get("owner_username")
                cell["owner_avatar"] = owner_user.get("avatar") if owner_user else plot.get("owner_avatar")
                cell["owner_alliance_tag"] = (owner_user or {}).get("alliance_tag")

            business = businesses_map.get((x, y))
            if business:
                biz_type = business.get("business_type", "")
                biz_level = business.get("level", 1)
                biz_config = resolve_business_config(biz_type)
                cell["business"] = {
                    "id": business.get("id"),
                    "type": biz_type,
                    "level": biz_level,
                    "tier": biz_config.get("tier", 1),
                    "icon": biz_config.get("icon", "🏢"),
                    "produces": biz_config.get("produces"),
                    "base_production": get_production(biz_type, biz_level),
                    "skin_group": business.get("skin_group") or "standard",
                    # state for the owner's status icons on the map
                    "durability": business.get("durability", 100),
                    "shift_ends_at": business.get("shift_ends_at"),
                    "work_status_reason": business.get("work_status_reason"),
                    "is_zero_business": bool(business.get("is_zero_business")),
                }

        # Count statistics
        owned = sum(1 for c in cells if c.get("owner"))
        with_business = sum(1 for c in cells if c.get("business"))

        island["stats"] = {
            "total_cells": len(cells),
            "owned_cells": owned,
            "available_cells": len(cells) - owned,
            "businesses": with_business,
        }

        return island

    @router.get("/island/expansion")
    async def get_island_expansion():
        """H14: blocks opened so far, occupancy and how many lots remain until the next block opens."""
        from city_expansion import status
        return await status(db)

    @router.get("/island/cell/{x}/{y}")
    async def get_island_cell(x: int, y: int):
        """Get fresh data for a specific cell on GRAM Island"""
        # Get island
        island = await db.islands.find_one({"id": "ton_island"}, {"_id": 0})
        if not island:
            island = generate_ton_island_map()
            await db.islands.insert_one(island.copy())

        # Find cell
        cell = None
        for c in island["cells"]:
            if c["x"] == x and c["y"] == y:
                cell = c.copy()
                break

        if not cell:
            raise HTTPException(status_code=404, detail="Cell not found")

        # Get ownership data
        from core.plots import cell_plot
        plot = await cell_plot(db, "ton_island", x, y)        # the owned record first (never a stale free one)
        if plot and plot.get("owner"):
            cell["owner"] = plot.get("owner")
            cell["is_available"] = False  # Cell is owned, not available for purchase
            # Get fresh username + avatar from the user (settings name wins)
            owner_user = await db.users.find_one(
                {"$or": [{"id": plot.get("owner")}, {"wallet_address": plot.get("owner")}]},
                {"_id": 0, "avatar": 1, "username": 1, "alliance_tag": 1}
            )
            cell["owner_username"] = (owner_user.get("username") if owner_user else None) or plot.get("owner_username")
            cell["owner_avatar"] = owner_user.get("avatar") if owner_user else plot.get("owner_avatar")
            cell["owner_alliance_tag"] = (owner_user or {}).get("alliance_tag")

        # Get business data
        business = await db.businesses.find_one({"island_id": "ton_island", "x": x, "y": y}, {"_id": 0})
        if business:
            biz_type = business.get("business_type", "")
            biz_level = business.get("level", 1)
            biz_config = resolve_business_config(biz_type)
            cell["business"] = {
                "id": business.get("id"),
                "type": biz_type,
                "level": biz_level,
                "tier": biz_config.get("tier", 1),
                "icon": biz_config.get("icon", "🏢"),
                "produces": biz_config.get("produces"),
                "consumes": get_consumption_breakdown(biz_type, biz_level),
                "base_production": get_production(biz_type, biz_level),
            }
            # Level-0 (застолблённый) business: expose owner + marketplace lot so
            # other players can buy it directly from the map cell.
            if biz_level == 0 or business.get("is_zero_business"):
                cell["business"]["is_zero_business"] = True
                cell["business"]["owner_id"] = business.get("owner")
                _biz_owner_fresh = cell.get("owner_username") if (plot and business.get("owner") == plot.get("owner")) else None
                cell["business"]["owner_username"] = _biz_owner_fresh or business.get("owner_username") or cell.get("owner_username")
                _zlot = await db.land_listings.find_one(
                    {"business_id": business.get("id"), "is_zero_business": True, "status": "active"},
                    {"_id": 0, "id": 1, "price": 1},
                )
                if _zlot:
                    cell["business"]["zero_listing_id"] = _zlot.get("id")
                    cell["business"]["zero_price_ton"] = _zlot.get("price")
                    cell["business"]["zero_price_city"] = round(float(_zlot.get("price", 0) or 0) * 1000, 2)
        elif cell.get("pre_business"):
            # For pre-assigned businesses that haven't been purchased yet
            biz_type = cell["pre_business"]
            biz_config = resolve_business_config(biz_type)
            cell["business"] = {
                "type": biz_type,
                "level": 1,
                "tier": biz_config.get("tier", 1),
                "icon": biz_config.get("icon", "🏢"),
                "produces": biz_config.get("produces"),
                "consumes": get_consumption_breakdown(biz_type, 1),
                "base_production": get_production(biz_type, 1),
                "name": biz_config.get("name"),
            }

        return cell

    @router.post("/island/buy/{x}/{y}")
    async def buy_island_plot(x: int, y: int, current_user: User = Depends(get_current_user), purchase_mode: str | None = None):
        """
        Buy a plot on GRAM Island.
        Most plots come with pre-assigned businesses.
        Only empty plots (50 total) allow building later.

        Race-condition guard:
          • Cheap pre-checks (balance, limits) first to give clean error UX.
          • Plot insert is the ATOMIC CLAIM step — uses a unique partial index on
            (island_id, x, y) where owner is set. Two simultaneous buyers cannot
            both insert; the loser gets a DuplicateKeyError and a 409.
          • Funds are deducted ONLY after the claim succeeds. If any post-claim
            step fails we roll back the plot (and any inserted business).
        """
        # Get island
        island = await db.islands.find_one({"id": "ton_island"}, {"_id": 0})
        if not island:
            island = generate_ton_island_map()
            await db.islands.insert_one(island.copy())

        # Find cell
        cell = None
        for c in island["cells"]:
            if c["x"] == x and c["y"] == y:
                cell = c
                break

        if not cell:
            raise HTTPException(status_code=404, detail="Участок не найден")

        # Cheap pre-check (UX): if a doc already exists with an owner, bail early.
        # This is NOT the race guard — the unique index is. It just shortcuts the
        # common case so we don't even try to claim a sold plot.
        existing = await db.plots.find_one({"island_id": "ton_island", "x": x, "y": y, "owner": {"$type": "string"}})
        if existing:
            raise HTTPException(status_code=400, detail="Участок уже куплен")

        # Get user - primary lookup by id (Telegram Mini App users have neither
        # wallet_address nor email), with wallet/email as fallbacks.
        user = await db.users.find_one({"id": current_user.id}, {"_id": 0})
        if not user and current_user.wallet_address:
            user = await db.users.find_one({"id": current_user.id}, {"_id": 0})
        if not user and current_user.email:
            user = await db.users.find_one({"id": current_user.id}, {"_id": 0})

        if not user:
            raise HTTPException(status_code=404, detail="Пользователь не найден")

        # Tutorial gate: while the tutorial is active, ONLY the reserved tutorial
        # plot may be purchased. Any other plot is rejected. The fake_buy_plot
        # step uses a separate /tutorial/fake-buy-plot endpoint, so this check
        # blocks the real /island/buy path entirely during tutorial.
        if user.get("tutorial_active"):
            raise HTTPException(
                status_code=403,
                detail="Во время обучения покупка обычных участков недоступна. Завершите обучение и попробуйте снова.",
            )

        # ── Presale gate (source of truth) — applied BEFORE the Level-0 flow ──
        # A plot may be bought/staked ONLY if it belongs to the active presale
        # allowlist. Empty/absent presale => nothing buyable. Admins bypass.
        import presale_gate as _pg
        _is_admin_pg = bool(user.get("is_admin") or user.get("role") == "ADMIN")
        _allowed_pg, _btn_pg = await _pg.presale_allows(db, "ton_island", x, y, _is_admin_pg)
        if not _allowed_pg:
            raise HTTPException(status_code=423, detail={
                "code": "presale_locked",
                "message": _btn_pg or "Покупка недоступна",
                "button_text": _btn_pg,
            })

        # ── Level-0 onboarding gate (buy path) ──
        import zero_business as _zb
        _uids_buy = {user.get("id"), current_user.wallet_address, user.get("email")}
        if await _zb.has_zero_business(db, _uids_buy):
            raise HTTPException(status_code=423, detail={"code": "zero_locked", "message": "Для покупки новых бизнесов прокачайте свой бизнес до уровня 1"})
        trial_type = None if cell.get("is_empty") else cell.get("pre_business")
        trial = await trial_requested(db, user, _uids_buy, trial_type, purchase_mode)

        # Check plot limit - 3 plots max for regular users, unlimited for admins
        is_admin = user.get("is_admin", False) or user.get("role") == "ADMIN"

        # Per-zone trading schedule: block buying before the zone's open time.
        # Admins bypass so they can test/manage at any time.
        if not is_admin:
            sched_doc = await db.admin_settings.find_one({"type": "trading_schedule"}, {"_id": 0})
            zone_open = ((sched_doc or {}).get("zones") or {}).get(cell.get("zone"))
            if zone_open:
                try:
                    open_dt = datetime.fromisoformat(str(zone_open).replace("Z", "+00:00"))
                    if open_dt.tzinfo is None:
                        open_dt = open_dt.replace(tzinfo=timezone.utc)
                    if datetime.now(timezone.utc) < open_dt:
                        raise HTTPException(status_code=403, detail="trading_not_open")
                except HTTPException:
                    raise
                except Exception:
                    pass
            # New city map: the district must be open and the lot among those the admin put on sale
            # (the presale list above already decided WHICH lots are on sale; here only a closed district blocks)
            from city_districts import district_unlocked as _d_unlocked
            if not await _d_unlocked(db, cell):
                raise HTTPException(status_code=403, detail="district_closed")

        if not is_admin:
            # Count current plots owned by this user — skip None candidates so
            # legacy debris docs with owner:null don't inflate the count.
            user_id = user.get("id", str(user.get("_id")))
            owner_candidates = [v for v in (user_id, current_user.wallet_address, current_user.email) if v]
            # businesses per player: admin setting (owned + rented + rented out + empty lots), default 3
            import rental as _rental
            max_plots = await _rental.max_businesses(db)
            current_plots = await _rental.count_user_lots(db, owner_candidates)
            if current_plots >= max_plots:
                from core.notif_i18n import user_lang as _ul
                raise HTTPException(status_code=400, detail=LIMIT_TEXT.get(_ul(user), LIMIT_TEXT["en"]).format(n=current_plots, m=max_plots))

        # Business limits (max 3 total, max 1 Tier-3) for non-admin buyers when cell has pre-business
        pre_business_check = cell.get("pre_business")
        is_empty_cell_check = cell.get("is_empty", False)
        if pre_business_check and not is_empty_cell_check:
            from core.helpers import check_business_purchase_limits as _cbpl_island
            buyer_ids_island = {user.get("id"), current_user.wallet_address, current_user.email}
            ok_b, err_b = await _cbpl_island(db, user, buyer_ids_island, pre_business_check)
            if not ok_b:
                raise HTTPException(status_code=400, detail=err_b)

        # Get price from cell (includes business price if pre-assigned)
        price_ton = cell.get("price_ton", cell.get("price", 5.0))
        price_city = cell.get("price_city", price_ton * 1000)  # 1 TON = 1000 $CITY
        if trial:
            return await claim_trial(db, user["id"], dict(cell, x=x, y=y), trial_type, price_ton, register_trial)

        # Balance is stored as balance_ton, convert to $CITY for comparison.
        # Spend BONUS funds first, then real balance.
        bonus_ton = float(user.get("bonus_balance", 0) or 0)
        real_ton = float(user.get("balance_ton", 0) or 0)
        from core.balance import total_available_ton as _tat, insufficient_detail as _insuf, total_available_ton_live as _total_available_ton_live
        from core.notif_i18n import user_lang as _ul
        user_balance_city = (await _total_available_ton_live(db, user)) * 1000

        if user_balance_city + 1e-6 < price_city:
            raise HTTPException(status_code=400, detail=_insuf(_ul(user), price_ton, (await _total_available_ton_live(db, user))))

        user_id = user.get("id", str(user.get("_id")))

        # Get pre-assigned business (if any)
        pre_business = cell.get("pre_business")
        is_empty = cell.get("is_empty", False)

        # ─── ATOMIC CLAIM: insert plot first; the unique index makes this race-safe ───
        plot_id = str(uuid.uuid4())
        plot = {
            "id": plot_id,
            "island_id": "ton_island",
            "x": x,
            "y": y,
            "zone": cell["zone"],
            "price_ton": price_ton,
            "price_city": price_city,
            "owner": user_id,
            "owner_username": user.get("username"),
            "owner_avatar": user.get("avatar"),
            "business": None,  # filled in after we (optionally) create the business
            "business_id": None,
            "is_empty": is_empty,
            "warehouses": [],
            "purchased_at": datetime.now(timezone.utc).isoformat()
        }
        # The city map keeps a FREE record for every slot: claim THAT record (a second record for the same cell
        # made the cell window answer «free» to its own owner — see core/plots.py). The conditional update is
        # the race guard here; the unique index on owned records still stands behind it.
        _free = await db.plots.find_one({"island_id": "ton_island", "x": x, "y": y, "owner": None,
                                         "archived": {"$ne": True}}, {"_id": 0, "id": 1})
        claimed_free = False
        if _free:
            plot_id = _free["id"]
            plot["id"] = plot_id
            try:
                _r = await db.plots.update_one({"id": plot_id, "owner": None}, {"$set": {k: v for k, v in plot.items() if k != "id"}})
            except Exception as e:
                from pymongo.errors import DuplicateKeyError
                if isinstance(e, DuplicateKeyError):
                    raise HTTPException(status_code=409, detail="Участок уже куплен")
                raise
            if not _r.modified_count:
                raise HTTPException(status_code=409, detail="Участок уже куплен")
            claimed_free = True
        else:
            try:
                await db.plots.insert_one(plot.copy())
            except Exception as e:
                # PyMongo raises DuplicateKeyError → wins-the-race semantics.
                from pymongo.errors import DuplicateKeyError
                if isinstance(e, DuplicateKeyError):
                    raise HTTPException(status_code=409, detail="Участок уже куплен")
                logger.error("plot claim insert failed for (%s,%s): %s", x, y, e)
                raise HTTPException(status_code=500, detail="Не удалось зарезервировать участок")

        async def _release_plot():
            """Undo the claim: a claimed free record becomes free again, an inserted one is deleted."""
            if claimed_free:
                await db.plots.update_one({"id": plot_id}, {"$set": {"owner": None, "owner_username": None, "owner_avatar": None,
                                                                    "business": None, "business_id": None},
                                                           "$unset": {"purchased_at": ""}})
            else:
                await db.plots.delete_one({"id": plot_id})

        business_data = None
        business_id = None
        try:
            # Create business if pre-assigned
            if pre_business and not is_empty:
                from ton_island import CITY_BUSINESSES
                biz_config = CITY_BUSINESSES.get(pre_business)
                if biz_config:
                    business_id = str(uuid.uuid4())
                    business_data = {
                        "id": business_id,
                        "type": pre_business,
                        "name": biz_config["name"],
                        "icon": biz_config["icon"],
                        "tier": biz_config["tier"],
                        "level": 1,
                        "monthly_income_ton": biz_config["monthly_income_ton"],
                        "monthly_income_city": biz_config["monthly_income_ton"] * 1000,
                        "built_at": datetime.now(timezone.utc).isoformat(),
                        "last_collection": datetime.now(timezone.utc).isoformat(),
                    }
                    full_business = {
                        "id": business_id,
                        "business_type": pre_business,
                        "name": biz_config["name"],
                        "icon": biz_config["icon"],
                        "tier": biz_config["tier"],
                        "level": 1,
                        "owner": user_id,
                        "owner_username": user.get("username"),
                        "plot_id": plot_id,
                        "island_id": "ton_island",
                        "x": x,
                        "y": y,
                        "zone": cell["zone"],
                        # its lot on the new city map (without it the old switch check re-ran the whole migration)
                        **({"city_island_id": "city_v1", "city_slot_id": cell["slot_id"], "district_id": cell.get("district"),
                            "footprint": {"w": cell.get("w", 1), "h": cell.get("h", 1)}} if cell.get("slot_id") is not None else {}),
                        # Auto-apply the STANDARD skin group on purchase. If the
                        # project has a standard skin for this business type it
                        # renders automatically (no manual selection needed).
                        "skin_group": "standard",
                        "durability": 100,
                        "is_active": True,
                        "pending_income": 0,
                        "total_income": 0,
                        "monthly_income_ton": biz_config["monthly_income_ton"],
                        "monthly_income_city": biz_config["monthly_income_ton"] * 1000,
                        "base_cost_ton": price_ton,
                        "storage": {"capacity": get_storage_capacity(pre_business, 1) or biz_config.get("storage_capacity", 100), "items": {}},
                        "workers": [],
                        "on_sale": False,
                        "built_at": datetime.now(timezone.utc).isoformat(),
                        "last_collection": datetime.now(timezone.utc).isoformat(),
                    }
                    await db.businesses.insert_one(full_business.copy())
                    # Embed business into plot doc and update its business_id
                    await db.plots.update_one(
                        {"id": plot_id},
                        {"$set": {"business": business_data, "business_id": business_id}},
                    )
                    # Keep user.businesses_owned consistent with db.businesses
                    await db.users.update_one({"id": user_id}, {"$addToSet": {"businesses_owned": business_id}, "$set": {"is_active_investor": True}})
        except Exception as e:
            # Rollback the plot claim on any business-creation failure so the
            # cell can be re-bought by someone else.
            logger.error("buy_island_plot post-claim failure (%s,%s): %s", x, y, e)
            try:
                if business_id:
                    await db.businesses.delete_one({"id": business_id})
                await _release_plot()
            except Exception:
                pass
            raise HTTPException(status_code=500, detail="Не удалось завершить покупку")

        # Deduct balance — bonus funds are spent FIRST, then real balance_ton.
        # ($CITY is derived from TON; 1 TON = 1000 $CITY.)
        user_filter = {"id": user.get("id") or current_user.id}
        from core.balance import debit_user_split as _split
        _deb = await _split(db, user_filter, price_ton, extra_update={"$push": {"plots_owned": plot_id}})
        if not _deb.get("ok"):
            # not enough money after all (spent in parallel): give the cell back, never keep it for free
            try:
                if business_id:
                    await db.businesses.delete_one({"id": business_id})
                    await db.users.update_one({"id": user_id}, {"$pull": {"businesses_owned": business_id}})
                await db.land_listings.delete_many({"business_id": business_id, "is_zero_business": True}) if business_id else None
                await _release_plot()
            except Exception:
                pass
            raise HTTPException(status_code=400, detail=_insuf(_ul(user), price_ton, (await _total_available_ton_live(db, user))))
        from_bonus, from_real = _deb["from_bonus"], _deb["from_real"]

        # Platform ledger («Доходы»): the whole price of a city lot goes to the platform
        try:
            import ledger as _ledger
            await _ledger.record(db, "land_sale", price_ton, real_ton=from_real, user_id=user_id, ref=plot.get("id"),
                                 note=f"Участок [{x}, {y}]")
        except Exception:
            pass
        # Tax to treasury (5%)
        tax_ton = price_ton * 0.05
        tax_city = price_city * 0.05
        await db.admin_stats.update_one(
            {"type": "treasury"},
            {"$inc": {
                "land_tax": tax_ton, 
                "total_tax": tax_ton,
                "first_sale_revenue": price_ton,
                "total_plot_sales": 1,
                "plot_sales_income": price_ton
            }},
            upsert=True
        )

        # Record transaction for history
        business_name = ""
        if business_data:
            business_name = f" с бизнесом {business_data.get('icon', '')} {business_data.get('name', {}).get('ru', '')}"

        tx = {
            "id": str(uuid.uuid4()),
            "type": "land_purchase",
            **referral_purchase(_deb, "island"),
            "business_id": business_id,
            "is_zero_business": False,
            "user_id": user_id,
            "amount_ton": -price_ton,
            "amount_city": -price_city,
            "tax_ton": tax_ton,
            "tax_city": tax_city,
            "plot_id": plot["id"],
            "plot_coords": f"[{x}, {y}]",
            "island_id": "ton_island",
            "description": f"Покупка участка [{x}, {y}]{business_name}",
            "status": "completed",
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        await db.transactions.insert_one(tx)
        logger.info(f"Plot purchased: ({x},{y}) by {user.get('username')} for {price_ton} GRAM ({price_city} $CITY)")

        # Partner task tracking: a land/business purchase may complete conditions.
        try:
            from routes.partner_programs import check_partner_conditions
            await check_partner_conditions(db, user_id)
        except Exception as _e:
            logger.debug(f"check_partner_conditions (island buy) failed: {_e}")

        # H14: the city opens a new block of districts when the owned share reaches the threshold
        try:
            from city_expansion import ensure_capacity
            await ensure_capacity(db)
        except Exception as _e:
            logger.error(f"city expansion check failed: {_e}")

        new_balance_city = user_balance_city - price_city
        new_balance_ton = new_balance_city / 1000

        # v2.1.5: post-purchase hook — auto-activate the tutorial-graduation
        # T3 buff (one-shot). Triggers only when:
        #   (a) the user has a pending T3 flagged by /tutorial/finish,
        #   (b) this purchase is their first REAL (non-tutorial) business,
        #   (c) they actually hold ≥1 of that T3 in inventory.
        # The flag is then unset so subsequent T3 purchases do NOT auto-activate.

        return {
            "status": "purchased",
            "plot": plot,
            "business": business_data,
            "is_empty": is_empty,
            "is_zero_business": False,
            "new_balance_ton": new_balance_ton,
            "new_balance_city": new_balance_city
        }

    @router.post("/island/build/{x}/{y}")
    async def build_on_island(x: int, y: int, request: dict, current_user: User = Depends(get_current_user)):
        """
        Build a business on owned EMPTY plot only.
        Only Tier 1 and Tier 2 businesses can be built (Tier 3 zone is pre-filled).
        """
        business_type = request.get("business_type")
        if not business_type:
            raise HTTPException(status_code=400, detail="business_type is required")

        # Get plot
        from core.plots import cell_plot
        plot = await cell_plot(db, "ton_island", x, y)
        if not plot:
            raise HTTPException(status_code=404, detail="Участок не найден")

        # Check if plot is empty (only empty plots allow building)
        if not plot.get("is_empty", False):
            raise HTTPException(status_code=400, detail="На этом участке уже есть бизнес. Строительство разрешено только на пустых участках.")

        # Verify ownership — primary lookup by id (Telegram Mini App users have
        # neither wallet_address nor email), with wallet/email as fallbacks.
        user = await db.users.find_one({"id": current_user.id}, {"_id": 0})
        if not user and current_user.wallet_address:
            user = await db.users.find_one({"id": current_user.id}, {"_id": 0})
        if not user and current_user.email:
            user = await db.users.find_one({"id": current_user.id}, {"_id": 0})

        if not user:
            raise HTTPException(status_code=404, detail="Пользователь не найден")

        user_id = user.get("id", str(user.get("_id")))

        if plot.get("owner") not in {v for v in (user_id, user.get("wallet_address")) if v}:
            raise HTTPException(status_code=403, detail="Это не ваш участок")

        if plot.get("business"):
            raise HTTPException(status_code=400, detail="На участке уже есть бизнес")

        # Get business config from new CITY_BUSINESSES
        from ton_island import CITY_BUSINESSES
        biz_config = CITY_BUSINESSES.get(business_type)
        if not biz_config:
            # Fallback to old BUSINESSES config
            biz_config = BUSINESSES.get(business_type)
            if not biz_config:
                raise HTTPException(status_code=400, detail="Неизвестный тип бизнеса")

        # Check tier - only Tier 1 and 2 allowed for building
        tier = biz_config.get("tier", 1)
        if tier == 3:
            raise HTTPException(
                status_code=400, 
                detail="Бизнесы Tier 3 нельзя строить. Все они уже размещены в зоне Ядро."
            )

        # Get build cost (same as purchase price for these businesses)
        build_cost_ton = biz_config.get("price_ton", biz_config.get("base_cost_ton", 10.0))
        build_cost_city = build_cost_ton * 1000

        # ── Presale gate (source of truth) — applied BEFORE the Level-0 flow ──
        import presale_gate as _pg
        _is_admin_pg = bool(user.get("is_admin") or user.get("role") == "ADMIN")
        _allowed_pg, _btn_pg = await _pg.presale_allows(db, "ton_island", x, y, _is_admin_pg)
        if not _allowed_pg:
            raise HTTPException(status_code=423, detail={
                "code": "presale_locked",
                "message": _btn_pg or "Покупка недоступна",
                "button_text": _btn_pg,
            })

        # ── Level-0 onboarding gate ──
        import zero_business as _zb
        _uids = {user_id, current_user.wallet_address, user.get("email")}
        if await _zb.has_zero_business(db, _uids):
            raise HTTPException(status_code=423, detail={"code": "zero_locked", "message": "Для покупки новых бизнесов прокачайте свой бизнес до уровня 1"})
        if await trial_requested(db, user, _uids, business_type, request.get("purchase_mode")):
            return await claim_trial(db, user_id, plot, business_type, build_cost_ton, register_trial, owned=True)

        bonus_ton = float(user.get("bonus_balance", 0) or 0)
        real_ton = float(user.get("balance_ton", 0) or 0)

        build_level = 1
        paid_ton = build_cost_ton
        from core.balance import total_available_ton as _tat, insufficient_detail as _insuf, total_available_ton_live as _total_available_ton_live
        from core.notif_i18n import user_lang as _ul
        if (await _total_available_ton_live(db, user)) * 1000 + 1e-6 < build_cost_city:
            raise HTTPException(status_code=400, detail=_insuf(_ul(user), build_cost_ton, (await _total_available_ton_live(db, user))))
        business_id = str(uuid.uuid4())
        _biz_name = biz_config.get("name", {"en": business_type, "ru": business_type})
        _biz_icon = biz_config.get("icon", "🏢")
        _monthly_ton = biz_config.get("monthly_income_ton", 5.0)
        _now_iso = datetime.now(timezone.utc).isoformat()
        # Embedded plot summary
        business = {
            "id": business_id,
            "type": business_type,
            "name": _biz_name,
            "icon": _biz_icon,
            "tier": tier,
            "level": build_level,
            "monthly_income_ton": _monthly_ton,
            "monthly_income_city": _monthly_ton * 1000,
            "built_at": _now_iso,
            "last_collection": _now_iso,
        }
        # Authoritative business doc (db.businesses) — used by upgrade/market/income.
        full_business = {
            "id": business_id,
            "business_type": business_type,
            "name": _biz_name,
            "icon": _biz_icon,
            "tier": tier,
            "level": build_level,
            "owner": user_id,
            "owner_username": user.get("username"),
            "plot_id": plot["id"],
            "island_id": "ton_island",
            "x": x,
            "y": y,
            "zone": plot.get("zone", "residential"),
            "skin_group": "standard",
            "durability": 100,
            "is_active": True,
            "pending_income": 0,
            "total_income": 0,
            "monthly_income_ton": _monthly_ton,
            "monthly_income_city": _monthly_ton * 1000,
            "base_cost_ton": build_cost_ton,
            "storage": {"capacity": get_storage_capacity(business_type, max(1, build_level)) or biz_config.get("storage_capacity", 100), "items": {}},
            "workers": [],
            "on_sale": False,
            "built_at": _now_iso,
            "last_collection": _now_iso,
        }
        # its lot on the new city map (a record of the new map carries city_slot_id)
        if plot.get("city_slot_id") is not None:
            full_business.update({"city_island_id": "city_v1", "city_slot_id": plot["city_slot_id"],
                                  "district_id": plot.get("district"), "footprint": {"w": plot.get("w", 1), "h": plot.get("h", 1)}})
        await db.businesses.insert_one(full_business.copy())

        # Update plot with business
        await db.plots.update_one(
            {"id": plot["id"]},
            {"$set": {"business": business, "business_id": business_id, "is_empty": False}}
        )

        user_filter = {"id": user.get("id") or current_user.id}
        if paid_ton > 0:
            from core.balance import debit_user_split as _split
            _deb = await _split(db, user_filter, paid_ton)
            if not _deb.get("ok"):
                await db.businesses.delete_one({"id": business_id})
                raise HTTPException(status_code=400, detail=_insuf(_ul(user), paid_ton, (await _total_available_ton_live(db, user))))
            try:
                import ledger as _ledger
                await _ledger.record(db, "business_build", paid_ton, real_ton=_deb.get("from_real"), user_id=user_id,
                                     ref=business_id, note=f"Постройка {business_type} [{x}, {y}]")
            except Exception:
                pass
        await db.users.update_one(user_filter, {"$addToSet": {"businesses_owned": business_id}, "$set": {"is_active_investor": True}})

        # Record transaction
        tx = {
            "id": str(uuid.uuid4()),
            "type": "business_build",
            "user_id": user_id,
            "amount_ton": -paid_ton,
            "amount_city": -paid_ton * 1000,
            "business_type": business_type,
            "plot_id": plot["id"],
            "plot_coords": f"[{x}, {y}]",
            "description": f"Строительство {_biz_icon} {_biz_name.get('ru', business_type)}",
            "status": "completed",
            "created_at": _now_iso
        }
        await db.transactions.insert_one(tx)

        new_balance_city = (bonus_ton + real_ton) * 1000 - paid_ton * 1000

        # Auto-activate the tutorial-graduation T3 buff (one-shot).

        return {
            "status": "built",
            "business": business,
            "level": build_level,
            "is_zero_business": False,
            "new_balance_ton": new_balance_city / 1000,
            "new_balance_city": new_balance_city
        }


    # Old build function removed, replaced with new one above
    @router.get("/island/buildable-businesses")
    async def get_buildable_businesses():
        """
        Get list of businesses that can be built on empty plots.
        Only Tier 1 and Tier 2 allowed (Tier 3 zone is fully occupied).
        """
        from ton_island import CITY_BUSINESSES, ton_to_city

        result = []
        for b_id, b in CITY_BUSINESSES.items():
            if b["tier"] in [1, 2]:  # Only Tier 1 and 2
                result.append({
                    "id": b_id,
                    "name": b["name"],
                    "icon": b["icon"],
                    "tier": b["tier"],
                    "price_ton": b["price_ton"],
                    "price_city": ton_to_city(b["price_ton"]),
                    "monthly_income_ton": b["monthly_income_ton"],
                    "monthly_income_city": ton_to_city(b["monthly_income_ton"]),
                })

        return {"businesses": result}



    return router
