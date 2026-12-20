"""
GRAM-City Economic Strategy - Business Configuration V2.0
21 business types across 3 tiers with 10 levels each.
Production growth: +50% per level
Consumption growth: +45% per level
Upgrade cost growth: +60% per level
Durability proportionally affects income (30% quality drop = 30% income drop)
"""

# ==================== TIER TAX RATES ====================
TIER_TAXES = {
    1: 0.15,  # 15% - Basic production
    2: 0.23,  # 23% - Processing
    3: 0.30,  # 30% - Financial/Infrastructure
}

# Turnover tax on every market transaction
TURNOVER_TAX_RATE = 0.02  # 2%

# ==================== PATRON CONFIG ====================
PATRON_TAX_RATE = 0.01  # 1% to patron
INSTANT_WITHDRAWAL_FEE = 0.01  # 1% to bank

PATRON_BONUSES = {
    "gram_bank": {
        "type": "income",
        "multiplier_range": (1.05, 1.25),
    },
    "validator": {
        "type": "production",
        "multiplier_range": (1.10, 1.50),
    },
    "dex": {
        "type": "trade",
        "multiplier_range": (1.05, 1.20),
    },
    "casino": {
        "type": "luck",
        "multiplier_range": (1.01, 1.10),
    },
    "arena": {
        "type": "reputation",
        "multiplier_range": (1.05, 1.15),
    },
    "incubator": {
        "type": "upgrade",
        "multiplier_range": (0.95, 0.80),
    },
    "bridge": {
        "type": "transfer",
        "multiplier_range": (0.98, 0.90),
    },
}

# ==================== MINIMUM PRICE RULE ====================
MIN_PRICE_TON = 0.01  # Nothing in the game can cost less than 0.01 TON

# ==================== RESOURCE TYPES ====================
# ALL base_price values are >= 0.01 TON to enforce minimum price rule
RESOURCE_TYPES = {
    "energy":        {"name_ru": "Энергия",        "name_en": "Energy",        "tier": 1, "icon": "⚡", "base_price": 3.0,    "warehouse_weight": 1},
    "scrap":         {"name_ru": "Металл",          "name_en": "Metal",         "tier": 1, "icon": "🔩", "base_price": 3.6,    "warehouse_weight": 1},
    "quartz":        {"name_ru": "Кварц",           "name_en": "Quartz",        "tier": 1, "icon": "💠", "base_price": 3.6,    "warehouse_weight": 1},
    "cu":            {"name_ru": "Вычисления",      "name_en": "Compute",       "tier": 1, "icon": "🔢", "base_price": 3.4,    "warehouse_weight": 1},
    "traffic":       {"name_ru": "Трафик",          "name_en": "Traffic",       "tier": 1, "icon": "📶", "base_price": 3.9,    "warehouse_weight": 1},
    "cooling":       {"name_ru": "Холод",           "name_en": "Cooling",       "tier": 1, "icon": "🧊", "base_price": 3.5,    "warehouse_weight": 1},
    "biomass":       {"name_ru": "Биомасса",        "name_en": "Biomass",       "tier": 1, "icon": "🍏", "base_price": 3.3,    "warehouse_weight": 1},
    "chips":         {"name_ru": "Чип",             "name_en": "Chip",          "tier": 2, "icon": "💾", "base_price": 85.0,   "warehouse_weight": 5},
    "neurocode":     {"name_ru": "ИИ-Модель",       "name_en": "AI Model",      "tier": 2, "icon": "🧠", "base_price": 110.0,  "warehouse_weight": 5},
    "nft":           {"name_ru": "NFT-Арт",         "name_en": "NFT Art",       "tier": 2, "icon": "🖼️", "base_price": 135.0,  "warehouse_weight": 5},
    "vr_experience": {"name_ru": "VR-Контент",      "name_en": "VR Content",    "tier": 2, "icon": "🎬", "base_price": 135.0,  "warehouse_weight": 5},
    "logistics":     {"name_ru": "Топливо",         "name_en": "Fuel",          "tier": 2, "icon": "⛽", "base_price": 145.0,  "warehouse_weight": 5},
    "profit_ton":    {"name_ru": "Кибер-фуд",       "name_en": "Cyber Food",    "tier": 2, "icon": "🍱", "base_price": 125.0,  "warehouse_weight": 5},
    "repair_kits":   {"name_ru": "Ремкомплект",     "name_en": "Repair Kit",    "tier": 2, "icon": "🧰", "base_price": 140.0,  "warehouse_weight": 5},
    "neuro_core":    {"name_ru": "Нейро-ядро",      "name_en": "Neuro Core",    "tier": 3, "icon": "🔮", "base_price": 5500.0, "warehouse_weight": 20},
    "gold_bill":     {"name_ru": "Золотой вексель",  "name_en": "Gold Bill",     "tier": 3, "icon": "📜", "base_price": 6500.0, "warehouse_weight": 20},
    "license_token": {"name_ru": "Лицензия",        "name_en": "License",       "tier": 3, "icon": "🎫", "base_price": 5500.0, "warehouse_weight": 20},
    "luck_chip":     {"name_ru": "Фишка удачи",     "name_en": "Luck Chip",     "tier": 3, "icon": "🎲", "base_price": 5500.0, "warehouse_weight": 20},
    "war_protocol":  {"name_ru": "Боевой протокол",  "name_en": "War Protocol",  "tier": 3, "icon": "⚔️", "base_price": 5500.0, "warehouse_weight": 20},
    "bio_module":    {"name_ru": "Био-модуль",      "name_en": "Bio Module",    "tier": 3, "icon": "🧬", "base_price": 5700.0, "warehouse_weight": 20},
    "gateway_code":  {"name_ru": "Код шлюза",       "name_en": "Gateway Code",  "tier": 3, "icon": "🔑", "base_price": 5700.0, "warehouse_weight": 20},
}

# Warehouse weight by tier: how many warehouse slots 1 unit of this resource occupies
WAREHOUSE_WEIGHTS = {1: 1, 2: 5, 3: 20}

def get_warehouse_weight(resource_type: str) -> int:
    """Get warehouse slot weight for a resource type based on its tier.

    Tutorial-reward units (`<base>_tutorial`) are kept off the warehouse shelves
    entirely — they occupy 0 slots so the free graduation resource never eats
    into the player's storage capacity.
    """
    if isinstance(resource_type, str) and resource_type.endswith("_tutorial"):
        return 0
    rt = RESOURCE_TYPES.get(resource_type, {})
    tier = rt.get("tier", 1)
    return WAREHOUSE_WEIGHTS.get(tier, 1)

# Resource weights for storage
# Tier 1 = 1 unit/slot, Tier 2 = 5 units/slot, Tier 3 = 20 units/slot
RESOURCE_WEIGHTS = {
    # Tier 1
    "energy": 1, "cu": 1, "quartz": 1, "traffic": 1,
    "cooling": 1, "biomass": 1, "scrap": 1,
    # Tier 2
    "chips": 5, "nft": 5, "neurocode": 5,
    "logistics": 5, "repair_kits": 5, "vr_experience": 5,
    "profit_ton": 5,
    # Tier 3
    "neuro_core": 20, "gold_bill": 20, "license_token": 20,
    "luck_chip": 20, "war_protocol": 20, "bio_module": 20,
    "gateway_code": 20,
}

# ==================== NPC PRICE CONTROL ====================
NPC_PRICE_FLOOR = 0.70   # NPC buys if price drops below 70% of base
NPC_PRICE_CEILING = 1.50  # NPC sells if price rises above 150% of base
MONOPOLY_THRESHOLD = 0.40  # 40% market share = double sale tax
MIDNIGHT_DECAY_RATE = 0.10  # 10% inventory loss daily at 00:00 MSK

# ==================== EXACT PRODUCTION/CONSUMPTION DATA ====================
# All values are per-tick (per cycle). Format: {level: value}
# Production grows ~+50% per level, Consumption grows ~+45% per level

BUSINESS_LEVELS = {
    "helios": {
        "production": {1: 110, 2: 126, 3: 145, 4: 167, 5: 192, 6: 221, 7: 254, 8: 293, 9: 336, 10: 387},
        "consumption": {1: {"biomass": 26}, 2: {"biomass": 29}, 3: {"biomass": 33}, 4: {"biomass": 37}, 5: {"biomass": 42}, 6: {"biomass": 47}, 7: {"biomass": 53}, 8: {"biomass": 60}, 9: {"biomass": 67}, 10: {"biomass": 75}},
        "storage": {1: 450, 2: 510, 3: 600, 4: 790, 5: 1040, 6: 1280, 7: 1820, 8: 2410, 9: 3190, 10: 4230},
    },
    "scrap_yard": {
        "production": {1: 95, 2: 109, 3: 126, 4: 144, 5: 166, 6: 191, 7: 220, 8: 253, 9: 291, 10: 334},
        "consumption": {1: {"energy": 26}, 2: {"energy": 29}, 3: {"energy": 33}, 4: {"energy": 37}, 5: {"energy": 42}, 6: {"energy": 47}, 7: {"energy": 53}, 8: {"energy": 60}, 9: {"energy": 67}, 10: {"energy": 75}},
        "storage": {1: 390, 2: 450, 3: 550, 4: 710, 5: 940, 6: 1240, 7: 1640, 8: 2170, 9: 2870, 10: 3810},
    },
    "quartz_mine": {
        "production": {1: 100, 2: 115, 3: 132, 4: 152, 5: 175, 6: 201, 7: 231, 8: 266, 9: 306, 10: 352},
        "consumption": {1: {"scrap": 25}, 2: {"scrap": 28}, 3: {"scrap": 32}, 4: {"scrap": 36}, 5: {"scrap": 40}, 6: {"scrap": 45}, 7: {"scrap": 51}, 8: {"scrap": 57}, 9: {"scrap": 64}, 10: {"scrap": 72}},
        "storage": {1: 410, 2: 470, 3: 560, 4: 700, 5: 930, 6: 1220, 7: 1620, 8: 2140, 9: 2830, 10: 3750},
    },
    "nano_dc": {
        "production": {1: 105, 2: 121, 3: 139, 4: 160, 5: 184, 6: 211, 7: 243, 8: 279, 9: 321, 10: 369},
        "consumption": {1: {"quartz": 26}, 2: {"quartz": 29}, 3: {"quartz": 33}, 4: {"quartz": 37}, 5: {"quartz": 42}, 6: {"quartz": 47}, 7: {"quartz": 53}, 8: {"quartz": 59}, 9: {"quartz": 67}, 10: {"quartz": 75}},
        "storage": {1: 430, 2: 490, 3: 580, 4: 730, 5: 960, 6: 1270, 7: 1690, 8: 2230, 9: 2960, 10: 3920},
    },
    "signal_tower": {
        "production": {1: 98, 2: 113, 3: 130, 4: 149, 5: 171, 6: 197, 7: 227, 8: 261, 9: 300, 10: 345},
        "consumption": {1: {"cu": 26}, 2: {"cu": 29}, 3: {"cu": 33}, 4: {"cu": 37}, 5: {"cu": 42}, 6: {"cu": 47}, 7: {"cu": 53}, 8: {"cu": 60}, 9: {"cu": 67}, 10: {"cu": 75}},
        "storage": {1: 400, 2: 460, 3: 540, 4: 690, 5: 920, 6: 1210, 7: 1600, 8: 2110, 9: 2800, 10: 3710},
    },
    "hydro_cooling": {
        "production": {1: 102, 2: 117, 3: 135, 4: 155, 5: 178, 6: 205, 7: 236, 8: 271, 9: 312, 10: 359},
        "consumption": {1: {"traffic": 25}, 2: {"traffic": 28}, 3: {"traffic": 32}, 4: {"traffic": 36}, 5: {"traffic": 40}, 6: {"traffic": 45}, 7: {"traffic": 51}, 8: {"traffic": 57}, 9: {"traffic": 64}, 10: {"traffic": 72}},
        "storage": {1: 420, 2: 480, 3: 560, 4: 720, 5: 950, 6: 1260, 7: 1670, 8: 2210, 9: 2930, 10: 3880},
    },
    "bio_farm": {
        "production": {1: 100, 2: 115, 3: 132, 4: 152, 5: 175, 6: 201, 7: 231, 8: 266, 9: 306, 10: 352},
        "consumption": {1: {"cooling": 24}, 2: {"cooling": 27}, 3: {"cooling": 30}, 4: {"cooling": 34}, 5: {"cooling": 39}, 6: {"cooling": 43}, 7: {"cooling": 49}, 8: {"cooling": 55}, 9: {"cooling": 62}, 10: {"cooling": 69}},
        "storage": {1: 410, 2: 470, 3: 550, 4: 710, 5: 930, 6: 1230, 7: 1630, 8: 2160, 9: 2860, 10: 3780},
    },
    "chips_factory": {
        "production": {1: 40, 2: 46, 3: 53, 4: 61, 5: 70, 6: 80, 7: 93, 8: 106, 9: 122, 10: 141},
        "consumption": {1: {"quartz": 207, "energy": 144}, 2: {"quartz": 233, "energy": 162}, 3: {"quartz": 263, "energy": 183}, 4: {"quartz": 297, "energy": 206}, 5: {"quartz": 333, "energy": 232}, 6: {"quartz": 373, "energy": 259}, 7: {"quartz": 424, "energy": 295}, 8: {"quartz": 472, "energy": 328}, 9: {"quartz": 530, "energy": 369}, 10: {"quartz": 598, "energy": 416}},
        "storage": {1: 1190, 2: 1360, 3: 1670, 4: 2280, 5: 3120, 6: 4280, 7: 5890, 8: 8130, 9: 11240, 10: 15540},
    },
    "ai_lab": {
        "production": {1: 35, 2: 40, 3: 46, 4: 53, 5: 61, 6: 70, 7: 81, 8: 93, 9: 107, 10: 123},
        "consumption": {1: {"cu": 215, "chips": 9}, 2: {"cu": 241, "chips": 10}, 3: {"cu": 271, "chips": 11}, 4: {"cu": 306, "chips": 13}, 5: {"cu": 345, "chips": 14}, 6: {"cu": 387, "chips": 16}, 7: {"cu": 438, "chips": 18}, 8: {"cu": 491, "chips": 21}, 9: {"cu": 552, "chips": 23}, 10: {"cu": 620, "chips": 26}},
        "storage": {1: 990, 2: 1190, 3: 1610, 4: 2210, 5: 2990, 6: 4240, 7: 5780, 8: 7900, 9: 10820, 10: 14850},
    },
    "nft_studio": {
        "production": {1: 30, 2: 34, 3: 40, 4: 46, 5: 52, 6: 60, 7: 69, 8: 80, 9: 92, 10: 106},
        "consumption": {1: {"traffic": 187, "neurocode": 9}, 2: {"traffic": 208, "neurocode": 10}, 3: {"traffic": 239, "neurocode": 12}, 4: {"traffic": 270, "neurocode": 13}, 5: {"traffic": 298, "neurocode": 14}, 6: {"traffic": 337, "neurocode": 16}, 7: {"traffic": 378, "neurocode": 18}, 8: {"traffic": 429, "neurocode": 21}, 9: {"traffic": 482, "neurocode": 23}, 10: {"traffic": 542, "neurocode": 26}},
        "storage": {1: 860, 2: 1030, 3: 1390, 4: 1900, 5: 2570, 6: 3600, 7: 4920, 8: 6730, 9: 9230, 10: 12670},
    },
    "vr_club": {
        "production": {1: 30, 2: 31, 3: 32, 4: 33, 5: 34, 6: 35, 7: 36, 8: 37, 9: 38, 10: 39},
        "consumption": {1: {"cooling": 187, "nft": 8}, 2: {"cooling": 189, "nft": 8}, 3: {"cooling": 191, "nft": 8}, 4: {"cooling": 193, "nft": 8}, 5: {"cooling": 195, "nft": 8}, 6: {"cooling": 196, "nft": 8}, 7: {"cooling": 197, "nft": 8}, 8: {"cooling": 198, "nft": 8}, 9: {"cooling": 199, "nft": 8}, 10: {"cooling": 199, "nft": 8}},
        "storage": {1: 850, 2: 1030, 3: 1390, 4: 1870, 5: 2540, 6: 3470, 7: 4750, 8: 6530, 9: 8980, 10: 12350},
    },
    "logistics_hub": {
        "production": {1: 33, 2: 38, 3: 44, 4: 50, 5: 58, 6: 66, 7: 76, 8: 88, 9: 101, 10: 116},
        "consumption": {1: {"energy": 240, "vr_experience": 9}, 2: {"energy": 271, "vr_experience": 9}, 3: {"energy": 307, "vr_experience": 9}, 4: {"energy": 342, "vr_experience": 10}, 5: {"energy": 388, "vr_experience": 10}, 6: {"energy": 432, "vr_experience": 10}, 7: {"energy": 486, "vr_experience": 10}, 8: {"energy": 550, "vr_experience": 10}, 9: {"energy": 617, "vr_experience": 11}, 10: {"energy": 692, "vr_experience": 11}},
        "storage": {1: 980, 2: 1190, 3: 1590, 4: 2170, 5: 2920, 6: 4090, 7: 5570, 8: 7590, 9: 10360, 10: 14170},
    },
    "cyber_cafe": {
        "production": {1: 30, 2: 34, 3: 40, 4: 46, 5: 52, 6: 60, 7: 69, 8: 80, 9: 92, 10: 106},
        "consumption": {1: {"biomass": 222, "logistics": 5}, 2: {"biomass": 247, "logistics": 6}, 3: {"biomass": 284, "logistics": 6}, 4: {"biomass": 320, "logistics": 7}, 5: {"biomass": 354, "logistics": 8}, 6: {"biomass": 400, "logistics": 9}, 7: {"biomass": 449, "logistics": 10}, 8: {"biomass": 509, "logistics": 11}, 9: {"biomass": 572, "logistics": 13}, 10: {"biomass": 643, "logistics": 14}},
        "storage": {1: 880, 2: 1060, 3: 1430, 4: 1920, 5: 2610, 6: 3620, 7: 4950, 8: 6790, 9: 9300, 10: 12760},
    },
    "repair_shop": {
        "production": {1: 28, 2: 32, 3: 37, 4: 43, 5: 49, 6: 56, 7: 65, 8: 74, 9: 86, 10: 99},
        "consumption": {1: {"scrap": 207, "profit_ton": 6}, 2: {"scrap": 232, "profit_ton": 7}, 3: {"scrap": 263, "profit_ton": 8}, 4: {"scrap": 299, "profit_ton": 9}, 5: {"scrap": 333, "profit_ton": 10}, 6: {"scrap": 373, "profit_ton": 11}, 7: {"scrap": 423, "profit_ton": 12}, 8: {"scrap": 470, "profit_ton": 14}, 9: {"scrap": 534, "profit_ton": 15}, 10: {"scrap": 600, "profit_ton": 17}},
        "storage": {1: 830, 2: 1000, 3: 1350, 4: 1810, 5: 2460, 6: 3350, 7: 4640, 8: 6250, 9: 8560, 10: 11760},
    },
    "validator": {
        "production": {1: 3, 2: 4, 3: 5, 4: 6, 5: 8, 6: 10, 7: 12, 8: 14, 9: 17, 10: 20},
        "consumption": {1: {"energy": 369, "neurocode": 49}, 2: {"energy": 447, "neurocode": 57}, 3: {"energy": 523, "neurocode": 64}, 4: {"energy": 572, "neurocode": 76}, 5: {"energy": 689, "neurocode": 89}, 6: {"energy": 769, "neurocode": 102}, 7: {"energy": 812, "neurocode": 108}, 8: {"energy": 818, "neurocode": 109}, 9: {"energy": 836, "neurocode": 111}, 10: {"energy": 800, "neurocode": 106}},
        "storage": {1: 1000, 2: 1220, 3: 1470, 4: 2100, 5: 3020, 6: 4400, 7: 6320, 8: 9140, 9: 13190, 10: 19090},
    },
    "gram_bank": {
        "production": {1: 3, 2: 4, 3: 5, 4: 6, 5: 8, 6: 10, 7: 12, 8: 14, 9: 17, 10: 20},
        "consumption": {1: {"cu": 670, "repair_kits": 54}, 2: {"cu": 799, "repair_kits": 62}, 3: {"cu": 934, "repair_kits": 71}, 4: {"cu": 1038, "repair_kits": 83}, 5: {"cu": 1251, "repair_kits": 94}, 6: {"cu": 1396, "repair_kits": 108}, 7: {"cu": 1474, "repair_kits": 119}, 8: {"cu": 1485, "repair_kits": 120}, 9: {"cu": 1519, "repair_kits": 122}, 10: {"cu": 1452, "repair_kits": 117}},
        "storage": {1: 1400, 2: 1690, 3: 1990, 4: 2400, 5: 3450, 6: 4990, 7: 7180, 8: 10390, 9: 15010, 10: 21730},
    },
    "dex": {
        "production": {1: 4, 2: 5, 3: 6, 4: 8, 5: 10, 6: 12, 7: 15, 8: 18, 9: 21, 10: 25},
        "consumption": {1: {"traffic": 794, "vr_experience": 54}, 2: {"traffic": 918, "vr_experience": 57}, 3: {"traffic": 1012, "vr_experience": 60}, 4: {"traffic": 1231, "vr_experience": 60}, 5: {"traffic": 1389, "vr_experience": 62}, 6: {"traffic": 1489, "vr_experience": 65}, 7: {"traffic": 1638, "vr_experience": 67}, 8: {"traffic": 1697, "vr_experience": 70}, 9: {"traffic": 1667, "vr_experience": 70}, 10: {"traffic": 1613, "vr_experience": 73}},
        "storage": {1: 1630, 2: 1880, 3: 2090, 4: 2520, 5: 2880, 6: 4080, 7: 5860, 8: 8410, 9: 11740, 10: 16980},
    },
    "casino": {
        "production": {1: 3, 2: 4, 3: 5, 4: 6, 5: 8, 6: 10, 7: 12, 8: 14, 9: 17, 10: 20},
        "consumption": {1: {"cooling": 663, "nft": 42}, 2: {"cooling": 818, "nft": 49}, 3: {"cooling": 939, "nft": 59}, 4: {"cooling": 1028, "nft": 65}, 5: {"cooling": 1238, "nft": 78}, 6: {"cooling": 1381, "nft": 87}, 7: {"cooling": 1459, "nft": 92}, 8: {"cooling": 1470, "nft": 93}, 9: {"cooling": 1503, "nft": 95}, 10: {"cooling": 1437, "nft": 91}},
        "storage": {1: 1320, 2: 1630, 3: 1920, 4: 2150, 5: 2980, 6: 4310, 7: 6190, 8: 8960, 9: 12930, 10: 18720},
    },
    "arena": {
        "production": {1: 4, 2: 5, 3: 6, 4: 8, 5: 10, 6: 12, 7: 15, 8: 18, 9: 21, 10: 25},
        "consumption": {1: {"scrap": 709, "profit_ton": 61}, 2: {"scrap": 820, "profit_ton": 69}, 3: {"scrap": 904, "profit_ton": 78}, 4: {"scrap": 1099, "profit_ton": 94}, 5: {"scrap": 1241, "profit_ton": 107}, 6: {"scrap": 1329, "profit_ton": 114}, 7: {"scrap": 1462, "profit_ton": 126}, 8: {"scrap": 1515, "profit_ton": 130}, 9: {"scrap": 1489, "profit_ton": 128}, 10: {"scrap": 1440, "profit_ton": 124}},
        "storage": {1: 1570, 2: 1840, 3: 2070, 4: 2570, 5: 2970, 6: 4190, 7: 5940, 8: 8650, 9: 12490, 10: 18070},
    },
    "incubator": {
        "production": {1: 3, 2: 4, 3: 5, 4: 6, 5: 8, 6: 10, 7: 12, 8: 14, 9: 17, 10: 20},
        "consumption": {1: {"biomass": 532, "chips": 59}, 2: {"biomass": 641, "chips": 68}, 3: {"biomass": 739, "chips": 80}, 4: {"biomass": 825, "chips": 91}, 5: {"biomass": 993, "chips": 107}, 6: {"biomass": 1108, "chips": 122}, 7: {"biomass": 1170, "chips": 130}, 8: {"biomass": 1179, "chips": 131}, 9: {"biomass": 1206, "chips": 134}, 10: {"biomass": 1153, "chips": 128}},
        "storage": {1: 1260, 2: 1530, 3: 1800, 4: 2500, 5: 3600, 6: 5320, 7: 7660, 8: 11080, 9: 16020, 10: 23190},
    },
    "bridge": {
        "production": {1: 4, 2: 5, 3: 6, 4: 8, 5: 10, 6: 12, 7: 15, 8: 18, 9: 21, 10: 25},
        "consumption": {1: {"quartz": 772, "logistics": 71}, 2: {"quartz": 893, "logistics": 81}, 3: {"quartz": 984, "logistics": 91}, 4: {"quartz": 1197, "logistics": 110}, 5: {"quartz": 1351, "logistics": 124}, 6: {"quartz": 1448, "logistics": 133}, 7: {"quartz": 1592, "logistics": 146}, 8: {"quartz": 1650, "logistics": 152}, 9: {"quartz": 1621, "logistics": 149}, 10: {"quartz": 1568, "logistics": 144}},
        "storage": {1: 1710, 2: 2000, 3: 2250, 4: 2790, 5: 3970, 6: 6010, 7: 8650, 8: 12420, 9: 17530, 10: 25310},
    },
}


# ==================== BUSINESS DEFINITIONS ====================
BUSINESSES = {
    # ===== TIER I: RESOURCE BASE (consumes Energy) =====
    "helios": {
        "name": {"en": "Helios Solar", "ru": "Солнечная станция"},
        "tier": 1,
        "produces": "energy",
        "base_cost_ton": 5,
        "upgrade_requires": "quartz",
        "daily_wear_range": (0.02, 0.03),  # 2-3% daily
        "description": {"en": "Solar power station - produces Energy", "ru": "Солнечная электростанция - производит Энергию"},
        "icon": "☀️",
    },
    "nano_dc": {
        "name": {"en": "Nano DC", "ru": "Дата-центр"},
        "tier": 1,
        "produces": "cu",
        "base_cost_ton": 8,
        "upgrade_requires": "chips",
        "daily_wear_range": (0.03, 0.04),
        "description": {"en": "Data center - produces Compute Power", "ru": "Дата-центр - производит Мощность"},
        "icon": "🖥️",
    },
    "quartz_mine": {
        "name": {"en": "Quartz Mine", "ru": "Шахта Кварца"},
        "tier": 1,
        "produces": "quartz",
        "base_cost_ton": 6,
        "upgrade_requires": "chips",
        "daily_wear_range": (0.04, 0.05),
        "description": {"en": "Quartz crystal mining", "ru": "Добыча кварца"},
        "icon": "💎",
    },
    "signal_tower": {
        "name": {"en": "Signal Tower", "ru": "Вышка Трафика"},
        "tier": 1,
        "produces": "traffic",
        "base_cost_ton": 4,
        "upgrade_requires": "chips",
        "daily_wear_range": (0.02, 0.03),
        "description": {"en": "Network traffic provider", "ru": "Провайдер сетевого трафика"},
        "icon": "📡",
    },
    "hydro_cooling": {
        "name": {"en": "Cooler", "ru": "Хладокомбинат"},
        "tier": 1,
        "produces": "cooling",
        "base_cost_ton": 5,
        "upgrade_requires": "chips",
        "daily_wear_range": (0.02, 0.04),
        "description": {"en": "Cooling systems", "ru": "Системы охлаждения"},
        "icon": "❄️",
    },
    "bio_farm": {
        "name": {"en": "Bio Farm", "ru": "Био-ферма"},
        "tier": 1,
        "produces": "biomass",
        "base_cost_ton": 4,
        "upgrade_requires": "quartz",
        "daily_wear_range": (0.03, 0.04),
        "description": {"en": "Organic biomass production", "ru": "Производство био-массы"},
        "icon": "🌿",
    },
    "scrap_yard": {
        "name": {"en": "Scrap Yard", "ru": "Свалка"},
        "tier": 1,
        "produces": "scrap",
        "base_cost_ton": 3,
        "upgrade_requires": None,
        "daily_wear_range": (0.02, 0.03),
        "description": {"en": "Scrap collection", "ru": "Сбор вторсырья"},
        "icon": "🏗️",
    },
    
    # ===== TIER II: PRODUCTION (consumes Tier 1 resources) =====
    "chips_factory": {
        "name": {"en": "Chips Factory", "ru": "Завод Микросхем"},
        "tier": 2,
        "produces": "chips",
        "base_cost_ton": 15,
        "upgrade_requires": "neurocode",
        "daily_wear_range": (0.04, 0.05),
        "description": {"en": "Microchip manufacturing", "ru": "Производство микросхем"},
        "icon": "🏭",
    },
    "nft_studio": {
        "name": {"en": "NFT Studio", "ru": "NFT-Студия"},
        "tier": 2,
        "produces": "nft",
        "base_cost_ton": 20,
        "upgrade_requires": "neurocode",
        "daily_wear_range": (0.03, 0.04),
        "description": {"en": "NFT creation studio", "ru": "Студия создания NFT"},
        "icon": "🎨",
    },
    "ai_lab": {
        "name": {"en": "AI Lab", "ru": "Лаборатория ИИ"},
        "tier": 2,
        "produces": "neurocode",
        "base_cost_ton": 25,
        "upgrade_requires": "nft",
        "daily_wear_range": (0.04, 0.06),
        "description": {"en": "AI neuro-code development", "ru": "Разработка нейро-кода"},
        "icon": "🧪",
    },
    "logistics_hub": {
        "name": {"en": "Logistics Hub", "ru": "Логистический Ангар"},
        "tier": 2,
        "produces": "logistics",
        "base_cost_ton": 12,
        "upgrade_requires": "chips",
        "daily_wear_range": (0.02, 0.04),
        "description": {"en": "Goods transportation", "ru": "Транспортировка товаров"},
        "icon": "🚁",
    },
    "cyber_cafe": {
        "name": {"en": "Cyber Cafe", "ru": "Кибер-кафе"},
        "tier": 2,
        "produces": "profit_ton",  # Cyber Food is a tradeable resource
        "base_cost_ton": 10,
        "upgrade_requires": "chips",
        "daily_wear_range": (0.02, 0.04),
        "description": {"en": "Produces Cyber Food", "ru": "Производит кибер-фуд"},
        "icon": "☕",
    },
    "repair_shop": {
        "name": {"en": "Repair Shop", "ru": "Ремзона"},
        "tier": 2,
        "produces": "repair_kits",
        "base_cost_ton": 8,
        "upgrade_requires": "chips",
        "daily_wear_range": (0.03, 0.04),
        "description": {"en": "Repair kits production", "ru": "Производство ремкомплектов"},
        "icon": "🛠️",
    },
    "vr_club": {
        "name": {"en": "VR Club", "ru": "VR-Клуб"},
        "tier": 2,
        "produces": "vr_experience",
        "base_cost_ton": 18,
        "upgrade_requires": "nft",
        "daily_wear_range": (0.04, 0.05),
        "description": {"en": "Virtual reality entertainment", "ru": "VR развлечения"},
        "icon": "👓",
    },
    
    # ===== TIER III: INFRASTRUCTURE (produces TON / Shares) =====
    "validator": {
        "name": {"en": "Validator Node", "ru": "Валидатор"},
        "tier": 3,
        "produces": "neuro_core",
        "base_cost_ton": 50,
        "upgrade_requires": "chips",
        "daily_wear_range": (0.05, 0.07),
        "description": {"en": "Blockchain validator - produces Neuro Core", "ru": "Валидатор блокчейна - производит Neuro Core"},
        "icon": "🛡️",
        "is_patron": True,
        "patron_type": "validator",
    },
    "gram_bank": {
        "name": {"en": "Gram Bank", "ru": "Банк Gram"},
        "tier": 3,
        "produces": "gold_bill",
        "base_cost_ton": 60,
        "upgrade_requires": "neurocode",
        "daily_wear_range": (0.03, 0.05),
        "description": {"en": "Banking services - produces Gold Bill", "ru": "Банковские услуги - производит Gold Bill"},
        "icon": "🏦",
        "is_patron": True,
        "patron_type": "gram_bank",
        "instant_withdrawal": True,
    },
    "dex": {
        "name": {"en": "DEX Exchange", "ru": "Биржа (DEX)"},
        "tier": 3,
        "produces": "license_token",
        "base_cost_ton": 55,
        "upgrade_requires": "nft",
        "daily_wear_range": (0.04, 0.05),
        "description": {"en": "Decentralized exchange - produces License", "ru": "Децентрализованная биржа - производит License"},
        "icon": "💹",
        "is_patron": True,
        "patron_type": "dex",
    },
    "casino": {
        "name": {"en": "Crypto Casino", "ru": "Казино"},
        "tier": 3,
        "produces": "luck_chip",
        "base_cost_ton": 70,
        "upgrade_requires": "neurocode",
        "daily_wear_range": (0.04, 0.06),
        "description": {"en": "Gambling entertainment - produces Luck Chip", "ru": "Азартные игры - производит Luck Chip"},
        "icon": "🎰",
        "is_patron": True,
        "patron_type": "casino",
    },
    "arena": {
        "name": {"en": "Battle Arena", "ru": "Арена"},
        "tier": 3,
        "produces": "war_protocol",
        "base_cost_ton": 45,
        "upgrade_requires": "nft",
        "daily_wear_range": (0.04, 0.05),
        "description": {"en": "PvP competitions - produces War Protocol", "ru": "PvP соревнования - производит War Protocol"},
        "icon": "🏟️",
        "is_patron": True,
        "patron_type": "arena",
    },
    "incubator": {
        "name": {"en": "Startup Incubator", "ru": "Инкубатор"},
        "tier": 3,
        "produces": "bio_module",
        "base_cost_ton": 40,
        "upgrade_requires": "nft",
        "daily_wear_range": (0.02, 0.04),
        "description": {"en": "Startup incubator - produces Bio Module", "ru": "Инкубатор стартапов - производит Bio Module"},
        "icon": "🐣",
        "is_patron": True,
        "patron_type": "incubator",
    },
    "bridge": {
        "name": {"en": "Cross-Chain Bridge", "ru": "Мост (Bridge)"},
        "tier": 3,
        "produces": "gateway_code",
        "base_cost_ton": 48,
        "upgrade_requires": "chips",
        "daily_wear_range": (0.03, 0.05),
        "description": {"en": "Cross-chain bridge - produces Gateway Code", "ru": "Кросс-чейн мост - производит Gateway Code"},
        "icon": "🌉",
        "is_patron": True,
        "patron_type": "bridge",
    },
}


# ==================== UPGRADE COSTS ====================
UPGRADE_COST_MULTIPLIER = 1.60  # +60% per level

# Maintenance costs by tier and level (daily TON cost)
MAINTENANCE_COSTS = {
    1: {1: 0.05, 2: 0.08, 3: 0.12, 4: 0.18, 5: 0.25, 6: 0.35, 7: 0.48, 8: 0.65, 9: 0.85, 10: 1.10},
    2: {1: 0.50, 2: 0.80, 3: 1.20, 4: 1.80, 5: 2.50, 6: 3.50, 7: 4.80, 8: 6.50, 9: 8.50, 10: 11.00},
    3: {1: 5.00, 2: 8.00, 3: 12.00, 4: 18.00, 5: 25.00, 6: 35.00, 7: 48.00, 8: 65.00, 9: 85.00, 10: 120.00},
}


# ==================== ESTIMATED DAILY NET INCOME (TON) ====================
# Guaranteed profitable: Tier 1 < Tier 2 < Tier 3
# Growth ×1.5 per level (matches production growth)
# These represent NET income after all costs (resources, tax, maintenance)
# with 100% durability and NO patron bonus

def _gen_income(base, levels=10):
    """Generate income table: base × 1.5^(level-1)"""
    return {lv: round(base * (1.5 ** (lv - 1)), 2) for lv in range(1, levels + 1)}

ESTIMATED_DAILY_INCOME = {
    # Tier 1: 0.5 - 1.5 TON/day at L1
    "helios":        _gen_income(1.00),
    "nano_dc":       _gen_income(0.85),
    "quartz_mine":   _gen_income(0.90),
    "signal_tower":  _gen_income(0.70),
    "hydro_cooling": _gen_income(0.60),
    "bio_farm":      _gen_income(0.80),
    "scrap_yard":    _gen_income(0.75),
    # Tier 2: 2 - 5 TON/day at L1
    "chips_factory": _gen_income(3.00),
    "nft_studio":    _gen_income(3.50),
    "ai_lab":        _gen_income(4.00),
    "logistics_hub": _gen_income(2.50),
    "cyber_cafe":    _gen_income(3.00),
    "repair_shop":   _gen_income(2.80),
    "vr_club":       _gen_income(3.50),
    # Tier 3: 8 - 25 TON/day at L1
    "validator":     _gen_income(10.0),
    "gram_bank":     _gen_income(12.0),
    "dex":           _gen_income(14.0),
    "casino":        _gen_income(20.0),
    "arena":         _gen_income(16.0),
    "incubator":     _gen_income(8.0),
    "bridge":        _gen_income(25.0),
}


# ==================== PATRONAGE BONUSES V2 ====================
# Tier 3 businesses provide bonuses to Tier 1 and 2 businesses
# Each patron type gives specific benefits to "child" businesses

PATRONAGE_EFFECTS = {
    "validator": {
        "name_ru": "Валидатор",
        "bonus_type": "production",
        "bonus_per_level": 0.03,     # +3% per patron level to production
        "max_bonus": 0.30,           # max +30% at patron L10
        "applies_to_tiers": [1, 2],  # Boosts all Tier 1 and 2
        "special": "Увеличивает производство подопечных бизнесов",
    },
    "gram_bank": {
        "name_ru": "Банк Gram",
        "bonus_type": "income",
        "bonus_per_level": 0.025,    # +2.5% per level to income
        "max_bonus": 0.25,
        "applies_to_tiers": [1, 2],
        "special": "Увеличивает доход подопечных бизнесов, мгновенный вывод",
    },
    "dex": {
        "name_ru": "Биржа DEX",
        "bonus_type": "trade",
        "bonus_per_level": 0.02,     # -2% per level on trade fees
        "max_bonus": 0.20,
        "applies_to_tiers": [1, 2],
        "special": "Снижает комиссию на торговлю для подопечных",
    },
    "casino": {
        "name_ru": "Казино",
        "bonus_type": "luck",
        "bonus_per_level": 0.01,     # +1% per level random bonus income
        "max_bonus": 0.10,
        "applies_to_tiers": [1, 2],
        "special": "Случайный бонус к доходу подопечных",
    },
    "arena": {
        "name_ru": "Арена",
        "bonus_type": "durability",
        "bonus_per_level": 0.02,     # -2% per level durability loss
        "max_bonus": 0.20,
        "applies_to_tiers": [1, 2],
        "special": "Снижает износ зданий подопечных",
    },
    "incubator": {
        "name_ru": "Инкубатор",
        "bonus_type": "upgrade_discount",
        "bonus_per_level": 0.03,     # -3% per level upgrade cost
        "max_bonus": 0.30,
        "applies_to_tiers": [1, 2],
        "special": "Снижает стоимость улучшений подопечных",
    },
    "bridge": {
        "name_ru": "Мост",
        "bonus_type": "transfer",
        "bonus_per_level": 0.015,    # -1.5% per level withdrawal fee
        "max_bonus": 0.15,
        "applies_to_tiers": [1, 2],
        "special": "Снижает комиссию на вывод для подопечных",
    },
}


def get_estimated_daily_income(business_type: str, level: int, durability: float = 100.0, patron_bonus: float = 0.0) -> float:
    """Get estimated daily net income in TON for a business"""
    incomes = ESTIMATED_DAILY_INCOME.get(business_type, {})
    base = incomes.get(level, incomes.get(1, 0))
    durability_mult = durability / 100.0
    return round(base * durability_mult * (1 + patron_bonus), 4)


def get_patron_effect(patron_type: str, patron_level: int) -> dict:
    """Get detailed patron bonus for a Tier 3 business"""
    effect = PATRONAGE_EFFECTS.get(patron_type, {})
    if not effect:
        return {"bonus": 0, "type": "none", "description": ""}
    bonus = min(effect["bonus_per_level"] * patron_level, effect["max_bonus"])
    return {
        "bonus": round(bonus, 4),
        "type": effect["bonus_type"],
        "max_bonus": effect["max_bonus"],
        "description": effect.get("special", ""),
        "applies_to": effect.get("applies_to_tiers", []),
    }


# ==================== WAREHOUSE CONFIG ====================
WAREHOUSE_CONFIG = {
    "base_capacity_multiplier": 3,  # Base storage = daily production × 3
    "overflow_stops_production": True,
    "expansion_slots": {
        1: {"unlock_level": 3, "capacity_days": 1.0},    # +1 day production
        2: {"unlock_level": 7, "capacity_days": 1.5},    # +1.5 days
        3: {"unlock_level": 10, "capacity_days": 2.0},   # +2 days
    },
    "slot_upgrade_costs": {
        1: {"scrap": 50, "energy": 100},                  # Tier 1
        2: {"scrap": 100, "repair_kits": 20},             # Tier 2
        3: {"scrap": 200, "chips": 30, "logistics": 50},  # Tier 3
    },
    "rental_tax_rate": 0.15,
}

# ROI estimates (days)
ROI_ESTIMATES = {
    1: (12, 18),   # Tier 1: 12-18 days
    2: (20, 30),   # Tier 2: 20-30 days
    3: (35, 50),   # Tier 3: 35-50 days
}


# ==================== HELPER FUNCTIONS ====================

def get_production(business_type: str, level: int) -> int:
    """Get exact production value for business at given level"""
    mapped_type = BUSINESS_KEY_MAP.get(business_type, business_type)
    levels = BUSINESS_LEVELS.get(mapped_type, {})
    prod = levels.get("production", {})
    return prod.get(level, prod.get(1, 0))


def get_consumption(business_type: str, level: int) -> int:
    """Get total consumption value for business at given level (sum of all resources)"""
    mapped_type = BUSINESS_KEY_MAP.get(business_type, business_type)
    levels = BUSINESS_LEVELS.get(mapped_type, {})
    cons = levels.get("consumption", {})
    val = cons.get(level, cons.get(1, 0))
    if isinstance(val, dict):
        return sum(val.values())
    return val


def get_consumption_breakdown(business_type: str, level: int) -> dict:
    """
    Get per-resource consumption breakdown.
    Returns: {resource_name: amount}
    """
    mapped_type = BUSINESS_KEY_MAP.get(business_type, business_type)
    levels = BUSINESS_LEVELS.get(mapped_type, {})
    cons = levels.get("consumption", {})
    val = cons.get(level, cons.get(1, {}))
    if not isinstance(val, dict):
        raise ValueError(f"invalid_recipe:{mapped_type}:{level}")
    return dict(val)


def calculate_effective_production(business_type: str, level: int, durability: float, patron_bonus: float = 1.0, user_buff_multiplier: float = 1.0) -> float:
    """
    Calculate production with durability modifier.
    RULE: 50-100% durability = 100% production. 5-50% = 80% production. 0% = stopped.
    durability is 0-100 float.
    `user_buff_multiplier` reflects active resource buffs (e.g. neuro_core +8%).
    """
    base = get_production(business_type, level)
    if durability <= 0:
        return 0.0
    elif durability < 50:
        durability_mult = 0.8
    else:
        durability_mult = 1.0
    return base * durability_mult * patron_bonus * user_buff_multiplier


def calculate_effective_income(business_type: str, level: int, durability: float, patron_bonus: float = 1.0, user_buff_multiplier: float = 1.0) -> float:
    """
    Calculate income with durability modifier.
    For Tier 3 TON producers: production value IS the income in internal units.
    Durability proportionally affects income.
    """
    production = calculate_effective_production(business_type, level, durability, patron_bonus, user_buff_multiplier)
    return production


def calculate_upgrade_cost(business_type: str, current_level: int) -> dict:
    """Calculate upgrade cost for next level from spreadsheet data"""
    if current_level >= 10:
        return None
    
    mapped_type = BUSINESS_KEY_MAP.get(business_type, business_type)
    costs = UPGRADE_COSTS_TABLE.get(mapped_type) or UPGRADE_COSTS_TABLE.get(business_type)
    if not costs:
        return None
    
    next_level = current_level + 1
    cost_data = costs.get(next_level)
    if not cost_data:
        return None
    
    return {
        "city": cost_data["city"],
        "resource_type": cost_data.get("resource"),
        "resource_amount": cost_data.get("qty", 0),
    }


# Upgrade costs from spreadsheet: {business_type: {target_level: {city, resource, qty}}}
UPGRADE_COSTS_TABLE = {
    "helios": {
        2: {"city": 640, "resource": "chips", "qty": 4},
        3: {"city": 690, "resource": "chips", "qty": 5},
        4: {"city": 840, "resource": "chips", "qty": 6},
        5: {"city": 980, "resource": "chips", "qty": 6},
        6: {"city": 1220, "resource": "chips", "qty": 7},
        7: {"city": 1350, "resource": "chips", "qty": 8},
        8: {"city": 1560, "resource": "chips", "qty": 10},
        9: {"city": 1800, "resource": "chips", "qty": 11},
        10: {"city": 2170, "resource": "chips", "qty": 13},
    },
    "scrap_yard": {
        2: {"city": 600, "resource": "repair_kits", "qty": 3},
        3: {"city": 790, "resource": "repair_kits", "qty": 3},
        4: {"city": 880, "resource": "repair_kits", "qty": 3},
        5: {"city": 1020, "resource": "repair_kits", "qty": 4},
        6: {"city": 1160, "resource": "repair_kits", "qty": 5},
        7: {"city": 1440, "resource": "repair_kits", "qty": 5},
        8: {"city": 1580, "resource": "repair_kits", "qty": 6},
        9: {"city": 1900, "resource": "repair_kits", "qty": 7},
        10: {"city": 2130, "resource": "repair_kits", "qty": 8},
    },
    "quartz_mine": {
        2: {"city": 620, "resource": "logistics", "qty": 3},
        3: {"city": 700, "resource": "logistics", "qty": 3},
        4: {"city": 970, "resource": "logistics", "qty": 3},
        5: {"city": 1110, "resource": "logistics", "qty": 4},
        6: {"city": 1270, "resource": "logistics", "qty": 4},
        7: {"city": 1390, "resource": "logistics", "qty": 5},
        8: {"city": 1700, "resource": "logistics", "qty": 6},
        9: {"city": 1910, "resource": "logistics", "qty": 7},
        10: {"city": 2210, "resource": "logistics", "qty": 8},
    },
    "nano_dc": {
        2: {"city": 740, "resource": "neurocode", "qty": 3},
        3: {"city": 700, "resource": "neurocode", "qty": 4},
        4: {"city": 960, "resource": "neurocode", "qty": 4},
        5: {"city": 1000, "resource": "neurocode", "qty": 5},
        6: {"city": 1160, "resource": "neurocode", "qty": 6},
        7: {"city": 1370, "resource": "neurocode", "qty": 7},
        8: {"city": 1610, "resource": "neurocode", "qty": 8},
        9: {"city": 1810, "resource": "neurocode", "qty": 9},
        10: {"city": 2110, "resource": "neurocode", "qty": 11},
    },
    "signal_tower": {
        2: {"city": 760, "resource": "nft", "qty": 3},
        3: {"city": 850, "resource": "nft", "qty": 3},
        4: {"city": 910, "resource": "nft", "qty": 4},
        5: {"city": 1110, "resource": "nft", "qty": 4},
        6: {"city": 1360, "resource": "nft", "qty": 5},
        7: {"city": 1520, "resource": "nft", "qty": 6},
        8: {"city": 1670, "resource": "nft", "qty": 7},
        9: {"city": 2030, "resource": "nft", "qty": 8},
        10: {"city": 2380, "resource": "nft", "qty": 9},
    },
    "hydro_cooling": {
        2: {"city": 630, "resource": "vr_experience", "qty": 3},
        3: {"city": 790, "resource": "vr_experience", "qty": 3},
        4: {"city": 840, "resource": "vr_experience", "qty": 4},
        5: {"city": 1120, "resource": "vr_experience", "qty": 4},
        6: {"city": 1230, "resource": "vr_experience", "qty": 5},
        7: {"city": 1350, "resource": "vr_experience", "qty": 6},
        8: {"city": 1590, "resource": "vr_experience", "qty": 7},
        9: {"city": 1890, "resource": "vr_experience", "qty": 8},
        10: {"city": 2190, "resource": "vr_experience", "qty": 9},
    },
    "bio_farm": {
        2: {"city": 610, "resource": "profit_ton", "qty": 3},
        3: {"city": 790, "resource": "profit_ton", "qty": 3},
        4: {"city": 810, "resource": "profit_ton", "qty": 4},
        5: {"city": 970, "resource": "profit_ton", "qty": 4},
        6: {"city": 1220, "resource": "profit_ton", "qty": 5},
        7: {"city": 1220, "resource": "profit_ton", "qty": 6},
        8: {"city": 1540, "resource": "profit_ton", "qty": 7},
        9: {"city": 1740, "resource": "profit_ton", "qty": 8},
        10: {"city": 2140, "resource": "profit_ton", "qty": 9},
    },
    "chips_factory": {
        2: {"city": 2620, "resource": "neurocode", "qty": 19},
        3: {"city": 2990, "resource": "neurocode", "qty": 23},
        4: {"city": 880, "resource": "neuro_core", "qty": 1},
        5: {"city": 1830, "resource": "neuro_core", "qty": 1},
        6: {"city": 2750, "resource": "neuro_core", "qty": 1},
        7: {"city": 5240, "resource": "neuro_core", "qty": 1},
        8: {"city": 5630, "resource": "neuro_core", "qty": 1},
        9: {"city": 8240, "resource": "neuro_core", "qty": 1},
        10: {"city": 10980, "resource": "neuro_core", "qty": 1},
    },
    "ai_lab": {
        2: {"city": 3030, "resource": "chips", "qty": 30},
        3: {"city": 3940, "resource": "chips", "qty": 38},
        4: {"city": 3730, "resource": "chips", "qty": 36},
        5: {"city": 3770, "resource": "gold_bill", "qty": 1},
        6: {"city": 3540, "resource": "gold_bill", "qty": 1},
        7: {"city": 6640, "resource": "gold_bill", "qty": 1},
        8: {"city": 6480, "resource": "gold_bill", "qty": 1},
        9: {"city": 11550, "resource": "gold_bill", "qty": 1},
        10: {"city": 12900, "resource": "gold_bill", "qty": 1},
    },
    "nft_studio": {
        2: {"city": 2870, "resource": "chips", "qty": 27},
        3: {"city": 1020, "resource": "license_token", "qty": 1},
        4: {"city": 3560, "resource": "license_token", "qty": 1},
        5: {"city": 3830, "resource": "license_token", "qty": 1},
        6: {"city": 5090, "resource": "license_token", "qty": 1},
        7: {"city": 7310, "resource": "license_token", "qty": 1},
        8: {"city": 8670, "resource": "license_token", "qty": 1},
        9: {"city": 7920, "resource": "license_token", "qty": 2},
        10: {"city": 9550, "resource": "license_token", "qty": 2},
    },
    "vr_club": {
        2: {"city": 1160, "resource": "neurocode", "qty": 8},
        3: {"city": 1160, "resource": "neurocode", "qty": 8},
        4: {"city": 1160, "resource": "neurocode", "qty": 8},
        5: {"city": 1160, "resource": "neurocode", "qty": 8},
        6: {"city": 1130, "resource": "neurocode", "qty": 9},
        7: {"city": 1130, "resource": "neurocode", "qty": 9},
        8: {"city": 1130, "resource": "neurocode", "qty": 9},
        9: {"city": 1130, "resource": "neurocode", "qty": 9},
        10: {"city": 1200, "resource": "neurocode", "qty": 9},
    },
    "logistics_hub": {
        2: {"city": 4200, "resource": "war_protocol", "qty": 1},
        3: {"city": 6220, "resource": "war_protocol", "qty": 1},
        4: {"city": 3470, "resource": "war_protocol", "qty": 1},
        5: {"city": 10250, "resource": "war_protocol", "qty": 1},
        6: {"city": 10380, "resource": "war_protocol", "qty": 1},
        7: {"city": 8910, "resource": "war_protocol", "qty": 2},
        8: {"city": 12940, "resource": "war_protocol", "qty": 2},
        9: {"city": 12270, "resource": "war_protocol", "qty": 2},
        10: {"city": 19240, "resource": "war_protocol", "qty": 2},
    },
    "cyber_cafe": {
        2: {"city": 1940, "resource": "chips", "qty": 18},
        3: {"city": 4320, "resource": "bio_module", "qty": 1},
        4: {"city": 1200, "resource": "bio_module", "qty": 1},
        5: {"city": 1350, "resource": "bio_module", "qty": 1},
        6: {"city": 4710, "resource": "bio_module", "qty": 1},
        7: {"city": 6610, "resource": "bio_module", "qty": 1},
        8: {"city": 10050, "resource": "bio_module", "qty": 1},
        9: {"city": 8760, "resource": "bio_module", "qty": 1},
        10: {"city": 9900, "resource": "bio_module", "qty": 2},
    },
    "repair_shop": {
        2: {"city": 2510, "resource": "chips", "qty": 25},
        3: {"city": 780, "resource": "gateway_code", "qty": 1},
        4: {"city": 2710, "resource": "gateway_code", "qty": 1},
        5: {"city": 2860, "resource": "gateway_code", "qty": 1},
        6: {"city": 4710, "resource": "gateway_code", "qty": 1},
        7: {"city": 8560, "resource": "gateway_code", "qty": 1},
        8: {"city": 6110, "resource": "gateway_code", "qty": 1},
        9: {"city": 8710, "resource": "gateway_code", "qty": 2},
        10: {"city": 8190, "resource": "gateway_code", "qty": 2},
    },
    "validator": {
        2: {"city": 11500, "resource": "gateway_code", "qty": 3},
        3: {"city": 11500, "resource": "gateway_code", "qty": 3},
        4: {"city": 11500, "resource": "gateway_code", "qty": 3},
        5: {"city": 11500, "resource": "gateway_code", "qty": 3},
        6: {"city": 11500, "resource": "gateway_code", "qty": 3},
        7: {"city": 11500, "resource": "gateway_code", "qty": 3},
        8: {"city": 11500, "resource": "gateway_code", "qty": 3},
        9: {"city": 11500, "resource": "gateway_code", "qty": 3},
        10: {"city": 11500, "resource": "gateway_code", "qty": 3},
    },
    "gram_bank": {
        2: {"city": 11340, "resource": "neuro_core", "qty": 3},
        3: {"city": 11340, "resource": "neuro_core", "qty": 3},
        4: {"city": 11340, "resource": "neuro_core", "qty": 3},
        5: {"city": 11340, "resource": "neuro_core", "qty": 3},
        6: {"city": 11340, "resource": "neuro_core", "qty": 3},
        7: {"city": 11340, "resource": "neuro_core", "qty": 3},
        8: {"city": 11340, "resource": "neuro_core", "qty": 3},
        9: {"city": 11340, "resource": "neuro_core", "qty": 3},
        10: {"city": 11340, "resource": "neuro_core", "qty": 3},
    },
    "dex": {
        2: {"city": 9500, "resource": "gold_bill", "qty": 3},
        3: {"city": 9500, "resource": "gold_bill", "qty": 3},
        4: {"city": 9500, "resource": "gold_bill", "qty": 3},
        5: {"city": 9500, "resource": "gold_bill", "qty": 3},
        6: {"city": 9500, "resource": "gold_bill", "qty": 3},
        7: {"city": 9500, "resource": "gold_bill", "qty": 3},
        8: {"city": 9500, "resource": "gold_bill", "qty": 3},
        9: {"city": 9500, "resource": "gold_bill", "qty": 3},
        10: {"city": 9500, "resource": "gold_bill", "qty": 3},
    },
    "casino": {
        2: {"city": 12300, "resource": "license_token", "qty": 3},
        3: {"city": 12300, "resource": "license_token", "qty": 3},
        4: {"city": 12300, "resource": "license_token", "qty": 3},
        5: {"city": 12300, "resource": "license_token", "qty": 3},
        6: {"city": 12300, "resource": "license_token", "qty": 3},
        7: {"city": 12300, "resource": "license_token", "qty": 3},
        8: {"city": 12300, "resource": "license_token", "qty": 3},
        9: {"city": 12300, "resource": "license_token", "qty": 3},
        10: {"city": 12300, "resource": "license_token", "qty": 3},
    },
    "arena": {
        2: {"city": 12950, "resource": "luck_chip", "qty": 3},
        3: {"city": 12950, "resource": "luck_chip", "qty": 3},
        4: {"city": 12950, "resource": "luck_chip", "qty": 3},
        5: {"city": 12950, "resource": "luck_chip", "qty": 3},
        6: {"city": 12950, "resource": "luck_chip", "qty": 3},
        7: {"city": 12950, "resource": "luck_chip", "qty": 3},
        8: {"city": 12950, "resource": "luck_chip", "qty": 3},
        9: {"city": 12950, "resource": "luck_chip", "qty": 3},
        10: {"city": 12950, "resource": "luck_chip", "qty": 3},
    },
    "incubator": {
        2: {"city": 11500, "resource": "war_protocol", "qty": 3},
        3: {"city": 11500, "resource": "war_protocol", "qty": 3},
        4: {"city": 11500, "resource": "war_protocol", "qty": 3},
        5: {"city": 11500, "resource": "war_protocol", "qty": 3},
        6: {"city": 11500, "resource": "war_protocol", "qty": 3},
        7: {"city": 11500, "resource": "war_protocol", "qty": 3},
        8: {"city": 11500, "resource": "war_protocol", "qty": 3},
        9: {"city": 11500, "resource": "war_protocol", "qty": 3},
        10: {"city": 11500, "resource": "war_protocol", "qty": 3},
    },
    "bridge": {
        2: {"city": 9470, "resource": "bio_module", "qty": 3},
        3: {"city": 9470, "resource": "bio_module", "qty": 3},
        4: {"city": 9470, "resource": "bio_module", "qty": 3},
        5: {"city": 9470, "resource": "bio_module", "qty": 3},
        6: {"city": 9470, "resource": "bio_module", "qty": 3},
        7: {"city": 9470, "resource": "bio_module", "qty": 3},
        8: {"city": 9470, "resource": "bio_module", "qty": 3},
        9: {"city": 9470, "resource": "bio_module", "qty": 3},
        10: {"city": 9470, "resource": "bio_module", "qty": 3},
    },
}


# ── Durability settings per business type, editable in the admin («Бизнесы») ──
# shifts_per_100: how many 8-hour shifts wear 100% durability (default 10 = 30%/day of work)
# repair_cost_per_pct_city: $CITY for 1% of repair (default by tier: 1 / 5 / 20)
DEFAULT_SHIFTS_PER_100 = 10.0
DEFAULT_REPAIR_COST_PER_PCT = {1: 1.0, 2: 5.0, 3: 20.0}
DURABILITY_OVERRIDES: dict = {}          # business_type -> {"shifts_per_100": float, "repair_cost_per_pct_city": float}


def apply_durability_override(business_type: str, shifts_per_100=None, repair_cost_per_pct_city=None,
                              repair_cost_by_level=None, shifts_by_level=None) -> None:
    """repair_cost_by_level: {"1": 0.5, …, "10": 3} — $CITY per 1% for each business level (empty level = the
    type's value / tier default).
    shifts_by_level: {"1": 10, …, "10": 14} — how many 8-hour shifts wear 100% durability at each level (empty level =
    the type's value / DEFAULT_SHIFTS_PER_100)."""
    t = BUSINESS_KEY_MAP.get(business_type, business_type) if "BUSINESS_KEY_MAP" in globals() else business_type
    cur = dict(DURABILITY_OVERRIDES.get(t) or {})
    for k, v in (("shifts_per_100", shifts_per_100), ("repair_cost_per_pct_city", repair_cost_per_pct_city)):
        if v is None or v == "":
            cur.pop(k, None)
        else:
            cur[k] = float(v)
    if repair_cost_by_level is not None:
        lv = {str(k): float(v) for k, v in (repair_cost_by_level or {}).items() if v not in (None, "") and 1 <= int(k) <= 10}
        if lv:
            cur["repair_cost_by_level"] = lv
        else:
            cur.pop("repair_cost_by_level", None)
    if shifts_by_level is not None:
        sl = {str(k): float(v) for k, v in (shifts_by_level or {}).items()
              if v not in (None, "") and 1 <= int(k) <= 10 and float(v) > 0}
        if sl:
            cur["shifts_by_level"] = sl
        else:
            cur.pop("shifts_by_level", None)
    if cur:
        DURABILITY_OVERRIDES[t] = cur
    else:
        DURABILITY_OVERRIDES.pop(t, None)


def _dur(business_type: str) -> dict:
    t = BUSINESS_KEY_MAP.get(business_type, business_type) if "BUSINESS_KEY_MAP" in globals() else business_type
    return DURABILITY_OVERRIDES.get(t) or {}


def repair_cost_per_pct_city(business_type: str, tier: int = None, level: int = None) -> float:
    """$CITY for 1% of repair: the admin's value for this LEVEL, else for the type, else the tier default."""
    if level is not None:
        try:
            lv = (_dur(business_type).get("repair_cost_by_level") or {}).get(str(max(1, min(10, int(level)))))
        except (TypeError, ValueError):
            lv = None
        if lv is not None:
            return float(lv)
    v = _dur(business_type).get("repair_cost_per_pct_city")
    if v is not None:
        return float(v)
    if tier is None:
        tier = (BUSINESSES.get(BUSINESS_KEY_MAP.get(business_type, business_type) if "BUSINESS_KEY_MAP" in globals() else business_type) or {}).get("tier", 1)
    return DEFAULT_REPAIR_COST_PER_PCT.get(int(tier or 1), 1.0)


def shifts_per_100_for(business_type: str, level: int = None, default=DEFAULT_SHIFTS_PER_100):
    """Shifts that wear 100% durability: the admin's value for this LEVEL, else for the type, else `default`.
    Level 0 uses the level-1 value."""
    d = _dur(business_type)
    if level is not None:
        try:
            lv = (d.get("shifts_by_level") or {}).get(str(max(1, min(10, int(level or 1)))))
        except (TypeError, ValueError):
            lv = None
        if lv:
            return float(lv)
    v = d.get("shifts_per_100")
    return float(v) if v else default


def get_daily_wear(business_type: str, level: int) -> float:
    """Get daily wear percentage (as decimal, e.g. 0.30 = 30%)
    Flat rate for ALL tiers & states (spec):
      Active business (any эшелон): 30% в сутки
      (idle / storage-full multipliers are applied on top by the tick)
    """
    sh = shifts_per_100_for(business_type, level, default=None)
    if sh and float(sh) > 0:
        return 3.0 / float(sh)        # a day of work = 3 shifts; 100% (1.0) wears in `sh` shifts
    config = BUSINESSES.get(business_type)
    if not config:
        return 0.30  # default rate for unknown/legacy types
    tier = config.get("tier", 1)

    tier_wear = {1: 0.30, 2: 0.30, 3: 0.30}
    return tier_wear.get(tier, 0.30)


# Below this durability every further percent of repair costs ×2 (the business also gives only 80 %
# of its output there — smart_notify.DURABILITY_PENALTY). Example, 1 $CITY per 1 %: from 50 % → 50 $CITY;
# from 46 % → 50 × 1 + 4 × 2 = 58 $CITY.
REPAIR_DOUBLE_BELOW = 50.0
REPAIR_DOUBLE_FACTOR = 2.0


def repair_cost_breakdown(cost_per_pct: float, durability: float) -> dict:
    """Full repair from `durability` to 100 %: the part above 50 % at the normal price, the part below at ×2."""
    try:
        d = max(0.0, min(100.0, float(durability)))
    except (TypeError, ValueError):
        d = 100.0
    missing = 100.0 - d
    double_pct = max(0.0, REPAIR_DOUBLE_BELOW - d)
    base_pct = missing - double_pct
    per = float(cost_per_pct or 0)
    cost = per * base_pct + per * REPAIR_DOUBLE_FACTOR * double_pct
    return {"cost": cost, "missing_pct": missing, "base_pct": base_pct, "double_pct": double_pct,
            "double_factor": REPAIR_DOUBLE_FACTOR, "double_below": REPAIR_DOUBLE_BELOW}


def calculate_repair_cost(business_type: str, level: int, missing_durability: float) -> dict:
    """Repair cost in $CITY (as TON) for ``missing_durability`` (0-100) percent.

    ТЗ M10: a repair is paid in $CITY only — repair kits are an ordinary resource and are never
    taken by a repair, so this function does not declare them.
    """
    config = BUSINESSES.get(business_type)
    if not config:
        return {"ton": 0}
    tier = config.get("tier", 1)
    # the same price the real repair charges: $CITY per 1% (admin value or tier default)
    ton_cost = repair_cost_breakdown(repair_cost_per_pct_city(business_type, tier, level),
                                     100.0 - float(missing_durability or 0))["cost"] / 1000.0
    return {"ton": round(ton_cost, 4)}


# Mapping from CITY_BUSINESSES keys to BUSINESS_LEVELS keys
BUSINESS_KEY_MAP = {
    "cold_storage": "hydro_cooling",
    "chip_factory": "chips_factory",
    "logistics": "logistics_hub",
    "repair_zone": "repair_shop",
}

def get_storage_capacity(business_type: str, level: int) -> int:
    """Get storage capacity from spreadsheet data, fallback to production * 3"""
    mapped_type = BUSINESS_KEY_MAP.get(business_type, business_type)
    levels = BUSINESS_LEVELS.get(mapped_type, {})
    storage = levels.get("storage", {})
    if storage:
        return storage.get(level, storage.get(1, 0))
    production = get_production(mapped_type, level)
    return int(production * WAREHOUSE_CONFIG["base_capacity_multiplier"])


def get_expansion_slot_capacity(business_type: str, level: int, slot_number: int) -> int:
    """Get extra capacity from expansion slot"""
    slot_config = WAREHOUSE_CONFIG["expansion_slots"].get(slot_number)
    if not slot_config:
        return 0
    if level < slot_config["unlock_level"]:
        return 0
    
    production = get_production(business_type, level)
    return int(production * slot_config["capacity_days"])


def get_patron_bonus(patron_type: str, patron_level: int, bonus_type: str) -> float:
    """Calculate patron bonus multiplier"""
    patron_config = PATRON_BONUSES.get(patron_type)
    if not patron_config or patron_config["type"] != bonus_type:
        return 1.0
    
    min_mult, max_mult = patron_config["multiplier_range"]
    progress = (patron_level - 1) / 9.0
    
    if bonus_type in ["upgrade", "transfer"]:
        return max_mult + (min_mult - max_mult) * (1 - progress)
    else:
        return min_mult + (max_mult - min_mult) * progress


def check_resource_requirements(business_type: str, level: int, available_resources: dict) -> dict:
    """
    Check if business has enough resources to operate for one tick.
    Returns dict with status and missing resources.
    """
    breakdown = get_consumption_breakdown(business_type, level)
    if not breakdown:
        return {"can_operate": True, "missing": [], "reason": None}
    
    missing = []
    for resource, required in breakdown.items():
        available = available_resources.get(resource, 0)
        if available < required:
            missing.append({
                "resource": resource,
                "required": required,
                "available": available,
                "deficit": required - available,
            })
    
    return {
        "can_operate": len(missing) == 0,
        "missing": missing,
        "reason": "missing_resources" if missing else None,
    }


def get_business_full_stats(business_type: str, level: int = 1, durability: float = 100.0) -> dict:
    """
    Get complete stats for a business at a specific level.
    """
    config = BUSINESSES.get(business_type)
    if not config:
        return None
    
    tier = config.get("tier", 1)
    tax_rate = TIER_TAXES.get(tier, 0.15)
    
    raw_production = get_production(business_type, level)
    effective_production = calculate_effective_production(business_type, level, durability)
    total_consumption = get_consumption(business_type, level)
    consumption_breakdown = get_consumption_breakdown(business_type, level)
    
    # ТЗ M10: no daily maintenance is charged by the economic tick, so none is published
    # (MAINTENANCE_COSTS stays only as a reference table of the old design).
    maintenance = 0.0
    storage = get_storage_capacity(business_type, level)
    
    # Upgrade cost
    upgrade_cost = calculate_upgrade_cost(business_type, level) if level < 10 else None
    
    return {
        "business_type": business_type,
        "name": config.get("name", {}),
        "tier": tier,
        "level": level,
        "max_level": 10,
        "icon": config.get("icon", "🏢"),
        "produces": config.get("produces"),
        "production": {
            "raw": raw_production,
            "effective": round(effective_production, 2),
            "durability_modifier": round(durability / 100.0, 2),
        },
        "consumption": {
            "total": total_consumption,
            "breakdown": consumption_breakdown,
        },
        "net_output": round(effective_production - total_consumption * (durability / 100.0), 2),
        "taxes": {
            "income_tax_rate": tax_rate,
            "turnover_tax_rate": TURNOVER_TAX_RATE,
        },
        "costs": {
            "maintenance_daily_ton": maintenance,
            "upgrade": upgrade_cost,
        },
        "storage_capacity": storage,
        "durability": durability,
        "daily_wear": get_daily_wear(business_type, level),
        "description": config.get("description", {}),
    }


def get_all_businesses_summary() -> dict:
    """Get summary of all 21 businesses at all 10 levels."""
    result = {}
    for biz_type in BUSINESSES.keys():
        result[biz_type] = {}
        for level in range(1, 11):
            result[biz_type][level] = get_business_full_stats(biz_type, level)
    return result

# ==================== TIER 3 PATRON BUFFS ====================
TIER3_BUFFS = {
    "repair_discount": {
        "id": "repair_discount",
        "name": "Ремонтный допуск",
        "description": "Стоимость починки здания снижена на 25%.",
        "icon": "🔧",
        "effect": {"type": "repair_cost_multiplier", "value": 0.75},
    },
    "deep_storage": {
        "id": "deep_storage",
        "name": "Глубокие закрома",
        "description": "+10% к объему общего склада.",
        "icon": "📦",
        "effect": {"type": "storage_multiplier", "value": 1.10},
    },
    "stakhanovets": {
        "id": "stakhanovets",
        "name": "Стахановец",
        "description": "+7% к объему выпуска при том же потреблении.",
        "icon": "⚒️",
        "effect": {"type": "production_multiplier", "value": 1.07},
    },
    "lean_production": {
        "id": "lean_production",
        "name": "Бережливое производство",
        "description": "Потребление сырья снижено на 5%.",
        "icon": "🌿",
        "effect": {"type": "consumption_multiplier", "value": 0.95},
    },
    "second_chance": {
        "id": "second_chance",
        "name": "Второй шанс",
        "description": "2% шанс, что здание отработает цикл, не потратив сырьё.",
        "icon": "🎲",
        "effect": {"type": "free_cycle_chance", "value": 0.02},
    },
    "offshore_zone": {
        "id": "offshore_zone",
        "name": "Оффшорная зона",
        "description": "−1.5% к торговой комиссии при продаже.",
        "icon": "🏝️",
        # Additive reduction in percentage points: 15% -> 13.5% (not 15% × 0.985).
        "effect": {"type": "trade_tax_reduction", "value": 0.015},
    },
    "trade_attache": {
        "id": "trade_attache",
        "name": "Торговый атташе",
        "description": "Увеличивает лимит активных торговых слотов на +1.",
        "icon": "📊",
        "effect": {"type": "trade_slots_bonus", "value": 1},
    },
    "sensor_control": {
        "id": "sensor_control",
        "name": "Сенсорный контроль",
        "description": "+3% к шансу на критическое производство (x2 выпуск).",
        "icon": "🎯",
        "effect": {"type": "crit_chance_bonus", "value": 0.03},
    },
    "tax_break": {
        "id": "tax_break",
        "name": "Налоговая льгота",
        "description": "-17% комиссии на вывод средств.",
        "icon": "💎",
        "effect": {"type": "withdrawal_fee_multiplier", "value": 0.83},
    },
}


# ==================== ADMIN: EDITABLE PRODUCTION / CONSUMPTION ====================
# The admin panel lets moderators view & edit how much each business type
# produces / consumes PER LEVEL (1..10). Everything below reads from and writes
# to the SAME BUSINESS_LEVELS / BUSINESSES source the live businesses use, so a
# saved change instantly applies to EVERY business of that type.

def _resource_meta(rid):
    cfg = RESOURCE_TYPES.get(rid, {}) if rid else {}
    return {
        "id": rid,
        "name_ru": cfg.get("name_ru", rid),
        "name_en": cfg.get("name_en", rid),
        "icon": cfg.get("icon", ""),
        "tier": cfg.get("tier"),
    }


def get_business_config_entry(business_type: str):
    """Admin editor view for ONE business type: produced resource + per-level
    production, and consumed resources + per-level consumption."""
    mapped = BUSINESS_KEY_MAP.get(business_type, business_type)
    cfg = BUSINESS_LEVELS.get(mapped)
    if not cfg:
        return None
    biz = BUSINESSES.get(mapped, {})
    produced = biz.get("produces")
    prod = cfg.get("production", {}) or {}
    cons = cfg.get("consumption", {}) or {}
    stor = cfg.get("storage", {}) or {}
    upg = UPGRADE_COSTS_TABLE.get(mapped, {}) or {}

    # Union of consumed resource ids across all levels (stable order).
    consumed_ids = []
    for lvl in range(1, 11):
        lvl_cons = cons.get(lvl, cons.get(str(lvl), {})) or {}
        if isinstance(lvl_cons, dict):
            for r in lvl_cons.keys():
                if r not in consumed_ids:
                    consumed_ids.append(r)

    levels = []
    for lvl in range(1, 11):
        p = prod.get(lvl, prod.get(str(lvl), 0))
        c = cons.get(lvl, cons.get(str(lvl), {})) or {}
        s = stor.get(lvl, stor.get(str(lvl), 0))
        if not isinstance(c, dict):
            c = {}
        # Upgrade cost is the price to reach THIS level (from lvl-1); levels 2..10.
        u = upg.get(lvl, upg.get(str(lvl)))
        upgrade = None
        if isinstance(u, dict):
            upgrade = {
                "city": int(u.get("city", 0) or 0),
                "resource": u.get("resource"),
                "resource_meta": _resource_meta(u.get("resource")) if u.get("resource") else None,
                "qty": int(u.get("qty", 0) or 0),
            }
        levels.append({
            "level": lvl,
            "production": int(p or 0),
            "storage": int(s or 0),
            "consumption": {rid: int(c.get(rid, 0) or 0) for rid in consumed_ids},
            "upgrade": upgrade,
        })

    return {
        "business_type": mapped,
        "name": biz.get("name", {}),
        "tier": biz.get("tier"),
        "icon": biz.get("icon", ""),
        "produced_resource": _resource_meta(produced) if produced else None,
        "consumed_resources": [_resource_meta(r) for r in consumed_ids],
        "levels": levels,
        # durability settings (admin «Бизнесы»): current values + defaults
        "durability": {
            "shifts_per_100": _dur(mapped).get("shifts_per_100"),
            "repair_cost_per_pct_city": _dur(mapped).get("repair_cost_per_pct_city"),
            "repair_cost_by_level": _dur(mapped).get("repair_cost_by_level") or {},
            "shifts_by_level": _dur(mapped).get("shifts_by_level") or {},
            "default_shifts_per_100": DEFAULT_SHIFTS_PER_100,
            "default_repair_cost_per_pct_city": DEFAULT_REPAIR_COST_PER_PCT.get(int(biz.get("tier", 1) or 1), 1.0),
        },
    }


def get_business_config_matrix():
    """All editable business types (ordered by tier then key)."""
    out = []
    for btype in BUSINESS_LEVELS.keys():
        entry = get_business_config_entry(btype)
        if entry:
            out.append(entry)
    out.sort(key=lambda e: (e.get("tier") or 0, e.get("business_type") or ""))
    return out


def upgrade_spans(business_type):
    """The upgrade material of a business by level ranges: [(resource, first level, last level), …] —
    consecutive levels that need the same resource are merged (chips_factory: neurocode 2–3, neuro_core 4–10)."""
    spans = []
    for level, step in sorted((UPGRADE_COSTS_TABLE.get(business_type) or {}).items()):
        res = (step or {}).get("resource")
        if not res:
            continue
        if spans and spans[-1][0] == res and spans[-1][2] == level - 1:
            spans[-1][2] = level
        else:
            spans.append([res, level, level])
    return [tuple(x) for x in spans]


def levels_label(first, last):
    return f"{first}–{last}" if first != last else str(first)


def _positive_units(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError("invalid_recipe_quantity")
    try:
        units = float(value)
    except (ValueError, OverflowError) as exc:
        raise ValueError("invalid_recipe_quantity") from exc
    if not units.is_integer() or not 1 <= units <= 1_000_000_000:
        raise ValueError("invalid_recipe_quantity")
    return int(units)


def validate_recipe(key, table):
    if BUSINESSES[key].get("produces") not in RESOURCE_TYPES:
        raise ValueError("unknown_output")
    for field in ("production", "storage", "consumption"):
        if set(table[field]) != set(range(1, 11)):
            raise ValueError(f"incomplete_{field}:{key}")
    for level in range(1, 11):
        _positive_units(table["production"][level])
        _positive_units(table["storage"][level])
        inputs = table["consumption"][level]
        if not isinstance(inputs, dict) or not inputs or set(inputs) - RESOURCE_TYPES.keys():
            raise ValueError(f"invalid_recipe:{key}:{level}")
        for amount in inputs.values():
            _positive_units(amount)


def _refresh_recipe(key):
    # Legacy clients displaying consumes now get exact L1 units per day.
    BUSINESSES[key]["consumes"] = get_consumption_breakdown(key, 1)
    BUSINESSES[key]["base_production"] = get_production(key, 1)


def apply_config_override(business_type: str, production=None, consumption=None, storage=None, upgrade=None) -> bool:
    """Validate all recipe changes on a private copy before replacing the table."""
    mapped = BUSINESS_KEY_MAP.get(business_type, business_type)
    if mapped not in BUSINESS_LEVELS:
        return False
    cfg = merge_recipe(mapped, BUSINESS_LEVELS[mapped], production, consumption, storage, upgrade)
    BUSINESS_LEVELS[mapped] = cfg
    _refresh_recipe(mapped)
    if upgrade:
        tbl = UPGRADE_COSTS_TABLE.setdefault(mapped, {})
        for lvl, data in upgrade.items():
            if not isinstance(data, dict):
                continue
            try:
                ilvl = int(lvl)
            except (TypeError, ValueError):
                continue
            if ilvl < 2 or ilvl > 10:
                continue  # upgrade cost only exists for reaching levels 2..10
            entry = tbl.get(ilvl)
            if not isinstance(entry, dict):
                entry = {}
            if "city" in data:
                try:
                    entry["city"] = int(round(float(data["city"])))
                except (TypeError, ValueError):
                    pass
            if "qty" in data:
                try:
                    entry["qty"] = int(round(float(data["qty"])))
                except (TypeError, ValueError):
                    pass
            if data.get("resource"):
                entry["resource"] = data["resource"]
            tbl[ilvl] = entry
    return True


for _type, _table in BUSINESS_LEVELS.items():
    validate_recipe(_type, _table)
    _refresh_recipe(_type)


def merge_recipe(mapped, original, production=None, consumption=None, storage=None, upgrade=None):
    from copy import deepcopy
    cfg = deepcopy(original)
    for field, update in (("production", production), ("storage", storage), ("consumption", consumption)):
        if update is None:
            continue
        if not isinstance(update, dict):
            raise ValueError("invalid_recipe_payload")
        for raw, value in update.items():
            level = _positive_units(raw)
            if level > 10:
                raise ValueError("invalid_recipe_level")
            if field == "consumption":
                if not isinstance(value, dict) or not value or set(value) - RESOURCE_TYPES.keys():
                    raise ValueError("invalid_recipe_inputs")
                # Old full snapshots still using chips/VR need explicit migration.
                # Never silently append the old material as a third input.
                if set(value) - cfg[field][level].keys():
                    raise ValueError(f"review_recipe_inputs:{mapped}:{level}")
                cfg[field][level].update({rid: _positive_units(q) for rid, q in value.items()})
            else:
                cfg[field][level] = _positive_units(value)
    validate_recipe(mapped, cfg)
    if upgrade and not isinstance(upgrade, dict):
        raise ValueError("invalid_upgrade_payload")
    return cfg
