"""Server-authoritative flow. Practice assets live only in users.tutorial_state."""

# Match whole route segments. These are write families, not a read/navigation
# allowlist. Include both the current order book and older P2P aliases.
BLOCKED_WRITES_DURING_TUTORIAL = (
    "/api/market", "/api/city-market", "/api/spot", "/api/p2p", "/api/trade",
    "/api/economy/trade", "/api/tenders", "/api/contracts", "/api/cooperation",
    "/api/alliances/publish-offer", "/api/alliances/accept", "/api/alliances/cancel-offer",
    "/api/alliances/counter-offer", "/api/alliances/me/level-up",
    "/api/blackout", "/api/upgrades", "/api/island/buy", "/api/island/build",
    "/api/plots", "/api/businesses/build", "/api/businesses/confirm-build",
    "/api/businesses/demolish", "/api/businesses/buy-warehouse",
    "/api/businesses/upgrade-warehouse", "/api/warehouses/rent", "/api/warehouses/create-rental",
    "/api/rental", "/api/resource-buffs/activate", "/api/withdraw", "/api/transactions/withdraw",
    "/api/credit/apply", "/api/credit/take", "/api/loans/apply",
)


TUTORIAL_STEPS = [
    {"id": "welcome", "index": 0, "target_route": None, "target_selector": None, "mobile_target_selector": None, "gate": "client_ack", "optional": False},
    {"id": "go_island", "index": 1, "target_route": "/maps", "target_selector": "sidebar-nav-map", "mobile_target_selector": "bottom-nav-map", "gate": "page_visit", "optional": False, "auto_advance_on_arrival": True},
    {"id": "pick_ton_island", "index": 2, "target_route": "/island", "target_selector": "city-card-ton-island", "mobile_target_selector": "city-card-ton-island", "gate": "page_visit", "optional": False},
    {"id": "fake_buy_plot", "index": 3, "target_route": "/island", "target_selector": None, "mobile_target_selector": None, "gate": "server_action", "optional": False, "allow_interaction": True},
    {"id": "go_businesses", "index": 4, "target_route": "/my-businesses", "target_selector": "sidebar-nav-my-businesses", "mobile_target_selector": "bottom-nav-business", "gate": "page_visit", "optional": False},
    {"id": "explain_idle", "index": 5, "target_route": "/my-businesses", "target_selector": "tutorial-business-card", "mobile_target_selector": "tutorial-business-card", "gate": "client_ack", "optional": False, "allow_interaction": False},
    {"id": "go_trading_buy", "index": 6, "target_route": "/trading", "target_selector": "sidebar-nav-trading", "mobile_target_selector": "bottom-nav-trading", "gate": "page_visit", "optional": False},
    {"id": "buy_lot", "index": 7, "target_route": "/trading", "target_selector": "tutorial-buy-bot-lot-btn", "mobile_target_selector": "tutorial-buy-bot-lot-btn", "gate": "server_action", "optional": False, "allow_interaction": True},
    {"id": "go_trading_my", "index": 8, "target_route": "/trading", "target_selector": "tutorial-trading-tab-my", "mobile_target_selector": "tutorial-trading-tab-my", "gate": "client_ack", "optional": False},
    {"id": "create_lot", "index": 9, "target_route": "/trading", "target_selector": "tutorial-create-lot-btn", "mobile_target_selector": "tutorial-create-lot-btn", "gate": "db_check", "optional": False, "allow_interaction": True},
    {"id": "observe_listing", "index": 10, "target_route": "/trading", "target_selector": None, "mobile_target_selector": None, "gate": "client_ack", "optional": False},
    {"id": "go_businesses_check", "index": 11, "target_route": "/my-businesses", "target_selector": "sidebar-nav-my-businesses", "mobile_target_selector": "bottom-nav-business", "gate": "page_visit", "optional": False},
    {"id": "explain_t3_buff", "index": 12, "target_route": "/my-businesses", "target_selector": "resource-card-neuro_core", "mobile_target_selector": "resource-card-neuro_core", "gate": "client_ack", "optional": False, "allow_interaction": True},
    {"id": "go_credit", "index": 13, "target_route": "/credit", "target_selector": "sidebar-nav-credit", "mobile_target_selector": "mobile-menu-item-credit", "gate": "client_ack", "optional": False, "block_target_clicks": True},
    {"id": "finish", "index": 14, "target_route": None, "target_selector": None, "mobile_target_selector": None, "gate": "client_ack", "optional": False},
]

TUTORIAL_STEP_IDS = [s["id"] for s in TUTORIAL_STEPS]
STEP_BY_ID = {s["id"]: s for s in TUTORIAL_STEPS}
TOTAL_STEPS = len(TUTORIAL_STEPS)


def get_step(step_id: str):
    return STEP_BY_ID.get(step_id)


def get_step_by_index(idx: int):
    if 0 <= idx < TOTAL_STEPS:
        return TUTORIAL_STEPS[idx]
    return None


def get_next_step(current_id: str):
    step = STEP_BY_ID.get(current_id)
    if not step:
        return TUTORIAL_STEPS[0]
    next_idx = step["index"] + 1
    if next_idx >= TOTAL_STEPS:
        return None
    return TUTORIAL_STEPS[next_idx]


def is_write_blocked_during_tutorial(method: str, path: str) -> bool:
    if method.upper() not in ("POST", "PUT", "PATCH", "DELETE"):
        return False
    if any(path == prefix or path.startswith(prefix + "/") for prefix in BLOCKED_WRITES_DURING_TUTORIAL):
        return True
    parts = path.strip("/").split("/")
    if parts[:1] != ["api"] or len(parts) < 3:
        return False
    if parts[1] in ("business", "businesses"):
        return any(segment in ("upgrade", "capture", "claim", "buy", "sell", "seize")
                   for segment in parts[2:])
    return parts[1] == "cities" and "plots" in parts and parts[-1] in ("buy", "build", "capture")


def is_api_allowed_in_step(step_id: str, path: str) -> bool:
    return True
