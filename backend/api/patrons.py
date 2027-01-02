"""Patrons: the list, binding a partner, the patron of a business."""
from typing import Optional
from datetime import datetime, timezone

from fastapi import APIRouter, Header, Body, HTTPException, Depends

from core.auth_tokens import find_user_by_sub as _find_user_by_sub, decode_access_token as _decode_access_token
from business_config import BUSINESSES, PATRON_BONUSES, PATRONAGE_EFFECTS
from game_systems import PatronageSystem
from core.helpers import is_owner
from api.access import get_admin_user, get_current_user
from api.base import db
from api.catalog import get_user_identifiers
from api.models import User

api_router = APIRouter(prefix="/api")
admin_router = APIRouter(prefix="/api/admin")


@api_router.get("/patrons")
async def get_available_patrons(authorization: Optional[str] = Header(None)):
    """Get all available patron businesses (Tier 3) — excludes own T3 businesses for the requester."""
    from auth_handler import SECRET_KEY, ALGORITHM
    import jwt as _jwt
    from jwt import PyJWTError as _JWTError

    # Best-effort: identify caller to skip their own T3 patrons.
    caller_user = None
    if authorization and authorization.startswith("Bearer "):
        try:
            payload = _decode_access_token(authorization.split(" ", 1)[1], SECRET_KEY, ALGORITHM)
            sub = payload.get("sub")
            if sub:
                caller_user = await _find_user_by_sub(
                    db, sub, {"_id": 0, "id": 1, "email": 1, "username": 1, "wallet_address": 1})
        except _JWTError:
            caller_user = None

    caller_owner_keys = set()
    if caller_user:
        for k in ("id", "email", "username", "wallet_address"):
            v = caller_user.get(k)
            if v:
                caller_owner_keys.add(v)

    patrons = await db.businesses.find(
        {"business_type": {"$in": ["validator", "gram_bank", "dex", "casino", "arena", "incubator", "bridge"]}},
        {"_id": 0}
    ).to_list(100)

    from business_config import TIER3_BUFFS as _T3_BUFFS_LOCAL

    from core.helpers import find_owners
    owners = await find_owners(db, [p.get("owner") for p in patrons], {"username": 1, "display_name": 1, "email": 1})

    result = []
    for p in patrons:
        # Skip own T3 businesses — you can't be your own patron
        if p.get("owner") in caller_owner_keys:
            continue

        config = BUSINESSES.get(p.get("business_type"), {})
        patron_type = config.get("patron_type")
        bonus_info = PATRON_BONUSES.get(patron_type, {})

        owner = owners.get(p.get("owner"))

        # Currently selected buff metadata (the one this patron grants by default to its vassals)
        pb_id = p.get("patron_buff")
        patron_buff = None
        if pb_id and pb_id in _T3_BUFFS_LOCAL:
            buff_def = _T3_BUFFS_LOCAL[pb_id]
            patron_buff = {
                "id": buff_def.get("id"),
                "name": buff_def.get("name"),
                "icon": buff_def.get("icon"),
                "description": buff_def.get("description"),
                "effect": buff_def.get("effect"),
            }

        result.append({
            "id": p["id"],
            "type": p["business_type"],
            "patron_type": patron_type,
            "level": p.get("level", 1),
            "durability": p.get("durability", 100),
            "owner": p.get("owner"),
            "owner_name": (owner.get("display_name") or owner.get("username") or owner.get("email")) if owner else "Unknown",
            "bonus_type": bonus_info.get("type"),
            "bonus_range": bonus_info.get("multiplier_range"),
            "current_bonus": PatronageSystem.get_patron_bonus_multiplier(patron_type, p.get("level", 1), bonus_info.get("type", "income")),
            "icon": config.get("icon"),
            "name": config.get("name"),
            "patron_buff": patron_buff,
            "on_sale": bool(p.get("on_sale")),
        })

    return {"patrons": result}

@api_router.post("/partner/bind")
async def partner_bind(payload: dict = Body(default={}), current_user: User = Depends(get_current_user)):
    """Bind an EXISTING (already registered) user to a partner if they opened the
    app via that partner's referral link AND are not yet bound to ANY partner.
    New users are bound automatically at registration; this covers users who were
    already in the project. Marked partner_is_new=False so they do NOT inflate the
    'new users' (Перешло по ссылке) metric. Returns the (possibly updated) binding."""
    ref = (payload.get("ref") or payload.get("ref_code") or payload.get("start_param") or "").strip()
    from routes.partner_programs import parse_ref_user_id, is_partner_referrer, check_partner_conditions
    ref = parse_ref_user_id(ref) if ref else None
    user = await db.users.find_one({"id": current_user.id}, {"_id": 0})
    bound = False
    if ref and user and not user.get("partner_ref_id") and str(ref) != str(current_user.id):
        program = await is_partner_referrer(db, ref)
        if program:
            await db.users.update_one({"id": current_user.id}, {"$set": {
                "partner_ref_id": str(ref),
                # Cutoff for partner-task progress = the moment they (re)joined
                # via the partner link, NOT their original registration date, so
                # land/spend earned BEFORE joining does not count.
                "partner_joined_at": datetime.now(timezone.utc).isoformat(),
                "partner_is_new": False,
                "partner_task_completed": bool(user.get("partner_task_completed", False)),
            }})
            bound = True
            try:
                await check_partner_conditions(db, current_user.id)
            except Exception:
                pass
    return {"ok": True, "bound": bound}


@api_router.post("/business/{business_id}/set-patron")
async def set_business_patron(business_id: str, patron_id: Optional[str] = None, current_user: User = Depends(get_current_user)):
    """Set or remove patron for a business"""
    business = await db.businesses.find_one({"id": business_id}, {"_id": 0})
    if not business:
        raise HTTPException(status_code=404, detail="Бизнес не найден")
    
    ui = await get_user_identifiers(current_user)
    if not ui["user"] or not is_owner(business, ui["ids"]):
        raise HTTPException(status_code=403, detail="Это не ваш бизнес")
    
    # Check cooldown
    can_change, days_remaining = PatronageSystem.can_change_patron(business.get("last_patron_change"))
    if not can_change:
        raise HTTPException(
            status_code=400, 
            detail=f"Смена патрона доступна через {days_remaining} дней"
        )
    
    # If removing patron
    if not patron_id:
        await db.businesses.update_one(
            {"id": business_id},
            {"$set": {
                "patron_id": None,
                "last_patron_change": datetime.now(timezone.utc).isoformat()
            }}
        )
        return {"status": "patron_removed"}
    
    # Verify patron exists and is valid
    patron = await db.businesses.find_one({"id": patron_id}, {"_id": 0})
    if not patron:
        raise HTTPException(status_code=404, detail="Патрон не найден")
    
    if not PatronageSystem.can_be_patron(patron.get("business_type")):
        raise HTTPException(status_code=400, detail="Этот бизнес не может быть патроном")
    
    # Cannot be own patron — check ALL identifiers (id, email, username, wallet_address)
    if patron.get("owner") in ui["ids"]:
        raise HTTPException(status_code=400, detail="Нельзя назначить свой собственный T3 бизнес патроном")
    
    await db.businesses.update_one(
        {"id": business_id},
        {"$set": {
            "patron_id": patron_id,
            "last_patron_change": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    patron_config = BUSINESSES.get(patron.get("business_type"), {})
    
    return {
        "status": "patron_set",
        "patron": {
            "id": patron_id,
            "type": patron.get("business_type"),
            "level": patron.get("level", 1),
            "owner": patron.get("owner"),
            "bonus_type": patron_config.get("patron_type")
        }
    }

@admin_router.get("/patronage-info")
async def admin_get_patronage_info(admin: User = Depends(get_admin_user)):
    """Get patronage system info"""
    return {"patronage_effects": PATRONAGE_EFFECTS}
