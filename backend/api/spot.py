"""What the resource exchange (spot_market.py) needs from the rest of the API."""
from typing import Optional

import spot_market
from core.helpers import resolve_owner_keys, owner_businesses_query, get_businesses_query
from api.access import get_current_user
from api.admin_buyout import _admin_buyout_apply_sale
from api.base import db, resolve_business_config
from api.business_sales import get_business_sale_tax_rate
from api.catalog import _insufficient_funds, _tat_live, debit_user_split
from api.marketplace import _get_buyer_free_warehouse, _settle_market_purchase, _system_level0_price_ton
from api.my_businesses import _buff_value_for, get_user_active_buffs_all
from api.resource_trade import NO_BUSINESS_LOT_CAP, ResourceListingRequest, _list_resource, cancel_listing


# ───────────── Торговля: спот-стакан ресурсов (spot_market.py) ─────────────
async def _spot_attribute_biz(user_id: str, resource: str) -> Optional[str]:
    """The seller's business that produces the resource (tax haven / referral rules read it), as /market/list-resource."""
    try:
        keys = await resolve_owner_keys(db, user_id)
        for b in await db.businesses.find(owner_businesses_query(keys), {"_id": 0, "id": 1, "business_type": 1}).to_list(100):
            if (resolve_business_config(b.get("business_type", "")) or {}).get("produces") == resource:
                return b["id"]
    except Exception:  # noqa: BLE001
        pass
    return None


async def _spot_tax_rate(user_id: str, tier: int) -> float:
    """The seller's real sale tax for a tier: the admin's rate minus «Оффшорная зона», times «Лицензия оптовика»."""
    tax_settings = await db.admin_settings.find_one({"type": "tax_settings"}, {"_id": 0})
    rate = await get_business_sale_tax_rate(tax_settings, tier)
    buffs = await get_user_active_buffs_all(user_id)
    eff = max(0.0, rate - _buff_value_for(buffs, "trade_tax_reduction", 0.0)) * _buff_value_for(buffs, "trade_fee_multiplier", 1.0)
    return round(eff, 4)
spot_market.init(
    db, settle=_settle_market_purchase, list_resource=_list_resource, listing_req=ResourceListingRequest,
    cancel_listing=cancel_listing, free_warehouse=_get_buyer_free_warehouse, tat_live=_tat_live,
    insufficient=_insufficient_funds, debit=lambda match, amount: debit_user_split(match, amount),
    businesses_query=get_businesses_query, owner_keys=lambda uid: resolve_owner_keys(db, uid),
    no_business_cap=NO_BUSINESS_LOT_CAP, attribute_biz=_spot_attribute_biz, tax_rate=_spot_tax_rate,
    system_price=_system_level0_price_ton, mm_apply_sale=_admin_buyout_apply_sale)

router = spot_market.create_router(get_current_user)   # /api/market/order, /book, /my-orders…
