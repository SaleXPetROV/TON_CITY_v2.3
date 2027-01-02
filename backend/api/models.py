"""Request and database models used by several parts of the API."""
import uuid
from typing import Optional, Union, Any, Dict, List
from datetime import datetime, timezone

from pydantic import Field, ConfigDict, BaseModel, PrivateAttr


# ==================== MODELS ====================

class WithdrawRequest(BaseModel):
    amount: float = Field(gt=0, allow_inf_nan=False, multiple_of=0.000001)
    totp_code: Optional[str] = None  # 2FA code required
    withdraw_pk_token: Optional[str] = None  # Required when user has at least one passkey registered
    # Telegram Mini App biometric confirmation token (Face ID / fingerprint
    # inside the TG WebView). Alternative to `withdraw_pk_token` for users on
    # mobile Telegram where WebAuthn is not available.
    tg_biometry_token: Optional[str] = None
    # Telegram Desktop PC (или другая PC/веб-версия Telegram): WebAuthn/Passkey
    # в TG WebView недоступен, BiometricManager тоже. Клиент передаёт свежий
    # initData; сервер валидирует HMAC + связку с аккаунтом и разрешает вывод
    # только по 2FA, минуя passkey.
    tg_init_data: Optional[str] = None
    # Optional anti-fraud fields (kept optional so existing clients keep working)
    visitor_id: Optional[str] = None
    turnstile_token: Optional[str] = None

class User(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    username: Optional[str] = None
    email: Optional[str] = None
    wallet_address: Optional[str] = None
    raw_address: Optional[str] = None
    display_name: Optional[str] = None
    language: str = "en"
    level: Union[str, int] = "novice"  # Поддержка и str и int
    xp: int = 0
    balance_ton: float = 0.0
    bonus_balance: float = 0.0  # Bonus TON: spendable in-game (split-payment), NOT withdrawable
    is_active_investor: bool = False  # True only after buying a real business with real funds
    produced_resource_id: Optional[str] = None  # random Tier-1 resource assigned at account creation
    consumed_resource_id: Optional[str] = None  # random Tier-1 resource (distinct from produced)
    total_turnover: float = 0.0
    total_income: float = 0.0
    plots_owned: List[str] = []
    businesses_owned: List[str] = []
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_login: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    is_admin: bool = False
    roles: List[str] = []  # F17 RBAC: ["support","finance","moderation","superadmin"]
    # The whole record this request was signed in with (api/access.py) — so a handler does not read it again.
    # For showing and checking only: money and stock are always re-read inside the operation that changes them.
    _record: Optional[Dict[str, Any]] = PrivateAttr(default=None)

    @property
    def record(self) -> Optional[Dict[str, Any]]:
        return dict(self._record) if self._record is not None else None

class Plot(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    x: int
    y: int
    zone: str = "outskirts"
    price: float = 10.0
    owner: Optional[str] = None
    business_id: Optional[str] = None
    is_available: bool = True
    is_rented: bool = False
    rent_price: Optional[float] = None
    renter: Optional[str] = None
    purchased_at: Optional[datetime] = None

class Business(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    plot_id: str
    owner: str
    business_type: str
    level: int = 1
    xp: int = 0
    income_rate: float = 0.0
    production_rate: float = 0.0
    storage: Dict[str, float] = {}
    connected_businesses: List[str] = []
    is_active: bool = True
    last_collection: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    building_progress: float = 100.0  # 0-100%
    builders: List[str] = []

class Transaction(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    tx_type: str
    from_address: str
    to_address: Optional[str] = None
    amount_ton: float
    commission: float = 0.0
    tax: float = 0.0
    plot_id: Optional[str] = None
    business_id: Optional[str] = None
    resource_type: Optional[str] = None
    resource_amount: Optional[float] = None
    status: str = "pending"
    blockchain_hash: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: Optional[datetime] = None

class Contract(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    seller_id: str
    buyer_id: str
    seller_business_id: str
    buyer_business_id: str
    resource_type: str
    amount_per_hour: float
    price_per_unit: float
    is_active: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: Optional[datetime] = None

class BuildOrder(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    plot_id: str
    owner: str
    business_type: str
    status: str = "pending"  # pending, in_progress, completed
    materials_paid: bool = False
    builders: List[str] = []
    builder_payments: Dict[str, float] = {}
    progress: float = 0.0
    estimated_completion: Optional[datetime] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

# Request models
class PurchasePlotRequest(BaseModel):
    plot_x: int
    plot_y: int

class BuildBusinessRequest(BaseModel):
    plot_id: str
    business_type: str

class CreateContractRequest(BaseModel):
    seller_business_id: str
    buyer_business_id: str
    resource_type: str
    amount_per_hour: float
    price_per_unit: float

class TradeResourceRequest(BaseModel):
    seller_business_id: str
    buyer_id: str
    resource_type: str
    amount: float
    price_per_unit: float

    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

# Request models
class WalletVerifyRequest(BaseModel):
    address: str
    proof: Optional[Dict[str, Any]] = None
    language: str = "en"
    username: Optional[str] = None
    email: Optional[str] = None     
    password: Optional[str] = None 

class ConfirmTransactionRequest(BaseModel):
    transaction_id: str
    blockchain_hash: Optional[str] = None

class RentPlotRequest(BaseModel):
    plot_id: str
    rent_price: float

class AcceptRentRequest(BaseModel):
    plot_id: str
