"""Admin: the journal of operations, export, withdrawal requests."""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends

from business_config import BUSINESSES, BUSINESS_KEY_MAP
from api.access import get_admin_user, require_scope
from api.base import db, to_user_friendly
from api.models import User

admin_router = APIRouter(prefix="/api/admin")


@admin_router.get("/transactions")
async def admin_get_transactions(
    skip: int = 0, 
    limit: int = 100, 
    tx_type: str = None,
    status: str = None,
    search: str = None,
    lang: str = "ru",
    admin: User = Depends(get_admin_user)
):
    """Get all transactions for admin with filters.

    `lang` controls description / type_name language. Supported: ru (default), en.
    Other languages fall back to en.

    `search` scopes the result to a SINGLE user — matched by user id, username
    (case-insensitive, exact or substring), email or wallet address. Every
    operation the user took part in (as owner, payer, payee, buyer or seller)
    is returned.
    """
    import re as _re
    and_conditions = []
    if tx_type:
        # Match either legacy `tx_type` or new `type`
        and_conditions.append({"$or": [{"tx_type": tx_type}, {"type": tx_type}]})
    if status:
        and_conditions.append({"status": status})
    if search and str(search).strip():
        s = str(search).strip()
        # Resolve every user matching the search term, then collect ALL their
        # identifiers so we can find transactions keyed by any of them.
        user_or = [
            {"id": s}, {"email": s}, {"wallet_address": s}, {"raw_address": s},
            {"username": {"$regex": f"^{_re.escape(s)}$", "$options": "i"}},
            {"username": {"$regex": _re.escape(s), "$options": "i"}},
        ]
        ids = {s}
        async for u in db.users.find(
            {"$or": user_or},
            {"_id": 0, "id": 1, "wallet_address": 1, "raw_address": 1, "email": 1, "username": 1},
        ):
            for f in ("id", "wallet_address", "raw_address", "email", "username"):
                if u.get(f):
                    ids.add(u[f])
        ids = list(ids)
        # Every field a transaction may store a user reference under.
        TX_USER_FIELDS = [
            "user_id", "user_wallet", "user_username", "username",
            "from_address", "to_address",
            "buyer_id", "buyer_user_id", "buyer_wallet", "buyer_email", "buyer_username",
            "seller_id", "seller_user_id", "seller_wallet", "seller_email", "seller_username",
        ]
        and_conditions.append({"$or": [{f: {"$in": ids}} for f in TX_USER_FIELDS]})

    query = {"$and": and_conditions} if and_conditions else {}
    
    transactions = await db.transactions.find(query, {"_id": 0}).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)
    total = await (db.transactions.count_documents(query) if query else db.transactions.estimated_document_count())
    
    # Import transaction type metadata
    try:
        from transaction_history import TRANSACTION_TYPES
    except Exception:
        TRANSACTION_TYPES = {}

    # Normalize lang
    L = (lang or "ru").lower()
    if L not in ("ru", "en"):
        L = "en"

    # i18n labels for transaction types
    TYPE_NAME_I18N = {
        "deposit":            {"ru": "Пополнение",                "en": "Deposit"},
        "withdrawal":         {"ru": "Вывод",                     "en": "Withdrawal"},
        "instant_withdrawal": {"ru": "Мгновенный вывод",          "en": "Instant withdrawal"},
        "land_purchase":      {"ru": "Покупка земли",             "en": "Land purchase"},
        "land_sale":          {"ru": "Продажа земли",             "en": "Land sale"},
        "land_sale_listing":  {"ru": "Выставление земли на продажу", "en": "Land listing"},
        "plot_purchase":      {"ru": "Покупка участка",           "en": "Plot purchase"},
        "business_build":     {"ru": "Строительство бизнеса",     "en": "Business build"},
        "business_upgrade":   {"ru": "Улучшение бизнеса",         "en": "Business upgrade"},
        "business_purchase":  {"ru": "Покупка бизнеса",           "en": "Business purchase"},
        "business_sale":      {"ru": "Продажа бизнеса",           "en": "Business sale"},
        "resource_sale":      {"ru": "Продажа ресурсов",          "en": "Resource sale"},
        "resource_purchase":  {"ru": "Покупка ресурсов",          "en": "Resource purchase"},
        "patron_fee":         {"ru": "Плата покровителю",         "en": "Patron fee"},
        "warehouse_purchase": {"ru": "Покупка склада",            "en": "Warehouse purchase"},
        "warehouse_upgrade":  {"ru": "Улучшение склада",          "en": "Warehouse upgrade"},
        "tax":                {"ru": "Налог",                     "en": "Tax"},
        "reward":             {"ru": "Награда",                   "en": "Reward"},
        "trade":              {"ru": "Торговля",                  "en": "Trade"},
        "repair":             {"ru": "Ремонт",                    "en": "Repair"},
        "credit_taken":       {"ru": "Получение кредита",         "en": "Credit taken"},
        "credit_payment":     {"ru": "Погашение кредита",         "en": "Credit payment"},
        "referral_bonus":     {"ru": "Реферальный бонус",         "en": "Referral bonus"},
        "income_collection":  {"ru": "Сбор дохода",               "en": "Income collection"},
        "promo_activation":   {"ru": "Активация промокода",       "en": "Promo activation"},
        "market_purchase":    {"ru": "Покупка на рынке",          "en": "Market purchase"},
        "market_sale":        {"ru": "Продажа на рынке",          "en": "Market sale"},
        "resource_buy":       {"ru": "Покупка ресурсов",          "en": "Resource purchase"},
        "resource_sell":      {"ru": "Продажа ресурсов",          "en": "Resource sale"},
        "task_reward":        {"ru": "Награда за задание",         "en": "Task reward"},
        "daily_reward":       {"ru": "Ежедневная награда",         "en": "Daily reward"},
        "referral_income":    {"ru": "Реферальный доход",          "en": "Referral income"},
        "income":             {"ru": "Доход",                     "en": "Income"},
        "fee":                {"ru": "Комиссия",                   "en": "Fee"},
        "transfer":           {"ru": "Перевод",                    "en": "Transfer"},
        "admin_buyout":       {"ru": "Выкуп администрацией",       "en": "Admin buyout"},
        "contract_payment":   {"ru": "Оплата по контракту",       "en": "Contract payment"},
        "contract_payout":    {"ru": "Выплата по контракту",      "en": "Contract payout"},
        "patron_bonus":       {"ru": "Бонус патрона",             "en": "Patron bonus"},
        "alliance_payout":    {"ru": "Выплата альянса",           "en": "Alliance payout"},
        "business_seized":    {"ru": "Конфискация бизнеса",        "en": "Business seizure"},
        "founder_payout":     {"ru": "Выплата Founder Pass от администрации", "en": "Founder Pass payout from the administration"},
        "founder_pass_purchase": {"ru": "Покупка Founder Pass",    "en": "Founder Pass purchase"},
        "founder_pass_bonus": {"ru": "Founder Pass: бонус",       "en": "Founder Pass bonus"},
    }

    # Resource code → human name, RU/EN
    _RES_NAMES = {
        "energy":     {"ru": "Энергия",     "en": "Energy"},
        "cu":         {"ru": "Вычисления",  "en": "CU"},
        "quartz":     {"ru": "Кварц",       "en": "Quartz"},
        "traffic":    {"ru": "Трафик",      "en": "Traffic"},
        "cooling":    {"ru": "Охлаждение",  "en": "Cooling"},
        "biomass":    {"ru": "Биомасса",    "en": "Biomass"},
        "scrap":      {"ru": "Металлолом",  "en": "Scrap"},
        "chips":      {"ru": "Микросхемы",  "en": "Chips"},
        "nft":        {"ru": "NFT-арт",     "en": "NFT art"},
        "neurocode":  {"ru": "Нейрокод",    "en": "Neurocode"},
        "logistics":  {"ru": "Логистика",   "en": "Logistics"},
        "repair_kits":{"ru": "Ремкомплект", "en": "Repair kit"},
        "vr_experience": {"ru": "VR-опыт",  "en": "VR experience"},
        "crops":      {"ru": "Урожай",      "en": "Crops"},
        "materials":  {"ru": "Материалы",   "en": "Materials"},
        "goods":      {"ru": "Товары",      "en": "Goods"},
    }

    def _biz_name(btype):
        cfg = BUSINESSES.get(btype) or BUSINESSES.get(BUSINESS_KEY_MAP.get(btype, btype), {})
        nm = cfg.get("name") if cfg else None
        if isinstance(nm, dict):
            return nm.get(L) or nm.get("en") or nm.get("ru") or btype
        return nm or btype

    def _res_name(rt):
        return _RES_NAMES.get(rt, {}).get(L, rt)

    # Localized description templates
    def _build_description(ttype, tx, details):
        if ttype == "repair":
            # Always resolve business name fresh by type so language is correct;
            # fall back to stored business_name only if type is missing.
            btype = details.get("business_type") or tx.get("business_type")
            bn = _biz_name(btype) if btype else (details.get("business_name") or "")
            lvl = details.get("level")
            miss = details.get("missing_pct")
            if L == "ru":
                desc = f"Ремонт бизнеса «{bn}»"
                if lvl:
                    desc += f" (ур. {lvl})"
                if miss is not None:
                    desc += f" на {miss}%"
            else:
                desc = f"Repair of «{bn}» business"
                if lvl:
                    desc += f" (lvl {lvl})"
                if miss is not None:
                    desc += f", {miss}%"
            return desc
        if ttype == "business_build":
            btype = details.get("business_type") or tx.get("business_type")
            return (f"Строительство: {_biz_name(btype)}" if L == "ru" else f"Build: {_biz_name(btype)}") if btype else (
                "Строительство бизнеса" if L == "ru" else "Business build")
        if ttype == "business_purchase":
            btype = details.get("business_type") or tx.get("business_type")
            return (f"Покупка бизнеса: {_biz_name(btype)}" if L == "ru" else f"Business purchase: {_biz_name(btype)}") if btype else (
                "Покупка бизнеса" if L == "ru" else "Business purchase")
        if ttype == "business_sale":
            btype = details.get("business_type") or tx.get("business_type")
            return (f"Продажа бизнеса: {_biz_name(btype)}" if L == "ru" else f"Business sale: {_biz_name(btype)}") if btype else (
                "Продажа бизнеса" if L == "ru" else "Business sale")
        if ttype == "business_upgrade":
            btype = details.get("business_type") or tx.get("business_type")
            lvl = details.get("new_level")
            if btype:
                if L == "ru":
                    s = f"Улучшение «{_biz_name(btype)}»"
                    if lvl:
                        s += f" → ур. {lvl}"
                else:
                    s = f"Upgrade «{_biz_name(btype)}»"
                    if lvl:
                        s += f" → lvl {lvl}"
                return s
            return "Улучшение бизнеса" if L == "ru" else "Business upgrade"
        if ttype == "land_purchase":
            x = details.get("x") if "x" in details else details.get("plot_x")
            y = details.get("y") if "y" in details else details.get("plot_y")
            cid = details.get("city_id") or tx.get("city_id") or tx.get("island_id")
            # Fallback: parse "plot_coords" like "[9, 16]" or [9,16]
            if (x is None or y is None) and tx.get("plot_coords"):
                pc = tx.get("plot_coords")
                try:
                    if isinstance(pc, str):
                        import json as _json
                        parsed = _json.loads(pc)
                    else:
                        parsed = pc
                    if isinstance(parsed, (list, tuple)) and len(parsed) >= 2:
                        x, y = parsed[0], parsed[1]
                except Exception:
                    pass
            biz_label = _plot_business_label(details, tx)
            if L == "ru":
                parts = ["Покупка участка"]
                if x is not None and y is not None:
                    parts.append(f"({x}, {y})")
                if cid:
                    parts.append(f"в {cid}")
                base = " ".join(parts)
                if biz_label:
                    return f"{base} — на участке: {biz_label}"
                return f"{base} (пустой участок)"
            else:
                parts = ["Plot purchase"]
                if x is not None and y is not None:
                    parts.append(f"({x}, {y})")
                if cid:
                    parts.append(f"in {cid}")
                base = " ".join(parts)
                if biz_label:
                    return f"{base} — on plot: {biz_label}"
                return f"{base} (empty plot)"
        if ttype == "land_sale":
            x = details.get("x") if "x" in details else details.get("plot_x")
            y = details.get("y") if "y" in details else details.get("plot_y")
            cid = details.get("city_id") or tx.get("city_id") or tx.get("island_id")
            if (x is None or y is None) and tx.get("plot_coords"):
                pc = tx.get("plot_coords")
                try:
                    if isinstance(pc, str):
                        import json as _json
                        parsed = _json.loads(pc)
                    else:
                        parsed = pc
                    if isinstance(parsed, (list, tuple)) and len(parsed) >= 2:
                        x, y = parsed[0], parsed[1]
                except Exception:
                    pass
            biz_label = _plot_business_label(details, tx)
            if L == "ru":
                base = "Продажа участка"
                if x is not None and y is not None:
                    base += f" ({x}, {y})"
                if cid:
                    base += f" в {cid}"
                if biz_label:
                    base += f" — на участке: {biz_label}"
                return base
            else:
                base = "Plot sale"
                if x is not None and y is not None:
                    base += f" ({x}, {y})"
                if cid:
                    base += f" in {cid}"
                if biz_label:
                    base += f" — on plot: {biz_label}"
                return base
        if ttype == "land_sale_listing":
            return "Выставление участка на продажу" if L == "ru" else "Plot listed for sale"
        if ttype == "deposit":
            return "Пополнение баланса" if L == "ru" else "Balance deposit"
        if ttype in ("withdrawal", "instant_withdrawal"):
            if L == "ru":
                return "Вывод средств" + (" (мгновенный)" if ttype == "instant_withdrawal" else "")
            return "Withdrawal" + (" (instant)" if ttype == "instant_withdrawal" else "")
        if ttype in ("resource_sale", "resource_purchase", "market_purchase", "market_sale", "resource_buy", "resource_sell"):
            rt = details.get("resource_type") or tx.get("resource_type")
            amt = details.get("amount") or tx.get("resource_amount")
            rname = _res_name(rt) if rt else None
            is_sale = ttype in ("resource_sale", "market_sale", "resource_sell")
            if L == "ru":
                action = "Продажа" if is_sale else "Покупка"
                if rname:
                    s = f"{action} ресурса: {rname}"
                    if amt:
                        s += f" × {amt}"
                    return s
                return f"{action} ресурсов"
            else:
                action = "Sale" if is_sale else "Purchase"
                if rname:
                    s = f"{action} of resource: {rname}"
                    if amt:
                        s += f" × {amt}"
                    return s
                return f"{action} of resources"
        if ttype == "credit_taken":
            return "Получение кредита" if L == "ru" else "Credit taken"
        if ttype == "credit_payment":
            return "Погашение кредита" if L == "ru" else "Credit payment"
        if ttype == "patron_fee":
            return "Плата покровителю" if L == "ru" else "Patron fee"
        if ttype == "income_collection":
            return "Сбор дохода с бизнесов" if L == "ru" else "Business income collected"
        if ttype == "promo_activation":
            code = details.get("promo_code") or details.get("code")
            if L == "ru":
                return f"Активация промокода {code}" if code else "Активация промокода"
            return f"Promo activation {code}" if code else "Promo activation"
        if ttype == "warehouse_purchase":
            return "Покупка склада" if L == "ru" else "Warehouse purchase"
        if ttype == "warehouse_upgrade":
            return "Улучшение склада" if L == "ru" else "Warehouse upgrade"
        # Fallback
        return TYPE_NAME_I18N.get(ttype, {}).get(L) or ttype

    # Cache user lookups
    _user_cache = {}
    async def _resolve_username(ref):
        """Resolve a user id / wallet / email → display username (cached)."""
        if not ref:
            return None
        if ref in _user_cache:
            return _user_cache[ref]
        u = await db.users.find_one({
            "$or": [{"id": ref}, {"wallet_address": ref}, {"email": ref}, {"username": ref}]
        }, {"_id": 0, "username": 1, "display_name": 1, "email": 1})
        label = (u or {}).get("username") or (u or {}).get("display_name") or (u or {}).get("email") or ref
        _user_cache[ref] = label
        return label

    async def _user_label(tx):
        # Prefer existing fields
        label = tx.get("user_username") or tx.get("username") or tx.get("user_display_name")
        if label:
            return label
        uid = tx.get("user_id") or tx.get("user_wallet") or tx.get("from_address")
        if not uid:
            return None
        if uid in _user_cache:
            return _user_cache[uid]
        u = await db.users.find_one({
            "$or": [{"id": uid}, {"wallet_address": uid}, {"email": uid}, {"username": uid}]
        }, {"_id": 0, "username": 1, "display_name": 1, "email": 1})
        label = (u or {}).get("username") or (u or {}).get("display_name") or (u or {}).get("email") or uid
        _user_cache[uid] = label
        return label

    # Status display per language
    STATUS_I18N = {
        "pending":    {"ru": "В ожидании",   "en": "Pending"},
        "processing": {"ru": "Обрабатывается","en": "Processing"},
        "completed":  {"ru": "Выполнено",    "en": "Completed"},
        "failed":     {"ru": "Ошибка",       "en": "Failed"},
        "rejected":   {"ru": "Отклонено",    "en": "Rejected"},
    }

    # ---- Pre-batch: resolve plot info & businesses on those plots ----
    # Collect all plot_id / x,y references
    plot_ids = set()
    coord_refs = []  # list of (city_id, x, y) tuples
    for tx in transactions:
        d = tx.get("details") or {}
        pid = d.get("plot_id") or tx.get("plot_id")
        if pid:
            plot_ids.add(pid)
        cid = d.get("city_id") or tx.get("city_id") or tx.get("island_id")
        x = d.get("x") if "x" in d else d.get("plot_x")
        y = d.get("y") if "y" in d else d.get("plot_y")
        # Fallback: top-level plot_coords
        if (x is None or y is None) and tx.get("plot_coords"):
            try:
                pc = tx.get("plot_coords")
                if isinstance(pc, str):
                    import json as _json
                    pc = _json.loads(pc)
                if isinstance(pc, (list, tuple)) and len(pc) >= 2:
                    x, y = pc[0], pc[1]
            except Exception:
                pass
        if cid is not None and x is not None and y is not None:
            coord_refs.append((cid, x, y))

    # Lookup plots
    plots_by_id = {}
    if plot_ids:
        async for p in db.plots.find({"id": {"$in": list(plot_ids)}}, {"_id": 0}):
            plots_by_id[p["id"]] = p
    plots_by_coord = {}
    if coord_refs:
        # Normalize as $or on city_id+x+y
        or_clauses = [{"city_id": c, "x": x, "y": y} for (c, x, y) in coord_refs]
        async for p in db.plots.find({"$or": or_clauses}, {"_id": 0}):
            key = (p.get("city_id"), p.get("x"), p.get("y"))
            plots_by_coord[key] = p
            if p.get("id"):
                plots_by_id[p["id"]] = p

    # Lookup businesses on those plots
    biz_by_plot_id = {}
    biz_by_coord = {}
    if plots_by_id or plots_by_coord:
        ids = [pid for pid in plots_by_id.keys() if pid]
        if ids:
            async for b in db.businesses.find({"plot_id": {"$in": ids}}, {"_id": 0}):
                biz_by_plot_id[b.get("plot_id")] = b
        # Also try matching by coord
        if coord_refs:
            or_clauses = [{"city_id": c, "x": x, "y": y} for (c, x, y) in coord_refs]
            async for b in db.businesses.find({"$or": or_clauses}, {"_id": 0}):
                biz_by_coord[(b.get("city_id"), b.get("x"), b.get("y"))] = b

    def _plot_business_label(details, tx):
        """Return human-readable label of what is on the plot, or None."""
        pid = details.get("plot_id") or tx.get("plot_id")
        biz = None
        if pid and pid in biz_by_plot_id:
            biz = biz_by_plot_id[pid]
        if not biz:
            cid = details.get("city_id") or tx.get("city_id") or tx.get("island_id")
            x = details.get("x") if "x" in details else details.get("plot_x")
            y = details.get("y") if "y" in details else details.get("plot_y")
            if (x is None or y is None) and tx.get("plot_coords"):
                try:
                    import json as _json
                    pc = tx.get("plot_coords")
                    if isinstance(pc, str):
                        pc = _json.loads(pc)
                    if isinstance(pc, (list, tuple)) and len(pc) >= 2:
                        x, y = pc[0], pc[1]
                except Exception:
                    pass
            if cid is not None and x is not None and y is not None:
                biz = biz_by_coord.get((cid, x, y))
        if not biz:
            return None
        bn = _biz_name(biz.get("business_type", ""))
        lvl = biz.get("level")
        if L == "ru":
            return f"{bn}" + (f" (ур. {lvl})" if lvl else "")
        return f"{bn}" + (f" (lvl {lvl})" if lvl else "")

    # Enrich each transaction
    for tx in transactions:
        # Status display
        st = tx.get("status")
        tx["status_display"] = STATUS_I18N.get(st, {}).get(L, st or "")
        
        # Resolve canonical type
        ttype = tx.get("type") or tx.get("tx_type") or "trade"
        if ttype == "purchase_plot":
            ttype = "land_purchase"
        elif ttype == "build_business":
            ttype = "business_build"
        elif ttype == "demolish_business":
            ttype = "business_sale"
        elif ttype == "trade_resource":
            ttype = "resource_purchase"
        elif ttype == "resale_plot":
            ttype = "land_sale_listing"
        
        type_info = TRANSACTION_TYPES.get(ttype, {"name": ttype, "icon": "💱", "color": "gray"})
        i18n_name = TYPE_NAME_I18N.get(ttype, {}).get(L)
        tx["type_name"] = i18n_name or type_info.get("name", ttype)
        tx["type_icon"] = type_info.get("icon", "💱")
        tx["type_color"] = type_info.get("color", "gray")
        # Normalize tx_type for frontend filter
        if not tx.get("tx_type"):
            tx["tx_type"] = ttype
        
        # Always (re)build description in requested language so it's localized,
        # even if a stored description from earlier exists in another language.
        details = tx.get("details") or {}
        tx["description"] = _build_description(ttype, tx, details)
        
        # Ensure user_username is set
        if not tx.get("user_username"):
            try:
                tx["user_username"] = await _user_label(tx)
            except Exception:
                pass

        # Resolve buyer / seller usernames so the admin can see who bought and
        # who sold in a trade. Only use explicit buyer_id/seller_id fields so we
        # never mislabel deposit/withdrawal wallet addresses as buyer/seller.
        try:
            buyer_ref = tx.get("buyer_id")
            seller_ref = tx.get("seller_id")
            if buyer_ref:
                tx["buyer_username"] = tx.get("buyer_username") or await _resolve_username(buyer_ref)
            if seller_ref:
                tx["seller_username"] = tx.get("seller_username") or await _resolve_username(seller_ref)
        except Exception:
            pass

    return {"transactions": transactions, "total": total}


@admin_router.post("/transactions/export-csv")
async def admin_export_transactions_csv(
    payload: dict,
    lang: str = "ru",
    admin: User = Depends(get_admin_user)
):
    """
    Export selected (or filtered) transactions as CSV.
    Body:
      { "ids": ["tx1","tx2", ...]  }            -> export only those IDs
      { "filters": {"tx_type":"...", "status":"...", "limit":1000} } -> export by filter
    """
    from fastapi.responses import StreamingResponse
    import csv
    import io
    
    ids = payload.get("ids") or []
    filters = payload.get("filters") or {}
    
    if ids:
        query = {"id": {"$in": ids}}
    else:
        query = {}
        if filters.get("tx_type"):
            query["$or"] = [{"tx_type": filters["tx_type"]}, {"type": filters["tx_type"]}]
        if filters.get("status"):
            query["status"] = filters["status"]
    
    limit = int(filters.get("limit") or 5000)
    cursor = db.transactions.find(query, {"_id": 0}).sort("created_at", -1).limit(limit)
    rows = await cursor.to_list(limit)
    
    # Reuse same enrichment by calling admin_get_transactions logic in inline fashion.
    # Simplest: call the GET endpoint but that returns paginated list — easier to inline reuse via subquery:
    # We just do minimum here to add description + type_name based on TRANSACTION_TYPES + business name resolution.
    try:
        from transaction_history import TRANSACTION_TYPES
    except Exception:
        TRANSACTION_TYPES = {}
    
    L = (lang or "ru").lower()
    if L not in ("ru", "en"):
        L = "en"
    
    def _bn(btype):
        cfg = BUSINESSES.get(btype) or BUSINESSES.get(BUSINESS_KEY_MAP.get(btype, btype), {})
        nm = cfg.get("name") if cfg else None
        if isinstance(nm, dict):
            return nm.get(L) or nm.get("en") or btype
        return nm or btype
    
    # Build CSV with an Excel-friendly preamble:
    # • UTF-8 BOM so Cyrillic renders correctly in Excel/Numbers.
    # • `sep=,` hint on the first line — Excel (especially localised RU/DE
    #   builds where the list separator defaults to `;`) uses this to pick
    #   the correct delimiter and put each field into its own column.
    output = io.StringIO()
    output.write("\ufeff")            # UTF-8 BOM
    output.write("sep=,\r\n")         # Excel delimiter hint
    writer = csv.writer(output, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    
    headers = [
        "ID", "Date", "Type", "Status", "User", "Wallet/Email",
        "Amount GRAM", "Amount $CITY", "Business", "Plot", "Description"
    ]
    writer.writerow(headers)
    
    for tx in rows:
        details = tx.get("details") or {}
        ttype = tx.get("type") or tx.get("tx_type") or ""
        ti = TRANSACTION_TYPES.get(ttype, {})
        type_name = ti.get("name", ttype)
        biz = details.get("business_name") or (_bn(details.get("business_type") or "") if details.get("business_type") else "")
        plot = ""
        x = details.get("x") if "x" in details else details.get("plot_x")
        y = details.get("y") if "y" in details else details.get("plot_y")
        cid = details.get("city_id") or tx.get("city_id") or tx.get("island_id")
        # Fallback: top-level plot_coords
        if (x is None or y is None) and tx.get("plot_coords"):
            try:
                import json as _json
                pc = tx.get("plot_coords")
                if isinstance(pc, str):
                    pc = _json.loads(pc)
                if isinstance(pc, (list, tuple)) and len(pc) >= 2:
                    x, y = pc[0], pc[1]
            except Exception:
                pass
        if x is not None and y is not None:
            plot = f"({x}, {y})"
            if cid:
                plot += f" {cid}"
        amt_ton = tx.get("amount_ton") or tx.get("amount") or 0
        amt_city = tx.get("amount_city") or 0
        writer.writerow([
            tx.get("id", ""),
            tx.get("created_at", ""),
            type_name,
            tx.get("status", ""),
            tx.get("user_username", "") or "",
            tx.get("user_wallet", "") or tx.get("from_address", "") or "",
            amt_ton,
            amt_city,
            biz,
            plot,
            tx.get("description", "") or "",
        ])
    
    output.seek(0)
    filename = f"transactions_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename={filename}",
            "Cache-Control": "no-store",
        }
    )

@admin_router.post("/withdrawal/approve/{tx_id}")
async def admin_approve_withdrawal(tx_id: str, admin: User = Depends(require_scope("finance"))):
    """Одобрить вывод: одна реализация с кнопкой в Telegram-боте (withdrawals.py)."""
    import withdrawals as _wd
    try:
        r = await _wd.approve(db, tx_id)
    except _wd.WithdrawalError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)
    return {"status": "completed", "hash": r["hash"], "explorer_url": _wd.explorer_url(r["hash"])}


@admin_router.post("/withdrawal/reject/{tx_id}")
async def admin_reject_withdrawal(tx_id: str, admin: User = Depends(require_scope("finance"))):
    """Отклонение заявки с гарантированным возвратом на balance_ton (withdrawals.py, как и в боте)."""
    import withdrawals as _wd
    try:
        r = await _wd.reject(db, tx_id)
    except _wd.WithdrawalError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)
    return {"status": "success", "message": f"Возвращено {r['amount']} GRAM"}

# ONE definition of «a pending withdrawal» — the stats card counts it, the «Ожидающие выводы» tab lists it
PENDING_WITHDRAWAL_Q = {"status": "pending", "$or": [{"tx_type": "withdrawal"}, {"type": "withdrawal"}]}


@admin_router.get("/withdrawals/pending")
async def admin_pending_withdrawals(admin: User = Depends(get_admin_user)):
    """Every pending withdrawal (no paging: the list must match the counter on the stats card)."""
    rows = await db.transactions.find(PENDING_WITHDRAWAL_Q, {"_id": 0}).sort("created_at", 1).to_list(5000)
    uids = list({r.get("user_id") for r in rows if r.get("user_id") and not r.get("user_username")})
    names = {}
    if uids:
        async for u in db.users.find({"id": {"$in": uids}}, {"_id": 0, "id": 1, "username": 1, "display_name": 1, "email": 1}):
            names[u["id"]] = u.get("username") or u.get("display_name") or u.get("email") or u["id"]
    for r in rows:
        r["tx_type"] = r.get("tx_type") or "withdrawal"
        if not r.get("user_username"):
            r["user_username"] = names.get(r.get("user_id")) or r.get("user_id") or "—"
        if not r.get("to_address_display"):
            w = r.get("to_address") or r.get("user_wallet") or ""
            r["to_address_display"] = (to_user_friendly(w) or w) if w else ""
        if isinstance(r.get("created_at"), datetime):
            r["created_at"] = r["created_at"].isoformat()
    return {"count": len(rows), "withdrawals": rows}


@admin_router.get("/withdrawals")
async def admin_get_withdrawals(skip: int = 0, limit: int = 100, status: str = None, admin: User = Depends(get_admin_user)):
    """Get withdrawal requests for admin"""
    query = {"tx_type": "withdrawal"}
    if status:
        query["status"] = status
    
    withdrawals = await db.transactions.find(query, {"_id": 0}).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)
    total = await db.transactions.count_documents(query)
    
    settings = await db.game_settings.find_one({"type": "ton_wallet"}, {"_id": 0})
    treasury_wallet = settings.get("receiver_address_display", "") if settings else ""
    
    if not treasury_wallet:
        stored_raw = settings.get("receiver_address", "") if settings else ""
        treasury_wallet = stored_raw or ""
    
    for w in withdrawals:
        w["from_address"] = treasury_wallet
        w["from_address_display"] = treasury_wallet
        if "to_address_display" not in w or not w["to_address_display"]:
            # Convert user_wallet to user-friendly format (UQ...)
            user_wallet = w.get("user_wallet")
            if user_wallet:
                w["to_address_display"] = to_user_friendly(user_wallet) or user_wallet
            else:
                w["to_address_display"] = w.get("to_address_display") or ""
    
    return {
        "withdrawals": withdrawals, 
        "total": total, 
        "skip": skip, 
        "limit": limit, 
        "treasury_wallet": treasury_wallet
    }
