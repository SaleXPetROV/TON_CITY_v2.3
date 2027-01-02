"""The sale tax by tier — one rule for every channel that sells goods between players.

`tax_settings` is the admin document (admin_settings {type: "tax_settings"}). Without it every tier pays 10 %;
with it, the tier's own key (small / medium / large_business_tax), 15 / 23 / 30 % when a key is missing.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

_KEYS = {1: ("small_business_tax", 15), 2: ("medium_business_tax", 23), 3: ("large_business_tax", 30)}


def sale_tax_rate(tax_settings: Optional[Dict[str, Any]], tier: int) -> float:
    if not tax_settings:
        return 0.10
    key, default = _KEYS.get(tier, ("land_business_sale_tax", 10))
    return tax_settings.get(key, default) / 100


async def resource_sale_tax_rate(db, resource: str, *, session=None) -> float:
    """The tax of selling `resource` (by the resource's tier), read from the admin settings."""
    from business_config import RESOURCE_TYPES
    doc = await db.admin_settings.find_one({"type": "tax_settings"}, {"_id": 0}, session=session)
    return sale_tax_rate(doc, (RESOURCE_TYPES.get(resource) or {}).get("tier", 1))


async def seller_fee_rate(db, seller_id: str, base_rate: float) -> float:
    """`base_rate` after the seller's buffs, as on the market (api.marketplace._settle_market_purchase):
    Оффшорная зона and other `trade_tax_reduction` buffs take percentage points off, then
    Лицензия оптовика (`trade_fee_multiplier`) multiplies what is left."""
    from api import my_businesses
    buffs = await my_businesses.get_user_active_buffs_all(seller_id, _db=db)
    reduction = my_businesses._buff_value_for(buffs, "trade_tax_reduction", 0.0)
    mult = my_businesses._buff_value_for(buffs, "trade_fee_multiplier", 1.0)
    return min(1.0, max(0.0, base_rate - reduction) * mult)
