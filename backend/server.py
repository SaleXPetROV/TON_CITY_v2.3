"""GRAM City API: the application itself.

Nothing of the game is written here. The routes live in `api/` (one file per subject) and `routes/`, the rules in `core/`
and the modules next to this file. This file creates the app and puts them together: routes, middleware, start and stop.
See ARCHITECTURE.md.
"""
import os

# first: it loads .env, which the modules below read while they are imported
from api.base import ALGORITHM, SECRET_KEY, db, logger

from fastapi import Request, FastAPI
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware as _GZip
from slowapi.errors import RateLimitExceeded
from starlette.responses import JSONResponse as _SAJSONResponse
from pymongo.errors import PyMongoError as _PyMongoError

import quests as quest_engine
import analytics
import comeback
import smart_notify
import market_maker
import leagues
import reconciliation
import boosters
import city_pass
import city_sprites
import ui_i18n
import tender_reminders as _tender_reminders
import warehouse_spoilage as _warehouse_spoilage
import alliances as _alliances_mod
import multi_accounts as _multi_accounts
import withdraw_feed as _withdraw_feed
import season as _season_mod
import founder_pass as _founder_pass
import ledger as _ledger_mod
import market_analytics as _market_analytics
import city_districts
import city_waves
import rental as _rental
import minigames as _minigames
import ads as _ads_mod
import offers as _offers_mod
import arcade as _arcade
import games_hub as _games_hub
import xp_stats as _xp_stats
import game_nfts as _game_nfts
import minigame_rewards_routes as _mg_rewards_routes
from chat_handler import set_db as set_chat_db, chat_router
from support_handler import support_router, support_agent_router, support_admin_router, init_support
from security_middleware import SecurityHeadersMiddleware, limiter
from core.injection_guard import InjectionGuard as _InjectionGuard
from auth_handler import auth_router
from security.security_router import create_security_router
from core import recipe_versions, tg_avatar as _tg_avatar_mod
from business_system import create_business_router
from transaction_history import create_history_router
from routes.buffs import create_buffs_router
from routes.repair import create_repair_router
from routes.stats import create_stats_router
from routes.sprites import create_sprites_router
from routes.health import create_health_router
from routes.leaderboard import create_leaderboard_router
from routes.notifications import create_notifications_router
from routes.business_mgmt import create_business_mgmt_router
from routes.ton_island import create_ton_island_router
from routes.auth_wallet import create_auth_wallet_router
from routes.tutorial import create_tutorial_router
from routes.tenders import tenders_router
from routes.trash import create_trash_router
from tutorial_guard import TutorialGuardMiddleware
from b2b_partners import create_b2b_router
from routes.partner_programs import create_partner_public_router, create_partner_admin_router
from routes.skins import create_skins_admin_router, create_skins_user_router
from routes.tasks import create_tasks_router
from routes.guide import create_guide_router as _create_guide_router
from routes.wiki import create_wiki_router as _create_wiki_router
from willy.routes import create_willy_admin_router as _create_willy_admin_router
from routes.honeytokens import honeytokens_router
from routes.promo import create_promo_admin_router, create_promo_router
from routes.demo import create_demo_router
from routes.roadmap import create_roadmap_router
from routes.tg_biometry import create_tg_biometry_router
from routes.telegram_auth import create_telegram_auth_router
from routes.telegram_login_link import create_telegram_login_link_router
from demo_guard import DemoGuardMiddleware
from ip_watch import ClientIPMiddleware as _ClientIPMiddleware
from api import (
    admin_buyout, admin_contract, admin_credits, admin_data, admin_players, admin_settings, admin_stats,
    admin_telegram, admin_transactions, admin_users, admin_wallets, alliances, announcements, banking, blackout,
    bot_webhook, business, business_sales, business_work, cities, contract_offers, cooperation, credits, deliveries,
    economy, land_market, manifest, map_sales, marketplace, my_businesses, patron_offers, patrons, plots, promos,
    public_info, realtime, resource_trade, spot, startup, startup_jobs, telegram_link, withdrawals,
)
from api.access import (
    _optional_user, finance_admin, get_admin_user, get_current_admin, get_current_admin_with_2fa, get_current_user,
)
from api.admin_buyout import _admin_buyout_apply_sale
from core.overload import OverloadMiddleware
from core.route_index import RouteIndex
from api.http_guards import (
    Admin2FAGateMiddleware, AdminAuditLogMiddleware, AuthCookieMiddleware, CSRFMiddleware,
    ClientDisconnectGuardMiddleware, SessionGuardMiddleware,
)


# Create the main app
try:                                   # orjson: several times faster JSON encoding than the stdlib
    from fastapi.responses import ORJSONResponse as _DefaultResponse
    import orjson as _orjson  # noqa: F401
except Exception:                      # pragma: no cover - fallback when orjson is missing
    from fastapi.responses import JSONResponse as _DefaultResponse
# API docs (/docs, /redoc, /openapi.json) publish the whole API map — OFF unless ENABLE_API_DOCS=1 (and never in
# production): the live server may not set ENV, so "on by default" would leave them open there.
_API_DOCS = os.environ.get("ENABLE_API_DOCS", "").strip().lower() in ("1", "true", "yes")
try:
    from security_checks import is_production as _is_production
    if _is_production():
        _API_DOCS = False
except Exception:
    pass
app = FastAPI(title="GRAM City Builder API", default_response_class=_DefaultResponse,
              docs_url="/docs" if _API_DOCS else None, redoc_url="/redoc" if _API_DOCS else None,
              openapi_url="/openapi.json" if _API_DOCS else None)
app.add_middleware(_GZip, minimum_size=1024, compresslevel=5)


app.add_middleware(SessionGuardMiddleware)   # revoked tokens; the recipe tables of this process follow the active version
app.add_middleware(_InjectionGuard)   # no MongoDB operators in JSON bodies


async def load_business_config_overrides():
    await recipe_versions.sync(db, bootstrap=True)
    app.state.recipe_sync = True


for job in (*startup_jobs.BEFORE_RECIPES, load_business_config_overrides, *startup_jobs.AFTER_RECIPES, startup.startup_event):
    app.on_event("startup")(job)
app.on_event("shutdown")(startup.shutdown_db_client)

# Every file of api/ owns its routes. Two routes can claim one path only inside a group (app, /api, /api/admin,
# /api/public), so the groups are added one after another.
PARTS = (
    manifest, admin_users, patrons, banking, my_businesses, cities, plots, business, cooperation, marketplace, alliances,
    patron_offers, contract_offers, resource_trade, land_market, business_sales, withdrawals, business_work, economy,
    admin_settings, admin_transactions, admin_wallets, admin_contract, admin_players, promos, announcements, map_sales,
    admin_telegram, admin_stats, realtime, admin_data, admin_buyout, bot_webhook, credits, telegram_link, admin_credits,
    public_info, deliveries, blackout,
)
for group in ("root", "api_router", "admin_router", "public_router"):
    for part in PARTS:
        if hasattr(part, group):
            app.include_router(getattr(part, group))
app.include_router(auth_router, prefix="/api")  # Auth endpoints (/api/auth/...)
app.include_router(chat_router, prefix="/api")  # Chat endpoints (/api/chat/...)
app.include_router(create_security_router(db))  # Security endpoints (/api/security/...)
app.include_router(create_business_router(db))  # Business system endpoints
app.include_router(create_history_router(db))  # Transaction history endpoints

app.include_router(create_buffs_router(db))
app.include_router(create_repair_router(db))
app.include_router(create_b2b_router(db, get_current_admin))
_partner_backend_url = os.environ.get("APP_URL", "")
app.include_router(create_partner_admin_router(db, get_current_admin, _partner_backend_url))
app.include_router(create_partner_public_router(db))
app.include_router(create_skins_admin_router(db, get_current_admin))
app.include_router(create_skins_user_router(db, get_current_user))
app.include_router(create_stats_router(db))
app.include_router(create_sprites_router())
app.include_router(create_health_router())
app.include_router(create_leaderboard_router(db))
app.include_router(create_notifications_router(db))
app.include_router(create_business_mgmt_router(db))
app.include_router(create_ton_island_router(db))
app.include_router(create_auth_wallet_router(db))
app.include_router(create_tutorial_router(db, SECRET_KEY, ALGORITHM))
app.include_router(tenders_router, prefix="/api")  # B2B tender marketplace
app.include_router(create_trash_router(db))  # Trash piles (resource drops on empty GRAM-City plots)
_tasks_user_router, _tasks_admin_router, _tasks_v1_router, _tasks_v1_admin_router = create_tasks_router(db, get_current_user, get_admin_user)
app.include_router(_tasks_user_router)
app.include_router(quest_engine.create_quests_router(db, get_current_user, get_current_admin))  # /api/quests
app.include_router(analytics.create_analytics_router(db, get_current_admin))  # /api/admin/analytics
app.include_router(comeback.create_comeback_router(db, get_current_user, get_current_admin))  # /api/comeback
app.include_router(smart_notify.create_smart_notify_router(db, get_current_user, get_current_admin))  # /api/notifications/smart
app.include_router(market_maker.create_market_maker_router(db, get_current_admin, _admin_buyout_apply_sale))  # /api/admin/market-maker
app.include_router(spot.router, prefix="/api")   # /api/market/order, /book, /my-orders…
app.include_router(ui_i18n.create_router(db), prefix="/api")   # /api/i18n/{ns}?lang=
app.include_router(_create_guide_router(db, _admin_buyout_apply_sale))  # /api/guide — the in-game guide
_wiki_router, _wiki_admin_router = _create_wiki_router(db)
app.include_router(_wiki_router)          # /api/wiki — «Справочник» (game, site, .md, llms.txt)
app.include_router(_wiki_admin_router)    # /api/admin/wiki — the editor (Russian)
app.include_router(_create_willy_admin_router(db, get_current_admin))  # /api/admin/willy — Willy GRAM's answer base
app.include_router(market_maker.create_city_prices_router(db))  # /api/city-market/prices (public)
app.include_router(_tender_reminders.create_admin_router(db, get_current_admin))  # /api/admin/tender-reminders
app.include_router(_warehouse_spoilage.create_admin_router(db, get_current_admin))  # /api/admin/warehouse-spoilage
app.include_router(leagues.create_leagues_router(db, get_current_user, get_current_admin))  # /api/leagues
app.include_router(_tg_avatar_mod.create_avatars_router())  # /api/avatars/<file> (Telegram profile photos)
app.include_router(_alliances_mod.create_alliances_router(db, get_current_user, get_current_admin))  # /api/alliances
app.include_router(reconciliation.create_reconciliation_router(db, get_current_admin, finance_admin))  # /api/admin/reconciliation
app.include_router(_multi_accounts.create_multi_accounts_router(db, get_current_admin))  # /api/admin/multi
app.include_router(_withdraw_feed.create_withdraw_feed_admin_router(db, get_current_admin))  # /api/admin/withdraw-feed
app.include_router(boosters.create_boosters_router(db, get_current_user))  # /api/boosters
app.include_router(city_pass.create_city_pass_router(db, get_current_user, get_current_admin))  # /api/pass
app.include_router(_season_mod.create_season_router(db, get_current_user, get_current_admin, get_current_admin_with_2fa))  # /api/season, /api/admin/seasons
app.include_router(_founder_pass.create_founder_pass_router(db, get_current_user, get_current_admin, finance_admin))  # /api/founder-pass, /api/profile/card
app.include_router(_ledger_mod.create_ledger_router(db, get_current_admin))  # /api/admin/ledger/*
app.include_router(_market_analytics.create_analytics_router(db, get_current_user))  # /api/analytics/*, /api/economy/chain
app.include_router(city_sprites.create_city_sprites_router(db, get_current_admin))  # /api/city-sprites
app.include_router(city_districts.create_city_districts_router(db, get_current_admin))
app.include_router(city_waves.create_city_waves_router(db, get_current_admin))
app.include_router(_rental.create_rental_router(db, get_current_user, get_current_admin))
app.include_router(_minigames.create_minigames_router(db, get_current_user, get_current_admin, _optional_user))
app.include_router(_ads_mod.create_ads_router(db, get_current_user, get_current_admin))
app.include_router(_offers_mod.create_offers_router(db, get_current_user, get_current_admin))
app.include_router(_arcade.create_arcade_router(db, get_current_user, get_current_admin))  # /api/arcade, /api/admin/arcade
app.include_router(_games_hub.create_games_hub_router(db, get_current_user, get_current_admin))
app.include_router(_xp_stats.create_xp_stats_router(db, get_current_admin))
app.include_router(_game_nfts.create_game_nfts_router(db, get_current_user, get_current_admin))
app.include_router(_mg_rewards_routes.create_minigame_rewards_router(db, get_current_user, get_current_admin, _minigames.get_config))
app.include_router(_tasks_admin_router)
app.include_router(_tasks_v1_router)
app.include_router(_tasks_v1_admin_router)
app.include_router(honeytokens_router)
app.include_router(create_promo_router(db))
app.include_router(create_promo_admin_router(db))
app.include_router(create_demo_router(db))
app.include_router(create_roadmap_router(db))
app.include_router(create_tg_biometry_router(db, get_current_user, SECRET_KEY, ALGORITHM))
app.include_router(create_telegram_auth_router(get_current_user))
app.include_router(create_telegram_login_link_router(db))
# Tutorial guard middleware — blocks disallowed API calls while tutorial is active
app.add_middleware(TutorialGuardMiddleware, db=db, secret_key=SECRET_KEY, algorithm=ALGORITHM)
app.add_middleware(DemoGuardMiddleware)

# Initialize chat handler with db
set_chat_db(db)

# Initialize support handler with db + dependencies. `dir()` inside a lambda
# returns the lambda's local scope (empty) — so the previous condition always
# short-circuited to None and no Telegram push ever left the server. Import
# `get_telegram_bot` directly and pass it verbatim.
try:
    from telegram_bot import get_telegram_bot as _get_tg_bot  # type: ignore
except Exception:  # pragma: no cover
    _get_tg_bot = None

init_support(
    database=db,
    get_current_user=get_current_user,
    get_admin_user=get_current_admin,
    telegram_bot_getter=_get_tg_bot,
)
app.include_router(support_router)
app.include_router(support_agent_router)
app.include_router(support_admin_router)

RouteIndex(app.router)      # an address is found at once, not by asking all ~900 one after another

# CORS (S2 / F5): strict origins list, NO wildcard fallback.
# Order of preference: explicit CORS_ORIGINS -> FRONTEND_URL -> PUBLIC_APP_URL -> localhost dev.
# If nothing is configured, we still allow only localhost dev origins (never '*'),
# which forces a proper prod configuration but doesn't break local development.
_cors_raw = os.environ.get('CORS_ORIGINS', '').strip()
if _cors_raw and _cors_raw != '*':
    _cors_origins = [o.strip() for o in _cors_raw.split(',') if o.strip() and o.strip() != '*']
else:
    _frontend = os.environ.get('FRONTEND_URL', '').strip()
    _public_app = os.environ.get('PUBLIC_APP_URL', '').strip()
    _cors_origins = [o for o in [_frontend, _public_app, 'http://localhost:3000', 'http://127.0.0.1:3000'] if o]
    # De-duplicate while preserving order
    _seen = set()
    _cors_origins = [o for o in _cors_origins if not (o in _seen or _seen.add(o))]
if not _cors_origins:
    # Absolute last resort: refuse wildcard, keep dev localhost only.
    _cors_origins = ['http://localhost:3000']
    logger.error("[SECURITY] CORS_ORIGINS not configured. Refusing wildcard '*'. "
                 "Falling back to localhost only — configure CORS_ORIGINS or FRONTEND_URL in production!")
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=_cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
logger.info(f"[SECURITY] CORS origins: {_cors_origins}")

# Security headers (S7)
app.add_middleware(SecurityHeadersMiddleware)

app.state.limiter = limiter
# No SlowAPIMiddleware: it serves default limits, and there are none (default_limits=[]). The limits are on the
# endpoints themselves (@limiter.limit). The middleware compared every request with all ~970 routes a second time.

@app.exception_handler(RateLimitExceeded)
async def _rate_limit_handler(request, exc):
    return _SAJSONResponse(
        status_code=429,
        content={"detail": "Слишком много запросов. Попробуйте чуть позже."},
    )

@app.exception_handler(_PyMongoError)
async def _mongo_error_handler(request, exc):
    logger.error(f"MongoDB unavailable ({type(exc).__name__}): {exc}")
    return _SAJSONResponse(
        status_code=503,
        content={"detail": "База данных временно недоступна. Повторите попытку через несколько секунд."},
    )


app.add_middleware(AdminAuditLogMiddleware)
app.add_middleware(Admin2FAGateMiddleware)
app.add_middleware(AuthCookieMiddleware)
app.add_middleware(CSRFMiddleware)


app.add_middleware(ClientDisconnectGuardMiddleware)
app.add_middleware(_ClientIPMiddleware)
app.add_middleware(OverloadMiddleware)        # the outermost: a queue when too much comes at once, and the clock


# F33: global exception handler — hide stack traces from clients while still
# logging them server-side. HTTPException is handled by FastAPI natively and
# preserves its own detail message; anything else becomes a generic 500.
@app.exception_handler(Exception)
async def _generic_exception_handler(request: Request, exc: Exception):
    # IMPORTANT: never `raise` from inside an exception handler. Under Python
    # 3.12 + anyio, re-raising here propagates back through the BaseHTTPMiddleware
    # stack (AuthCookie/CSRF/Admin2FA/…) as an ExceptionGroup, which corrupts the
    # response iterator and surfaces a misleading `RuntimeError: No response
    # returned`. Instead we always return a valid Response.
    from fastapi import HTTPException as _HTTPException
    from starlette.exceptions import HTTPException as _SHTTPException
    if isinstance(exc, (_HTTPException, _SHTTPException)):
        # Preserve the original status code / detail / headers of the HTTPException.
        detail = getattr(exc, "detail", None)
        if detail is None:
            detail = "error"
        return _SAJSONResponse(
            status_code=exc.status_code,
            content={"detail": detail},
            headers=getattr(exc, "headers", None) or None,
        )
    logger.exception(
        "Unhandled exception",
        extra={"path": str(request.url.path), "method": request.method},
    )
    return _SAJSONResponse(
        status_code=500,
        content={"detail": "internal error"},
    )
