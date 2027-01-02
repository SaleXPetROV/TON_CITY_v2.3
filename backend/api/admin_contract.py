"""Admin: the distribution contract — deploying, its state, payloads to sign."""
from typing import Optional
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from contract_deployer import get_contract_deployer
from api.access import get_admin_user, get_current_admin_with_2fa, require_scope
from api.base import db, logger
from api.models import User

admin_router = APIRouter(prefix="/api/admin")


# ==================== CONTRACT DEPLOYER ====================

class DeployerWalletData(BaseModel):
    mnemonic: str
    network: str = "mainnet"

class AddContractWalletData(BaseModel):
    wallet_address: str
    percent: int

@admin_router.get("/contract-deployer")
async def get_contract_deployer_info(admin: User = Depends(get_admin_user)):
    """Get contract deployer wallet info"""
    deployer = get_contract_deployer(db)
    settings = await deployer.get_deployer_wallet()
    
    if not settings:
        return {"configured": False}
    
    address = settings.get("address", "")
    network = settings.get("network", "mainnet")
    
    # Get balance
    balance = 0.0
    if address:
        try:
            balance = await deployer.get_wallet_balance(address, network)
        except Exception:
            pass
    
    return {
        "configured": True,
        "address": address,
        "network": network,
        "balance": balance,
        "has_mnemonic": bool(settings.get("mnemonic"))
    }

@admin_router.post("/contract-deployer")
async def save_contract_deployer(data: DeployerWalletData, admin: User = Depends(get_current_admin_with_2fa)):
    """Save contract deployer wallet mnemonic"""
    deployer = get_contract_deployer(db)
    
    try:
        result = await deployer.save_deployer_wallet(data.mnemonic, data.network)
        return {"status": "success", **result}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

@admin_router.delete("/contract-deployer")
async def delete_contract_deployer(admin: User = Depends(get_current_admin_with_2fa)):
    """Delete contract deployer wallet configuration"""
    deployer = get_contract_deployer(db)
    result = await deployer.delete_deployer_wallet()
    return result

@admin_router.post("/contract-deployer/deploy")
async def deploy_distribution_contract(admin: User = Depends(require_scope("finance"))):
    """Deploy the FundDistributor smart contract"""
    deployer = get_contract_deployer(db)
    
    try:
        result = await deployer.deploy_contract()
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Deploy error: {e}")
        raise HTTPException(status_code=500, detail=f"Deploy failed: {str(e)}")

class SaveContractAddressData(BaseModel):
    contract_address: str

@admin_router.post("/contract-deployer/save-address")
async def save_deployed_contract_address(data: SaveContractAddressData, admin: User = Depends(get_admin_user)):
    """Save deployed contract address (after manual deploy)"""
    deployer = get_contract_deployer(db)
    
    try:
        result = await deployer.save_contract_address(data.contract_address)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

@admin_router.get("/contract-info")
async def get_contract_full_info(admin: User = Depends(get_admin_user)):
    """Get full distribution contract information"""
    deployer = get_contract_deployer(db)
    
    try:
        info = await deployer.get_contract_info()
        return info
    except Exception as e:
        logger.error(f"Error getting contract info: {e}")
        return {"configured": False, "error": str(e)}

@admin_router.post("/contract/add-wallet")
async def add_wallet_to_distribution_contract(data: AddContractWalletData, admin: User = Depends(get_admin_user)):
    """Add wallet to distribution contract on-chain"""
    deployer = get_contract_deployer(db)
    
    try:
        result = await deployer.add_wallet_to_contract(data.wallet_address, data.percent)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error adding wallet to contract: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@admin_router.post("/contract/add-wallet-onchain")
async def add_wallet_to_contract_onchain(data: AddContractWalletData, admin: User = Depends(get_admin_user)):
    """Add wallet to distribution contract ON-CHAIN via blockchain transaction"""
    deployer = get_contract_deployer(db)
    
    try:
        result = await deployer.add_wallet_onchain(data.wallet_address, data.percent)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Error adding wallet on-chain: {e}")
        raise HTTPException(status_code=500, detail=str(e))

class BuildPayloadsRequest(BaseModel):
    wallets: list

@admin_router.post("/contract/build-add-wallet-payloads")
async def build_add_wallet_payloads(data: BuildPayloadsRequest, admin: User = Depends(get_admin_user)):
    """Build AddWallet message payloads for TonConnect"""
    from tonsdk.boc import begin_cell
    from tonsdk.utils import Address
    import base64
    from contract_opcodes import get_opcode
    
    # Get opcode from contract_opcodes
    add_wallet_op = get_opcode("AddWallet")
    
    logger.info(f"Building AddWallet payloads with opcode: {hex(add_wallet_op)} ({add_wallet_op})")
    
    payloads = []
    for wallet_data in data.wallets:
        try:
            addr = Address(wallet_data["address"])
            percent = int(wallet_data["percent"])
            
            # Build AddWallet message cell
            # Tact format: op (32 bits) + address + percent (8 bits)
            cell = begin_cell()
            cell.store_uint(add_wallet_op, 32)  # op code from compiled contract
            cell.store_address(addr)             # address
            cell.store_uint(percent, 8)          # percent as uint8
            cell = cell.end_cell()
            
            # Convert to base64 BOC
            boc_bytes = cell.to_boc()
            payload_b64 = base64.b64encode(boc_bytes).decode()
            
            logger.info(f"Built payload for {wallet_data['address'][:20]}..., percent={percent}, opcode={hex(add_wallet_op)}")
            
            payloads.append({
                "address": wallet_data["address"],
                "percent": percent,
                "payload": payload_b64,
                "opcode": hex(add_wallet_op)
            })
        except Exception as e:
            logger.error(f"Error building payload for {wallet_data}: {e}")
            raise HTTPException(status_code=400, detail=f"Invalid wallet address: {wallet_data.get('address')}")
    
    return {"payloads": payloads, "opcode_used": hex(add_wallet_op)}

# Build single AddWallet payload
class SingleWalletRequest(BaseModel):
    address: str
    percent: int

@admin_router.post("/contract/build-add-wallet-payload")
async def build_single_add_wallet_payload(data: SingleWalletRequest, admin: User = Depends(get_admin_user)):
    """Build single AddWallet message payload"""
    from tonsdk.boc import begin_cell
    from tonsdk.utils import Address
    import base64
    from contract_opcodes import get_opcode
    
    # AddWallet opcode from contract
    add_wallet_op = get_opcode("AddWallet")
    
    try:
        addr = Address(data.address)
        cell = begin_cell()
        cell.store_uint(add_wallet_op, 32)
        cell.store_address(addr)
        cell.store_uint(data.percent, 8)
        cell = cell.end_cell()
        
        payload_b64 = base64.b64encode(cell.to_boc()).decode()
        return {"payload": payload_b64, "opcode": hex(add_wallet_op)}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

# Build RemoveWallet payload
@admin_router.post("/contract/build-remove-wallet-payload")
async def build_remove_wallet_payload(data: SingleWalletRequest, admin: User = Depends(get_admin_user)):
    """Build RemoveWallet message payload"""
    from tonsdk.boc import begin_cell
    from tonsdk.utils import Address
    import base64
    from contract_opcodes import get_opcode
    
    # RemoveWallet opcode from contract
    remove_wallet_op = get_opcode("RemoveWallet")
    
    try:
        addr = Address(data.address)
        cell = begin_cell()
        cell.store_uint(remove_wallet_op, 32)
        cell.store_address(addr)
        cell = cell.end_cell()
        
        payload_b64 = base64.b64encode(cell.to_boc()).decode()
        return {"payload": payload_b64, "opcode": hex(remove_wallet_op)}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

# Build UpdateWalletPercent payload
@admin_router.post("/contract/build-update-wallet-payload")
async def build_update_wallet_payload(data: SingleWalletRequest, admin: User = Depends(get_admin_user)):
    """Build UpdateWalletPercent message payload"""
    from tonsdk.boc import begin_cell
    from tonsdk.utils import Address
    import base64
    from contract_opcodes import get_opcode
    
    # UpdateWalletPercent opcode from contract
    update_wallet_op = get_opcode("UpdateWalletPercent")
    
    try:
        addr = Address(data.address)
        cell = begin_cell()
        cell.store_uint(update_wallet_op, 32)
        cell.store_address(addr)
        cell.store_uint(data.percent, 8)  # newPercent
        cell = cell.end_cell()
        
        payload_b64 = base64.b64encode(cell.to_boc()).decode()
        return {"payload": payload_b64, "opcode": hex(update_wallet_op)}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

# Simple text comment payload (for testing)
@admin_router.post("/contract/build-simple-payload")
async def build_simple_payload(admin: User = Depends(get_admin_user)):
    """Build simple text comment payload for testing"""
    from tonsdk.boc import begin_cell
    import base64
    
    # Simple text comment
    cell = begin_cell()
    cell.store_uint(0, 32)  # op=0 means text comment
    cell.store_string("Test message")
    cell = cell.end_cell()
    
    payload_b64 = base64.b64encode(cell.to_boc()).decode()
    return {"payload": payload_b64, "type": "text_comment"}

class OwnerWithdrawRequest(BaseModel):
    to_address: str
    amount: float  # Amount in TON to withdraw (0 = all)

@admin_router.post("/contract/build-owner-withdraw-payload")
async def build_owner_withdraw_payload(data: OwnerWithdrawRequest, admin: User = Depends(get_admin_user)):
    """Build WithdrawEmergency message payload to withdraw funds from contract"""
    from tonsdk.boc import begin_cell
    from tonsdk.utils import Address, to_nano
    import base64
    from contract_opcodes import get_opcode
    
    # Use correct opcode from contract
    withdraw_op = get_opcode("WithdrawEmergency")  # 0xBF8D989E = 3214380190
    
    try:
        dest_addr = Address(data.to_address)
        amount_nano = to_nano(data.amount, "ton") if data.amount > 0 else 0
        
        cell = begin_cell()
        cell.store_uint(withdraw_op, 32)  # op code
        cell.store_address(dest_addr)  # destination address
        cell.store_coins(amount_nano)  # amount (0 = withdraw all)
        cell = cell.end_cell()
        
        payload_b64 = base64.b64encode(cell.to_boc()).decode()
        return {
            "payload": payload_b64,
            "to_address": data.to_address,
            "amount_ton": data.amount,
            "opcode": hex(withdraw_op)
        }
    except Exception as e:
        logger.error(f"Error building WithdrawEmergency payload: {e}")
        raise HTTPException(status_code=400, detail=str(e))

# Commission endpoint removed per user request

class OwnerDistributeRequest(BaseModel):
    total_amount: float  # in TON
    wallets: list  # [{address, percent}, ...]

@admin_router.post("/contract/build-owner-distribute-payload")
async def build_owner_distribute_payload(data: OwnerDistributeRequest, admin: User = Depends(get_admin_user)):
    """Build OwnerDistribute message payload for manual distribution by owner"""
    from tonsdk.boc import begin_cell
    from tonsdk.utils import Address, to_nano
    import base64
    
    if len(data.wallets) < 1 or len(data.wallets) > 5:
        raise HTTPException(status_code=400, detail="Must have 1-5 wallets")
    
    total_percent = sum(w.get("percent", 0) for w in data.wallets)
    if total_percent != 100:
        raise HTTPException(status_code=400, detail=f"Percents must sum to 100, got {total_percent}")
    
    # Correct opcode from compiled Tact contract
    # OwnerDistribute: 3235229450 (0xC0D4730A)
    owner_distribute_op = 3235229450
    
    try:
        # Convert TON to nanotons
        total_amount_nano = to_nano(data.total_amount, "ton")
        
        # Build message cell
        cell = begin_cell()
        cell.store_uint(owner_distribute_op, 32)  # op code
        cell.store_coins(total_amount_nano)  # totalAmount
        cell.store_uint(len(data.wallets), 8)  # count
        
        # Pad wallets to 5 (with null addresses for unused slots)
        wallets_padded = data.wallets + [{"address": None, "percent": 0}] * (5 - len(data.wallets))
        
        for i, w in enumerate(wallets_padded):
            if w.get("address"):
                addr = Address(w["address"])
                cell.store_address(addr)
            else:
                # Store null address (addr_none)
                cell.store_uint(0, 2)  # addr_none tag
            cell.store_uint(w.get("percent", 0), 8)
        
        cell = cell.end_cell()
        payload_b64 = base64.b64encode(cell.to_boc()).decode()
        
        return {
            "payload": payload_b64,
            "total_amount_ton": data.total_amount,
            "wallets_count": len(data.wallets),
            "opcode": hex(owner_distribute_op)
        }
        
    except Exception as e:
        logger.error(f"Error building OwnerDistribute payload: {e}")
        raise HTTPException(status_code=400, detail=str(e))

# Cache for on-chain state to avoid rate limiting
_onchain_state_cache = {"data": None, "timestamp": None}

@admin_router.get("/contract/onchain-state")
async def get_contract_onchain_state(admin: User = Depends(get_admin_user)):
    """Get current on-chain state of the smart contract including wallets"""
    import httpx
    from tonsdk.utils import Address
    global _onchain_state_cache
    
    # Check cache (valid for 30 seconds)
    if _onchain_state_cache["data"] and _onchain_state_cache["timestamp"]:
        cache_age = (datetime.now(timezone.utc) - _onchain_state_cache["timestamp"]).total_seconds()
        if cache_age < 30:
            logger.info(f"Returning cached on-chain state (age: {cache_age:.1f}s)")
            return _onchain_state_cache["data"]
    
    # Get contract address
    contract = await db.admin_settings.find_one({"type": "distribution_contract"})
    if not contract or not contract.get("contract_address"):
        return {"configured": False, "error": "Contract not deployed"}
    
    contract_address = contract["contract_address"]
    
    try:
        import asyncio
        
        async with httpx.AsyncClient(timeout=30) as client:
            # 1. Get wallet count
            wallet_count_resp = await client.post(
                "https://toncenter.com/api/v2/runGetMethod",
                json={
                    "address": contract_address,
                    "method": "getWalletCount",
                    "stack": []
                }
            )
            wallet_count_data = wallet_count_resp.json()
            wallet_count = 0
            if wallet_count_data.get("ok") and isinstance(wallet_count_data.get("result"), dict) and wallet_count_data.get("result", {}).get("exit_code") == 0:
                stack = wallet_count_data.get("result", {}).get("stack", [])
                if stack and len(stack) > 0:
                    wallet_count = int(stack[0][1], 16) if stack[0][0] == "num" else 0
            
            await asyncio.sleep(0.5)  # Delay to avoid rate limit
            
            # 2. Get total percent
            total_percent_resp = await client.post(
                "https://toncenter.com/api/v2/runGetMethod",
                json={
                    "address": contract_address,
                    "method": "getTotalPercent",
                    "stack": []
                }
            )
            total_percent_data = total_percent_resp.json()
            total_percent = 0
            if total_percent_data.get("ok") and isinstance(total_percent_data.get("result"), dict) and total_percent_data.get("result", {}).get("exit_code") == 0:
                stack = total_percent_data.get("result", {}).get("stack", [])
                if stack and len(stack) > 0:
                    total_percent = int(stack[0][1], 16) if stack[0][0] == "num" else 0
            
            await asyncio.sleep(0.5)  # Delay to avoid rate limit
            
            # 3. Get balance
            balance_resp = await client.get(
                f"https://toncenter.com/api/v2/getAddressBalance?address={contract_address}"
            )
            balance_data = balance_resp.json()
            balance = int(balance_data.get("result", 0)) / 1e9 if balance_data.get("ok") else 0
            
            await asyncio.sleep(0.5)  # Delay to avoid rate limit
            
            # 4. Try to get all wallets using getAllWallets
            wallets = []
            try:
                all_wallets_resp = await client.post(
                    "https://toncenter.com/api/v2/runGetMethod",
                    json={
                        "address": contract_address,
                        "method": "getAllWallets",
                        "stack": []
                    }
                )
                all_wallets_data = all_wallets_resp.json()
                
                if all_wallets_data.get("ok") and all_wallets_data.get("result", {}).get("exit_code") == 0:
                    stack = all_wallets_data.get("result", {}).get("stack", [])
                    # Parse tuple/list of wallets
                    if stack:
                        logger.info(f"getAllWallets response stack: {stack}")
            except Exception as e:
                logger.warning(f"getAllWallets not available: {e}")
            
            # 5. Fallback - get wallets by index
            # Add delay between requests to avoid rate limiting
            import asyncio
            
            for i in range(min(wallet_count, 10)):  # Limit to 10 for safety
                max_retries = 3
                for retry in range(max_retries):
                    try:
                        # Add delay to avoid rate limit
                        if i > 0 or retry > 0:
                            await asyncio.sleep(0.5 + retry * 0.5)
                        
                        wallet_resp = await client.post(
                            "https://toncenter.com/api/v2/runGetMethod",
                            json={
                                "address": contract_address,
                                "method": "getWalletByIndex",
                                "stack": [["num", hex(i)]]
                            }
                        )
                        wallet_data = wallet_resp.json()
                        
                        # Check for rate limit
                        if wallet_data.get("code") == 429 or wallet_data.get("result") == "Ratelimit exceed":
                            logger.warning(f"Rate limit hit for wallet {i}, retry {retry+1}/{max_retries}")
                            if retry < max_retries - 1:
                                continue
                            else:
                                break
                        
                        if wallet_data.get("ok") and isinstance(wallet_data.get("result"), dict) and wallet_data.get("result", {}).get("exit_code") == 0:
                            stack = wallet_data.get("result", {}).get("stack", [])
                            logger.info(f"Wallet {i} raw stack: {stack}")
                            
                            wallet_info = {"index": i}
                            
                            # Parse stack data
                            for item in stack:
                                if item[0] == "num":
                                    val = int(item[1], 16)
                                    if 1 <= val <= 100 and "percent" not in wallet_info:
                                        wallet_info["percent"] = val
                                elif item[0] == "cell":
                                    # Try to parse address from cell
                                    cell_data = item[1]
                                    if isinstance(cell_data, dict):
                                        # New format with object
                                        obj = cell_data.get("object", {})
                                        data = obj.get("data", {})
                                        b64_data = data.get("b64", "")
                                        if b64_data:
                                            try:
                                                import base64
                                                raw_bytes = base64.b64decode(b64_data)
                                                logger.info(f"Raw address bytes (len={len(raw_bytes)}): {raw_bytes[:40].hex()}")
                                                
                                                if len(raw_bytes) >= 34:
                                                    first_byte = raw_bytes[0]
                                                    wc = 0  # Default basechain
                                                    if first_byte >= 0x80 and first_byte < 0xC0:
                                                        wc = 0
                                                    elif first_byte >= 0xC0:
                                                        wc = -1
                                                    
                                                    addr_hash = raw_bytes[1:33]
                                                    
                                                    try:
                                                        from tonsdk.utils import Address
                                                        addr_hex = f"{wc}:{addr_hash.hex()}"
                                                        addr = Address(addr_hex)
                                                        friendly_addr = addr.to_string(is_user_friendly=True, is_bounceable=False, is_url_safe=True)
                                                        wallet_info["address"] = friendly_addr
                                                        logger.info(f"Converted to friendly address: {friendly_addr}")
                                                    except Exception as addr_err:
                                                        logger.warning(f"Could not convert to friendly address: {addr_err}")
                                                        wallet_info["address_hash"] = addr_hash.hex()[:16] + "..." + addr_hash.hex()[-8:]
                                                    
                                                    wallet_info["workchain"] = wc
                                            except Exception as parse_err:
                                                logger.warning(f"Error parsing cell address: {parse_err}")
                                        wallet_info["cell_raw"] = cell_data.get("bytes", "")[:40] + "..."
                                    else:
                                        wallet_info["cell_data"] = str(cell_data)[:60]
                                elif item[0] == "slice":
                                    try:
                                        slice_data = item[1]
                                        if len(str(slice_data)) > 40:
                                            wallet_info["cell_data"] = f"slice:{str(slice_data)[:50]}..."
                                    except Exception:
                                        pass
                            
                            # If we didn't get percent from stack, try getWalletPercent
                            if "percent" not in wallet_info:
                                await asyncio.sleep(0.3)
                                try:
                                    percent_resp = await client.post(
                                        "https://toncenter.com/api/v2/runGetMethod",
                                        json={
                                            "address": contract_address,
                                            "method": "getWalletPercent", 
                                            "stack": [["num", hex(i)]]
                                        }
                                    )
                                    percent_data = percent_resp.json()
                                    if percent_data.get("ok") and isinstance(percent_data.get("result"), dict) and percent_data.get("result", {}).get("exit_code") == 0:
                                        pstack = percent_data.get("result", {}).get("stack", [])
                                        if pstack and pstack[0][0] == "num":
                                            wallet_info["percent"] = int(pstack[0][1], 16)
                                except Exception as pe:
                                    logger.warning(f"getWalletPercent error: {pe}")
                            
                            wallets.append(wallet_info)
                            break  # Success - exit retry loop
                        elif wallet_data.get("ok") and isinstance(wallet_data.get("result"), dict):
                            logger.warning(f"getWalletByIndex({i}) failed: exit_code={wallet_data.get('result', {}).get('exit_code')}")
                            break  # Don't retry on contract errors
                    except Exception as e:
                        logger.warning(f"Error getting wallet {i} (retry {retry+1}): {e}")
                        if retry >= max_retries - 1:
                            break
            
            result = {
                "configured": True,
                "contract_address": contract_address,
                "onchain_data": {
                    "wallet_count": wallet_count,
                    "total_percent": total_percent,
                    "balance_ton": balance,
                    "wallets": wallets
                }
            }
            
            # Cache the result
            _onchain_state_cache["data"] = result
            _onchain_state_cache["timestamp"] = datetime.now(timezone.utc)
            
            return result
            
    except Exception as e:
        logger.error(f"Error fetching on-chain state: {e}")
        # Return cached data if available
        if _onchain_state_cache["data"]:
            logger.info("Returning cached data after error")
            return _onchain_state_cache["data"]
        return {
            "configured": True,
            "contract_address": contract_address,
            "error": str(e)
        }

# Sender Wallet (for withdrawals)
class SenderWalletData(BaseModel):
    address: str
    mnemonic: Optional[str] = None

@admin_router.get("/sender-wallet")
async def get_sender_wallet(admin: User = Depends(get_admin_user)):
    """Get sender wallet for withdrawals"""
    wallet = await db.admin_settings.find_one({"type": "sender_wallet"}, {"_id": 0})
    if not wallet:
        return {"address": "", "has_mnemonic": False}
    return {
        "address": wallet.get("address", ""),
        "has_mnemonic": bool(wallet.get("mnemonic"))
    }

@admin_router.post("/sender-wallet")
async def save_sender_wallet(data: SenderWalletData, admin: User = Depends(require_scope("finance"))):
    """Save sender wallet for withdrawals"""
    update_data = {
        "type": "sender_wallet",
        "address": data.address,
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    
    # Only update mnemonic if provided
    if data.mnemonic:
        update_data["mnemonic"] = data.mnemonic
    
    await db.admin_settings.update_one(
        {"type": "sender_wallet"},
        {"$set": update_data},
        upsert=True
    )
    
    return {"status": "success"}
