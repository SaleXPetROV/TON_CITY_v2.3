"""The process itself: settings from the environment, the database, the log, the online players. Imports nothing from `api`."""
import os
import logging
from pathlib import Path

from dotenv import load_dotenv
from tonsdk.utils import Address

from business_config import BUSINESSES, BUSINESS_KEY_MAP
from core import atomic, mongo
from core.pii_crypto import wrap_database as _wrap_pii
from security_middleware import get_or_generate_jwt_secret
from core.websocket import manager as _shared_ws_manager


ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / '.env')
client = mongo.client()       # one pool per process (core/mongo.py)


def _trade_db():
    return atomic.bind(db)


db = client[os.environ['DB_NAME']]
db = _wrap_pii(db)   # personal data encrypted at rest when PII_ENC_KEY / PII_INDEX_KEY are set
# JWT Configuration
SECRET_KEY = get_or_generate_jwt_secret()
ADMIN_SECRET = os.environ.get('ADMIN_SECRET', '')  # no public default; see startup_security_check()

# Security guard: block startup in production with missing/known-default secrets.
try:
    from security_checks import startup_security_check
    startup_security_check(admin_secret=ADMIN_SECRET, jwt_secret=SECRET_KEY)
except RuntimeError:
    raise
except Exception as _sc_e:  # never let the check itself crash a dev start
    logging.getLogger(__name__).warning(f"startup_security_check skipped: {_sc_e}")
ADMIN_WALLET = os.environ.get('ADMIN_WALLET_ADDRESS') or os.environ.get('ADMIN_WALLET') or None
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = int(os.environ.get("ACCESS_TOKEN_EXPIRE_DAYS", "7"))  # F25: default 7d (was 30d)


# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("server")

# Alliance notifications (in-app + telegram bridge, 8 languages)
try:
    from alliance_notifications import send_alliance_notification
except ImportError:  # pragma: no cover
    async def send_alliance_notification(*args, **kwargs):  # type: ignore
        return None

# WebSocket Connection Manager — shared singleton from core.websocket so that
# any module (routes/tenders._notify_user, ws_manager.send_personal, etc.) sends
# to the SAME connection map as the @app.websocket("/api/ws/{user_id}") endpoint
# accepts into. Previously there were two unrelated instances which silently
# dropped every push notification (broken: #7 — no notification sound).

manager = _shared_ws_manager

# TON address helper functions
def to_raw(address_str):
    """Convert TON address to raw format"""
    try:
        return Address(address_str).to_string(is_user_friendly=False)
    except Exception:
        return address_str

def to_user_friendly(raw_address):
    """Convert raw TON address to user-friendly format (UQ format for mainnet)"""
    try:
        # UQ = not bounceable: coins sent to a wallet that is not deployed yet stay there
        return Address(raw_address).to_string(is_user_friendly=True, is_url_safe=True, is_bounceable=False, is_test_only=False)
    except Exception:
        return raw_address


# Reverse mapping: CITY_BUSINESSES key -> BUSINESSES key
REVERSE_KEY_MAP = {v: k for k, v in BUSINESS_KEY_MAP.items()}

def resolve_business_config(business_type: str) -> dict:
    """Get BUSINESSES config for a business type, handling key mismatches"""
    config = BUSINESSES.get(business_type)
    if config:
        return config
    # Try mapped key
    mapped = BUSINESS_KEY_MAP.get(business_type, business_type)
    return BUSINESSES.get(mapped, {})
