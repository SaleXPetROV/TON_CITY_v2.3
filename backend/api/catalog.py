"""Shared game constants and small helpers: who a player is, paying, resource names, business types, prices."""
import math

from fastapi import HTTPException

import quests as quest_engine
from core.helpers import get_user_identifiers as _helpers_get_user_identifiers
from api.base import _trade_db, db, logger


# ==================== GAME CONSTANTS ====================

# Tier-1 (1st-echelon) resources — used for the per-account starter resource
# assignment and the Trial Center business.
TIER1_RESOURCES = ["energy", "scrap", "quartz", "cu", "traffic", "cooling", "biomass"]

RESALE_COMMISSION = 0.15  # 15% tax on resale to prevent speculation
DEMOLISH_COST = 0.05  # 5% of business cost to demolish

# ==================== OWNERSHIP HELPER ====================
async def get_user_identifiers(current_user) -> dict:
    """Thin wrapper: the one implementation is core.helpers.get_user_identifiers."""
    return await _helpers_get_user_identifiers(_trade_db(), current_user)

# is_owner: single implementation in core/helpers.py (imported above)

def get_user_filter(user: dict) -> dict:
    """Get MongoDB filter to find user by best available identifier"""
    if user.get("email"):
        return {"email": user["email"]}
    if user.get("wallet_address"):
        return {"wallet_address": user["wallet_address"]}
    return {"id": user.get("id")}


# Mongo projection that hides ALL credential/secret fields from any user
# document returned to the client (even admins must never receive these).
USER_SECRET_PROJECTION = {
    "_id": 0, "hashed_password": 0, "password": 0, "password_hash": 0,
    "two_factor_secret": 0, "totp_secret": 0, "backup_codes": 0,
}


async def debit_user_split(match: dict, amount: float, **kw):
    """Списание: сначала бонусный баланс, затем реальный (см. core.balance)."""
    db = _trade_db()
    from core.balance import debit_user_split as _split
    return await _split(db, match, amount, **kw)


async def _tat_live(user_doc) -> float:
    """Spendable bonus + real TON, with the REAL frozen escrow (see core.balance.total_available_ton_live)."""
    db = _trade_db()
    from core.balance import total_available_ton_live
    return await total_available_ton_live(db, user_doc)


async def _insufficient_funds(user_doc, need_ton: float):
    """HTTP 400 «Недостаточно средств» на языке пользователя (бонус + реальный)."""
    from core.balance import insufficient_detail, total_available_ton
    from core.notif_i18n import user_lang
    try:   # the real frozen escrow (heals a drifted counter), so «доступно» is the true number
        from frozen_tenders import effective_frozen_city
        user_doc = {**user_doc, "frozen_city_for_tenders": await effective_frozen_city(db, user_doc)}
    except Exception:
        pass
    return HTTPException(status_code=400, detail=insufficient_detail(user_lang(user_doc), need_ton, total_available_ton(user_doc)))


# Daily activity thresholds for the daily-reward gate (buy AND sell any resource).
DAILY_BUY_REQUIRED = 30
DAILY_SELL_REQUIRED = 95


async def bump_daily_trade(user_identifiers, bought: int = 0, sold: int = 0):
    """Track a user's daily resource-trade activity (units bought / sold today).

    Resets counters when the calendar day (UTC) changes, then increments.
    `user_identifiers` may be a user dict, a single id/wallet string, or a list
    of identifiers (id and/or wallet_address).
    """
    db = _trade_db()
    try:
        bought = int(bought or 0)
        sold = int(sold or 0)
        if bought <= 0 and sold <= 0:
            return
        # Resolve identifiers into an $or match.
        ids = []
        if isinstance(user_identifiers, dict):
            for f in ("id", "wallet_address"):
                if user_identifiers.get(f):
                    ids.append(user_identifiers[f])
        elif isinstance(user_identifiers, (list, tuple, set)):
            ids = [x for x in user_identifiers if x]
        elif user_identifiers:
            ids = [user_identifiers]
        if not ids:
            return
        match = {"$or": [{"id": x} for x in ids] + [{"wallet_address": x} for x in ids]}
        from core.timeutil import msk_today_str
        today = msk_today_str()          # game day = Moscow time (same as the daily reward)
        # Reset stale counters first (only when the stored date is not today).
        await db.users.update_one(
            {"$and": [match, {"daily_trade.date": {"$ne": today}}]},
            {"$set": {"daily_trade": {"date": today, "bought": 0, "sold": 0}}},
        )
        await db.users.update_one(
            match,
            {"$set": {"daily_trade.date": today},
             "$inc": {"daily_trade.bought": bought, "daily_trade.sold": sold}},
        )
        if bought > 0:
            quest_engine.fire(ids, "market_buy", bought)
    except Exception as _e:
        logger.debug(f"bump_daily_trade failed: {_e}")


# Translate resource codes to localized names
RESOURCE_NAMES = {
    "energy": "Энергия", "cu": "Вычисления", "quartz": "Кварц", 
    "traffic": "Трафик", "cooling": "Охлаждение", "biomass": "Биомасса", "scrap": "Металлолом",
    "chips": "Микросхемы", "nft": "NFT-арт", "neurocode": "Нейрокод",
    "logistics": "Логистика", "repair_kits": "Ремкомплект", "vr_experience": "VR-опыт",
    "profit_ton": "GRAM-прибыль",
    "neuro_core": "Нейро-ядро", "gold_bill": "Золотой вексель", "license_token": "Лицензия",
    "luck_chip": "Фишка удачи", "war_protocol": "Боевой протокол", 
    "bio_module": "Био-модуль", "gateway_code": "Код шлюза",
}
def translate_resource_name(resource_code: str) -> str:
    return RESOURCE_NAMES.get(resource_code, resource_code)


# get_businesses_query: single implementation in core/helpers.py (imported above)
TRADE_COMMISSION = 0.0  # No trade commission - income tax applies when user receives money
RENTAL_COMMISSION = 0.10
WITHDRAWAL_COMMISSION = 0.03
MIN_WITHDRAWAL = 1.0
BASE_TAX_RATE = 0.10
PROGRESSIVE_TAX = {
    0.05: 0.12,
    0.10: 0.15,
    0.15: 0.18,
    0.20: 0.22,
    0.25: 0.25,
}

# Level system multipliers
LEVEL_CONFIG = {
    1: {"xp_required": 0, "income_mult": 1.0, "speed_mult": 1.0, "bonus": None, "upgrade_cost": 0},
    2: {"xp_required": 100, "income_mult": 1.2, "speed_mult": 1.1, "bonus": "upgrades", "upgrade_cost": 5},
    3: {"xp_required": 300, "income_mult": 1.5, "speed_mult": 1.2, "bonus": "discount_5", "upgrade_cost": 10},
    4: {"xp_required": 600, "income_mult": 1.8, "speed_mult": 1.3, "bonus": "storage", "upgrade_cost": 20},
    5: {"xp_required": 1000, "income_mult": 2.2, "speed_mult": 1.5, "bonus": "automation_1", "upgrade_cost": 35},
    6: {"xp_required": 1500, "income_mult": 2.7, "speed_mult": 1.7, "bonus": "discount_10", "upgrade_cost": 50},
    7: {"xp_required": 2200, "income_mult": 3.3, "speed_mult": 2.0, "bonus": "automation_2", "upgrade_cost": 75},
    8: {"xp_required": 3000, "income_mult": 4.0, "speed_mult": 2.3, "bonus": "vip", "upgrade_cost": 100},
    9: {"xp_required": 4000, "income_mult": 5.0, "speed_mult": 2.7, "bonus": "franchise", "upgrade_cost": 150},
    10: {"xp_required": 5500, "income_mult": 6.5, "speed_mult": 3.0, "bonus": "corporation", "upgrade_cost": 200},
}

# Player levels
PLAYER_LEVELS = {
    "novice": {"min_turnover": 0, "max_plots": 3, "max_market_share": 0.05},
    "entrepreneur": {"min_turnover": 100, "max_plots": 7, "max_market_share": 0.10},
    "businessman": {"min_turnover": 500, "max_plots": 15, "max_market_share": 0.15},
    "magnate": {"min_turnover": 2000, "max_plots": 30, "max_market_share": 0.20},
    "oligarch": {"min_turnover": 10000, "max_plots": 50, "max_market_share": 0.25},
    1: {"min_turnover": 0, "max_plots": 3, "max_market_share": 0.05},
    2: {"min_turnover": 50, "max_plots": 5, "max_market_share": 0.07},
    3: {"min_turnover": 100, "max_plots": 7, "max_market_share": 0.10},
    4: {"min_turnover": 250, "max_plots": 10, "max_market_share": 0.12},
    5: {"min_turnover": 500, "max_plots": 15, "max_market_share": 0.15},
}

# Zone configuration
ZONES = {  # noqa: F811
    "center": {"radius_max": 10, "plot_limit": 3, "price_mult": 1.0},
    "business": {"radius_max": 25, "plot_limit": 10, "price_mult": 0.7},
    "residential": {"radius_max": 40, "plot_limit": 15, "price_mult": 0.45},
    "industrial": {"radius_max": 50, "plot_limit": 20, "price_mult": 0.25},
    "outskirts": {"radius_max": 100, "plot_limit": 30, "price_mult": 0.12},
}

# Business types with full configuration
BUSINESS_TYPES = {
    "farm": {
        "name": {"en": "Farm", "ru": "Ферма", "zh": "农场"},
        "icon": "🌾",
        "sector": "primary",
        "cost": 5,
        "build_time_hours": 2,
        "materials_required": 50,
        "energy_consumption": 10,
        "produces": "crops",
        "production_rate": 100,
        "requires": None,
        "base_income": 2.4,
        "operating_cost": 0.3,
        "allowed_zones": ["residential", "industrial", "outskirts"],
        "max_per_player": 10,
        "min_builders": 1,
    },
    "power_plant": {
        "name": {"en": "Power Plant", "ru": "Электростанция", "zh": "发电厂"},
        "icon": "⚡",
        "sector": "primary",
        "cost": 20,
        "build_time_hours": 8,
        "materials_required": 300,
        "energy_consumption": 0,
        "produces": "energy",
        "production_rate": 500,
        "requires": None,
        "base_income": 2.4,
        "operating_cost": 0.8,
        "allowed_zones": ["industrial", "outskirts"],
        "max_per_player": 3,
        "min_builders": 2,
    },
    "quarry": {
        "name": {"en": "Quarry", "ru": "Карьер", "zh": "采石场"},
        "icon": "⛏️",
        "sector": "primary",
        "cost": 25,
        "build_time_hours": 10,
        "materials_required": 200,
        "energy_consumption": 80,
        "produces": "materials",
        "production_rate": 50,
        "requires": None,
        "base_income": 6.0,
        "operating_cost": 1.5,
        "allowed_zones": ["industrial", "outskirts"],
        "max_per_player": 5,
        "min_builders": 2,
    },
    "factory": {
        "name": {"en": "Factory", "ru": "Завод", "zh": "工厂"},
        "icon": "🏭",
        "sector": "secondary",
        "cost": 15,
        "build_time_hours": 6,
        "materials_required": 150,
        "energy_consumption": 50,
        "produces": "goods",
        "production_rate": 30,
        "requires": "crops",
        "consumption_rate": 50,
        "base_income": 2.88,
        "operating_cost": 1.44,
        "allowed_zones": ["business", "industrial"],
        "max_per_player": 8,
        "min_builders": 2,
    },
    "shop": {
        "name": {"en": "Shop", "ru": "Магазин", "zh": "商店"},
        "icon": "🏪",
        "sector": "tertiary",
        "cost": 10,
        "build_time_hours": 4,
        "materials_required": 100,
        "energy_consumption": 20,
        "produces": "retail",
        "production_rate": 0,
        "requires": "goods",
        "consumption_rate": 30,
        "base_income": 4.8,
        "operating_cost": 0.5,
        "allowed_zones": ["center", "business", "residential"],
        "max_per_player": 15,
        "min_builders": 1,
        "customer_flow": {"center": 100, "business": 60, "residential": 40},
    },
    "restaurant": {
        "name": {"en": "Restaurant", "ru": "Ресторан", "zh": "餐厅"},
        "icon": "🍽️",
        "sector": "tertiary",
        "cost": 12,
        "build_time_hours": 5,
        "materials_required": 120,
        "energy_consumption": 30,
        "produces": "food_service",
        "production_rate": 30,
        "requires": "crops",
        "consumption_rate": 30,
        "base_income": 5.4,
        "operating_cost": 0.86,
        "allowed_zones": ["center", "business", "residential"],
        "max_per_player": 10,
        "min_builders": 1,
    },
    "bank": {
        "name": {"en": "Bank", "ru": "Банк", "zh": "银行"},
        "icon": "🏦",
        "sector": "quaternary",
        "cost": 50,
        "build_time_hours": 24,
        "materials_required": 500,
        "energy_consumption": 40,
        "produces": "finance",
        "production_rate": 0,
        "requires": None,
        "base_income": 4.5,
        "operating_cost": 0.6,
        "allowed_zones": ["center", "business"],
        "max_per_player": 1,
        "min_builders": 3,
    },
}

# Resource prices (base) - V2.0: All prices >= MIN_PRICE_TON (0.01)
RESOURCE_PRICES = {
    "crops": 0.01,
    "energy": 0.01,
    "materials": 0.01,
    "fuel": 0.01,
    "ore": 0.01,
    "goods": 0.01,
    "refined_fuel": 0.015,
    "steel": 0.012,
    "textiles": 0.01,
    # New V2.0 resources
    "cu": 0.02,
    "quartz": 0.015,
    "traffic": 0.012,
    "cooling": 0.02,
    "biomass": 0.018,
    "scrap": 0.01,
    "chips": 0.10,
    "nft": 0.15,
    "neurocode": 0.20,
    "logistics": 0.05,
    "repair_kits": 0.08,
    "vr_experience": 0.12,
    "shares": 0.50,
}

# ==================== HELPER FUNCTIONS ====================

def calculate_plot_price(x: int, y: int) -> tuple:
    """Calculate plot price and zone based on distance from center"""
    center_x, center_y = 50, 50
    distance = math.sqrt((x - center_x)**2 + (y - center_y)**2)
    
    zone = "outskirts"
    for zone_name, config in ZONES.items():
        if distance <= config["radius_max"]:
            zone = zone_name
            break
    
    max_distance = math.sqrt(50**2 + 50**2)
    price = 10 + 90 * (1 - distance / max_distance)
    return round(price, 2), zone

def get_tax_rate(market_share: float) -> float:
    """Get progressive tax rate based on market share"""
    for threshold, rate in sorted(PROGRESSIVE_TAX.items(), reverse=True):
        if market_share >= threshold:
            return rate
    return BASE_TAX_RATE

def calculate_business_income(business_type: str, level: int, zone: str, connections: int) -> dict:
    """Calculate business income with all factors"""
    bt = BUSINESS_TYPES.get(business_type)
    if not bt:
        return {"gross": 0, "tax": 0, "net": 0}
    
    base = bt["base_income"]
    zone_mult = ZONES.get(zone, {}).get("price_mult", 0.5)
    level_mult = LEVEL_CONFIG.get(level, LEVEL_CONFIG[1])["income_mult"]
    conn_bonus = 1 + (connections * 0.05)
    
    gross = base * zone_mult * level_mult * conn_bonus
    tax = gross * BASE_TAX_RATE
    operating = bt.get("operating_cost", 0)
    net = gross - tax - operating
    
    return {
        "gross": round(gross, 4),
        "tax": round(tax, 4),
        "operating_cost": round(operating, 4),
        "net": round(max(0, net), 4)
    }

# Translation helper
def t(key: str, lang: str = "en") -> str:
    """Simple translation helper"""
    translations = {
        "max_plots_reached": {"en": "Maximum plots reached for your level", "ru": "Достигнуто максимальное количество участков для вашего уровня"},
        "plot_not_available": {"en": "Plot not available", "ru": "Участок недоступен"},
        "invalid_zone": {"en": "Business not allowed in this zone", "ru": "Бизнес не разрешён в этой зоне"},
        "plot_purchased": {"en": "Plot purchased successfully", "ru": "Участок успешно приобретён"},
        "business_built": {"en": "Business built successfully", "ru": "Бизнес успешно построен"},
    }
    return translations.get(key, {}).get(lang, key)
