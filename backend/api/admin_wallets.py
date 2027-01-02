"""Admin: wallets of the project, deposits, where payments go."""
import os
import uuid
from typing import Optional
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from ton_integration import validate_ton_address
from contract_deployer import get_contract_deployer
from api.access import finance_admin, get_admin_user, get_current_admin_with_2fa, require_scope
from api.base import db, logger, to_raw, to_user_friendly
from api.models import User

admin_router = APIRouter(prefix="/api/admin")


# Tax Settings
class TaxSettings(BaseModel):
    small_business_tax: float = 5
    medium_business_tax: float = 8
    large_business_tax: float = 10
    land_business_sale_tax: float = 10

@admin_router.get("/settings/tax")
async def get_tax_settings(admin: User = Depends(get_admin_user)):
    """Get tax settings"""
    settings = await db.admin_settings.find_one({"type": "tax_settings"}, {"_id": 0})
    if not settings:
        return {
            "small_business_tax": 5,
            "medium_business_tax": 8,
            "large_business_tax": 10,
            "land_business_sale_tax": 10,
            "resource_market_tax": 13
        }
    return settings

@admin_router.post("/settings/tax")
async def save_tax_settings(data: TaxSettings, admin: User = Depends(get_admin_user)):
    """Save tax settings"""
    await db.admin_settings.update_one(
        {"type": "tax_settings"},
        {"$set": {
            "type": "tax_settings",
            "small_business_tax": data.small_business_tax,
            "medium_business_tax": data.medium_business_tax,
            "large_business_tax": data.large_business_tax,
            "land_business_sale_tax": data.land_business_sale_tax,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }},
        upsert=True
    )
    return {"status": "success"}

# Admin Wallets for deposits
class AdminWallet(BaseModel):
    address: str
    percentage: float = 100
    mnemonic: str = ""

# Distribution Contract Address
class DistributionContract(BaseModel):
    contract_address: str

@admin_router.get("/wallets")
async def get_admin_wallets(admin: User = Depends(get_admin_user)):
    """Get admin wallets for distribution"""
    wallets = await db.admin_wallets.find({}, {"_id": 0, "mnemonic": 0}).to_list(100)
    total_percent = sum(w.get("percentage", 0) for w in wallets)
    return {"wallets": wallets, "total_percent": total_percent, "max_wallets": 5}

@admin_router.post("/wallets")
async def add_admin_wallet(data: AdminWallet, admin: User = Depends(get_current_admin_with_2fa)):
    """Add admin wallet for distribution"""
    # Check max 5 wallets
    count = await db.admin_wallets.count_documents({})
    if count >= 5:
        raise HTTPException(status_code=400, detail="Максимум 5 кошельков для распределения")
    
    # Check total percent doesn't exceed 100
    wallets = await db.admin_wallets.find({}, {"_id": 0}).to_list(100)
    current_total = sum(w.get("percentage", 0) for w in wallets)
    if current_total + data.percentage > 100:
        raise HTTPException(status_code=400, detail=f"Общий процент превышает 100%. Доступно: {100 - current_total}%")
    
    wallet_id = str(uuid.uuid4())
    from mnemonic_crypto import encrypt_mnemonic
    wallet = {
        "id": wallet_id,
        "address": data.address,
        "percentage": data.percentage,
        "mnemonic": encrypt_mnemonic(data.mnemonic),
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.admin_wallets.insert_one(wallet)
    return {"wallet": {"id": wallet_id, "address": data.address, "percentage": data.percentage}}

@admin_router.put("/wallets/{wallet_id}")
async def update_admin_wallet(wallet_id: str, data: AdminWallet, admin: User = Depends(get_current_admin_with_2fa)):
    """Update admin wallet percentage"""
    wallet = await db.admin_wallets.find_one({"id": wallet_id}, {"_id": 0})
    if not wallet:
        raise HTTPException(status_code=404, detail="Кошелёк не найден")
    
    # Calculate new total excluding this wallet
    wallets = await db.admin_wallets.find({"id": {"$ne": wallet_id}}, {"_id": 0}).to_list(100)
    other_total = sum(w.get("percentage", 0) for w in wallets)
    
    if other_total + data.percentage > 100:
        raise HTTPException(status_code=400, detail=f"Общий процент превышает 100%. Доступно: {100 - other_total}%")
    
    await db.admin_wallets.update_one(
        {"id": wallet_id},
        {"$set": {"percentage": data.percentage, "address": data.address}}
    )
    return {"status": "updated"}

@admin_router.delete("/wallets/{wallet_id}")
async def delete_admin_wallet(wallet_id: str, admin: User = Depends(get_current_admin_with_2fa)):
    """Delete admin wallet"""
    await db.admin_wallets.delete_one({"id": wallet_id})
    return {"status": "deleted"}

# Distribution Contract Address
@admin_router.get("/distribution-contract")
async def get_distribution_contract(admin: User = Depends(get_admin_user)):
    """Get distribution smart contract address"""
    settings = await db.admin_settings.find_one({"type": "distribution_contract"}, {"_id": 0})
    if not settings:
        return {"contract_address": "", "configured": False}
    return {
        "contract_address": settings.get("contract_address", ""),
        "configured": bool(settings.get("contract_address"))
    }

@admin_router.post("/distribution-contract")
async def save_distribution_contract(data: DistributionContract, admin: User = Depends(get_admin_user)):
    """Save distribution smart contract address"""
    await db.admin_settings.update_one(
        {"type": "distribution_contract"},
        {"$set": {
            "type": "distribution_contract",
            "contract_address": data.contract_address,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }},
        upsert=True
    )
    return {"status": "success", "contract_address": data.contract_address}

@admin_router.get("/wallet-settings")
async def admin_get_wallet_settings(admin: User = Depends(get_admin_user)):
    """Get current wallet settings for admin panel"""
    from core.deposits import network_of, testnet_allowed
    settings = await db.game_settings.find_one({"type": "ton_wallet"}, {"_id": 0})
    if not settings:
        return {
            "network": "mainnet",
            "testnet_allowed": testnet_allowed(),
            "receiver_address": "",
            "receiver_address_display": "",
            "configured": False
        }
    raw = settings.get("receiver_address", "") or ""
    display = settings.get("receiver_address_display", raw)
    return {
        "network": network_of(settings),
        "testnet_allowed": testnet_allowed(),
        "receiver_address": raw,
        "receiver_address_display": display,
        "configured": bool(raw),
    }

@admin_router.post("/wallet-settings")
async def admin_update_wallet_settings(
    network: str,
    receiver_address: Optional[str] = None,
    admin: User = Depends(get_admin_user)
):
    """Update TON wallet settings"""
    if network not in ["testnet", "mainnet"]:
        raise HTTPException(status_code=400, detail="Network must be 'testnet' or 'mainnet'")
    from core.deposits import testnet_allowed
    if network == "testnet" and not testnet_allowed():
        raise HTTPException(status_code=400, detail="Testnet выключен на этом сервере: тестовые монеты бесплатны, "
                            "а баланс в игре настоящий. Для тестового стенда задайте TON_ALLOW_TESTNET=1")
    
    # Get current settings to preserve receiver_address if not provided
    current = await db.game_settings.find_one({"type": "ton_wallet"})
    
    raw_addr = ""
    display_addr = ""
    
    if receiver_address:
        if not validate_ton_address(receiver_address):
            raise HTTPException(status_code=400, detail="Invalid GRAM address")
        
        # Normalize: store canonical raw, compute display
        raw_addr = to_raw(receiver_address)
        display_addr = to_user_friendly(raw_addr) or receiver_address if raw_addr else ""
        
        if not raw_addr:
            raise HTTPException(status_code=400, detail="Failed to parse wallet address")
    elif current:
        # Keep existing address
        raw_addr = current.get("receiver_address", "")
        display_addr = current.get("receiver_address_display", "")
    
    await db.game_settings.update_one(
        {"type": "ton_wallet"},
        {
            "$set": {
                "network": network,
                "receiver_address": raw_addr,
                "receiver_address_display": display_addr,
                "updated_at": datetime.now(timezone.utc).isoformat()
            }
        },
        upsert=True
    )
    
    logger.info(f"✅ Wallet settings updated: {network}")
    
    return {
        "status": "success",
        "network": network,
        "receiver_address": display_addr,
        "receiver_address_raw": raw_addr
    }

@admin_router.get("/deposits")
async def admin_get_deposits(
    limit: int = 50,
    status: Optional[str] = None,
    admin: User = Depends(get_admin_user)
):
    """Get deposit history"""
    query = {}
    if status:
        query["status"] = status
    
    deposits = await db.deposits.find(query, {"_id": 0}).sort("created_at", -1).limit(limit).to_list(limit)
    
    # Get stats
    total_deposits = await db.admin_stats.find_one({"type": "treasury"}, {"_id": 0})
    
    return {
        "deposits": deposits,
        "total": len(deposits),
        "stats": total_deposits or {}
    }

@admin_router.post("/deposits/{tx_hash}/credit")
async def admin_manual_credit_deposit(tx_hash: str, body: dict, admin: User = Depends(finance_admin)):
    """Credit a payment that did not reach the balance. The chain is asked again; the amount and the player come from
    it, never from the request."""
    from core import deposits, adjustments
    from payment_monitor import TONPaymentMonitor
    settings = await TONPaymentMonitor(db).get_game_settings()
    h = deposits.canonical(tx_hash)
    known = (await db.chain_events.find_one({"network":settings["network"],"tx_hash":h})
             or await db.unmatched_deposits.find_one({"network":settings["network"],"tx_hash":h}) or {})
    if known.get("recipient") in [deposits.raw(a) for a in await deposits.receivers(db)]:
        settings["receiver_address"] = known["recipient"]
    event = await deposits.reopen_for_review(db, settings, h)
    try:
        return await adjustments.apply(db,admin.id,event["user_id"],
            {**body,"asset":"real","delta":event["nano"]/1e9},
            "manual_deposit_reconciliation",{"event":event["_id"],"hash":h})
    except Exception:
        await db.chain_events.update_one({"_id":event["_id"],"state":"confirmed"},{"$unset":{"by_admin":""}})
        raise


@admin_router.get("/deposits-check")
async def admin_deposits_check(admin: User = Depends(get_admin_user)):
    """Why a top-up may be missing: the state of the monitor and every payment that has not reached a balance."""
    from core import deposits
    await deposits.open_books(db)
    hello = await db.client.admin.command("hello")
    status = await db.system_status.find_one({"_id":"deposit_monitor"},{"_id":0}) or {}
    saved = await db.game_settings.find_one({"type":"ton_wallet"}) or {}
    shown = await deposits.deposit_address(db)
    stuck = await db.chain_events.find({"state":{"$in":["detected","confirming","confirmed","review"]}},
        {"_id":0,"tx_hash":1,"nano":1,"utime":1,"user_id":1,"sender":1,"state":1,"last_error":1,"by_admin":1}).sort("utime",-1).to_list(100)
    lost = await db.unmatched_deposits.find({"state":"open"},
        {"_id":0,"tx_hash":1,"nano":1,"utime":1,"sender":1,"live":1}).sort("utime",-1).to_list(100)
    names = {u["id"]:u.get("username") async for u in
             db.users.find({"id":{"$in":[e["user_id"] for e in stuck]}},{"id":1,"username":1})}
    items = []
    for e in stuck + lost:
        uid = e.get("user_id") or await deposits.owner_of(db, e["sender"])
        if uid and uid not in names:
            names[uid] = (await db.users.find_one({"id":uid},{"username":1}) or {}).get("username")
        items.append({"tx_hash":e["tx_hash"],"amount":e["nano"]/1e9,"utime":e["utime"],"user_id":uid,
                      "username":names.get(uid),"wallet":to_user_friendly(e["sender"]),
                      "before_update":await deposits.settled_before_update(db, e["utime"]),
                      "reason":"second_admin" if e.get("by_admin") else e.get("last_error") or ("waiting" if e.get("state") else
                                                       "sender_wallet_not_linked" if not uid else "admin_review")})
    return {"monitor":status, "network":deposits.network_of(saved), "saved_network":saved.get("network"),
            "shown_address":shown, "settings_address":saved.get("receiver_address") or "",
            "same_address":not saved.get("receiver_address") or not shown
                or deposits.raw(saved["receiver_address"])==deposits.raw(shown),
            "transactions":bool(hello.get("setName") or hello.get("msg")=="isdbgrid"),
            "api_key":bool(os.environ.get("TONCENTER_API_KEY")), "items":items}


@admin_router.post("/deposits-rescan")
async def admin_deposits_rescan(admin: User = Depends(finance_admin)):
    """Read up to 1000 past transactions again. Payments of linked wallets are credited, the rest go to the list."""
    from core import deposits
    from payment_monitor import TONPaymentMonitor
    await deposits.open_books(db)
    return await TONPaymentMonitor(db).check_incoming_transactions(rescan_pages=10)


@admin_router.get("/revenue-stats")
async def admin_get_revenue_stats(admin: User = Depends(get_admin_user)):
    """Get admin revenue statistics"""
    stats = await db.admin_stats.find_one({"type": "treasury"}, {"_id": 0})
    
    if not stats:
        # Return empty stats
        return {
            "plot_sales_income": 0,
            "total_plot_sales": 0,
            "building_sales_income": 0,
            "total_buildings_sold": 0,
            "withdrawal_fees": 0,
            "total_withdrawals": 0,
            "resource_sales_tax": 0,
            "resource_sales_count": 0,
            "total_deposits": 0,
            "deposits_count": 0
        }
    
    return {
        "plot_sales_income": stats.get("plot_sales_income", 0),
        "total_plot_sales": stats.get("total_plot_sales", 0),
        "building_sales_income": stats.get("building_sales_income", 0),
        "total_buildings_sold": stats.get("total_buildings_sold", 0),
        "withdrawal_fees": stats.get("withdrawal_fees", 0),
        "total_withdrawals": stats.get("total_withdrawals", 0),
        "resource_sales_tax": stats.get("resource_sales_tax", 0),
        "resource_sales_count": stats.get("resource_sales_count", 0),
        "total_deposits": stats.get("total_deposits", 0),
        "deposits_count": stats.get("deposits_count", 0)
    }


# ==================== ADMIN WALLET CONFIGURATION ====================

class SenderWalletConfig(BaseModel):
    mnemonic: str
    address: Optional[str] = None

class DepositWalletConfig(BaseModel):
    address: str
    name: Optional[str] = "Основной"

@admin_router.get("/settings/sender-wallet")
async def get_sender_wallet_config(admin: User = Depends(get_admin_user)):
    """Get sender wallet configuration (without mnemonic)"""
    wallet = await db.admin_settings.find_one({"type": "sender_wallet"}, {"_id": 0})
    if not wallet:
        return {"configured": False, "address": None}
    
    return {
        "configured": bool(wallet.get("mnemonic")),
        "address": wallet.get("address"),
        "updated_at": wallet.get("updated_at")
    }

@admin_router.post("/settings/sender-wallet")
async def set_sender_wallet_config(data: SenderWalletConfig, admin: User = Depends(require_scope("finance"))):
    """Configure sender wallet mnemonic for withdrawals"""
    # Validate mnemonic
    words = data.mnemonic.strip().split()
    if len(words) not in [12, 24]:
        raise HTTPException(status_code=400, detail="Мнемоника должна содержать 12 или 24 слова")
    
    # Try to derive address from mnemonic
    address = data.address
    if not address:
        try:
            from tonsdk.contract.wallet import WalletVersionEnum, Wallets
            mnemonics = data.mnemonic.strip().split()
            _, _, _, wallet = Wallets.from_mnemonics(mnemonics, WalletVersionEnum.v4r2, workchain=0)
            # Use mainnet UQ format: user_friendly=True, bounceable=True, testnet=False
            address = wallet.address.to_string(True, True, False)
        except Exception as e:
            logger.warning(f"Could not derive address from mnemonic: {e}")
    
    from mnemonic_crypto import encrypt_mnemonic
    await db.admin_settings.update_one(
        {"type": "sender_wallet"},
        {"$set": {
            "type": "sender_wallet",
            "mnemonic": encrypt_mnemonic(data.mnemonic.strip()),
            "address": address,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }},
        upsert=True
    )
    
    return {"status": "success", "address": address}

@admin_router.get("/settings/deposit-address")
async def get_deposit_address_config(admin: User = Depends(get_admin_user)):
    """Get deposit address configuration"""
    wallet = await db.admin_wallets.find_one({}, {"_id": 0, "mnemonic": 0})
    if not wallet:
        return {"configured": False, "address": None}
    
    return {
        "configured": True,
        "address": wallet.get("address"),
        "name": wallet.get("name", "Основной")
    }

@admin_router.post("/settings/deposit-address")
async def set_deposit_address_config(data: DepositWalletConfig, admin: User = Depends(get_current_admin_with_2fa)):
    """Configure main deposit address"""
    # Validate address format
    if not data.address or len(data.address) < 40:
        raise HTTPException(status_code=400, detail="Некорректный адрес кошелька")
    
    # Check if we already have wallets
    existing = await db.admin_wallets.find_one({}, {"_id": 0})
    
    if existing:
        # Update the first wallet
        await db.admin_wallets.update_one(
            {"id": existing.get("id")},
            {"$set": {
                "address": data.address,
                "name": data.name or "Основной",
                "updated_at": datetime.now(timezone.utc).isoformat()
            }}
        )
    else:
        # Create new wallet entry
        await db.admin_wallets.insert_one({
            "id": str(uuid.uuid4()),
            "address": data.address,
            "name": data.name or "Основной",
            "percentage": 100,
            "created_at": datetime.now(timezone.utc).isoformat()
        })
    
    return {"status": "success", "address": data.address}

@admin_router.get("/settings/withdrawal-wallet")
async def get_withdrawal_wallet_config(admin: User = Depends(get_admin_user)):
    """Get withdrawal wallet configuration (without mnemonic) with balance"""
    wallet = await db.admin_settings.find_one({"type": "withdrawal_wallet"}, {"_id": 0})
    if not wallet:
        return {"configured": False, "address": None, "balance": 0}
    
    address = wallet.get("address")
    balance = 0

    # Fetch balance via the SAME reliable endpoint the deployer-wallet card uses
    # (toncenter getAddressBalance). The previous getWalletInformation call was
    # heavier and got rate-limited (HTTP 429) without an API key, so the card
    # always showed 0.0000 TON even though the wallet was funded.
    if address:
        try:
            deployer = get_contract_deployer(db)
            network = wallet.get("network") or "mainnet"
            balance = await deployer.get_wallet_balance(address, network)
        except Exception as e:
            logger.warning(f"Could not fetch withdrawal wallet balance: {e}")

    return {
        "configured": bool(wallet.get("mnemonic")),
        "address": address,
        "balance": round(balance, 4),
        "updated_at": wallet.get("updated_at")
    }

@admin_router.post("/settings/withdrawal-wallet")
async def set_withdrawal_wallet_config(data: dict, admin: User = Depends(require_scope("finance"))):
    """Configure withdrawal wallet mnemonic for automatic withdrawals"""
    mnemonic = data.get("mnemonic", "").strip()
    if not mnemonic:
        raise HTTPException(status_code=400, detail="Мнемоника обязательна")
    
    words = mnemonic.split()
    if len(words) not in [12, 24]:
        raise HTTPException(status_code=400, detail="Мнемоника должна содержать 12 или 24 слова")
    
    # Try to derive address from mnemonic
    address = None
    try:
        from tonsdk.contract.wallet import WalletVersionEnum, Wallets
        mnemonics = mnemonic.split()
        _, _, _, wallet = Wallets.from_mnemonics(mnemonics, WalletVersionEnum.v4r2, workchain=0)
        # Use mainnet UQ format: user_friendly=True, bounceable=True, testnet=False
        address = wallet.address.to_string(True, True, False)
    except Exception as e:
        logger.warning(f"Could not derive address from mnemonic: {e}")
    
    from mnemonic_crypto import encrypt_mnemonic
    await db.admin_settings.update_one(
        {"type": "withdrawal_wallet"},
        {"$set": {
            "type": "withdrawal_wallet",
            "mnemonic": encrypt_mnemonic(mnemonic),
            "address": address,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }},
        upsert=True
    )
    
    return {"status": "success", "address": address}
