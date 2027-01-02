"""TON Connect manifest and icon: what a wallet shows when it connects."""
import os

from fastapi import APIRouter, Request

from api.base import ROOT_DIR

root = APIRouter()


# ---- TON Connect manifest (dynamic) ----
# Wallets fetch this URL to get app metadata. We respond with the origin
# derived from the actual request, so it works on any preview/production host.


@root.get("/api/tonconnect-manifest.json")
@root.head("/api/tonconnect-manifest.json")
@root.get("/api/tonconnect-manifest-v2.json")
@root.head("/api/tonconnect-manifest-v2.json")
@root.get("/api/tonconnect-manifest-v3.json")
@root.head("/api/tonconnect-manifest-v3.json")
@root.get("/api/tonconnect-manifest-v4.json")
@root.head("/api/tonconnect-manifest-v4.json")
@root.get("/api/tonconnect-manifest-v5.json")
@root.head("/api/tonconnect-manifest-v5.json")
@root.get("/api/tonconnect-manifest-v6.json")
@root.head("/api/tonconnect-manifest-v6.json")
async def tonconnect_manifest(request: Request):
    """Return TON Connect manifest with origin matched to the requesting host."""
    # Determine outward-facing origin (respect proxy headers like X-Forwarded-Proto/Host)
    forwarded_proto = request.headers.get("x-forwarded-proto")
    forwarded_host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    scheme = forwarded_proto or request.url.scheme or "https"
    host = forwarded_host or request.url.netloc
    origin = f"{scheme}://{host}"
    # Wallets render iconUrl directly. Spec requires:
    # • PNG/JPG (no SVG/ICO) • ≥ 180×180 • square • no alpha transparency.
    # • Edge-to-edge content — wallets apply their own rounded-corner mask, so
    #   any dark margins in the PNG show up as ugly black corners on top of
    #   their preview circle.
    # `tonconnect-icon-v2.png` is the cleaned-up 1024×1024 RGB version with
    # the gradient filling all four corners.
    # Serve the icon from the backend `/api/` path (guaranteed to route to the
    # backend on every deployment). Relying on the frontend static host for
    # `/tonconnect-icon-v2.png` was fragile — some SPA/nginx setups answered
    # that path with `index.html`, so the wallet saw a broken image. The
    # backend endpoint below always returns the real PNG with the right
    # content-type, so the project icon shows up in the TON Connect dialog.
    # Telegram Wallet pre-validates iconUrl with a HEAD request — the manifest
    # and icon routes therefore accept both GET and HEAD (405 on HEAD made the
    # wallet render a broken image while OKX/Tonkeeper, which only GET, worked).
    from fastapi.responses import JSONResponse
    return JSONResponse(
        {
            "url": origin,
            "name": "GRAM CITY",
            "iconUrl": f"{origin}/api/tonconnect-icon-v3.png",
            "termsOfUseUrl": f"{origin}/terms",
            "privacyPolicyUrl": f"{origin}/privacy",
        },
        headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=300"},
    )


@root.get("/api/tonconnect-icon.png")
@root.head("/api/tonconnect-icon.png")
@root.get("/api/tonconnect-icon-v2.png")
@root.head("/api/tonconnect-icon-v2.png")
@root.get("/api/tonconnect-icon-v3.png")
@root.head("/api/tonconnect-icon-v3.png")
async def tonconnect_icon():
    """Serve the TON Connect project icon (favicon_512.png, 512×512 RGB) directly
    from the backend. Supports HEAD so wallets that pre-validate the asset
    (Telegram Wallet) accept it."""
    from fastapi.responses import FileResponse
    base = str(ROOT_DIR)
    for name in ("tonconnect-icon-gramcity.png", "favicon_512.png", "tonconnect-icon-favicon.png", "tonconnect-icon.png"):
        p = os.path.join(base, "static", name)
        if os.path.exists(p):
            return FileResponse(
                p,
                media_type="image/png",
                headers={
                    "Cache-Control": "public, max-age=86400",
                    "Access-Control-Allow-Origin": "*",
                    "Cross-Origin-Resource-Policy": "cross-origin",
                },
            )
    # Last-resort: the copy shipped with the frontend build.
    fp = os.path.join(base, "..", "frontend", "public", "favicon_512.png")
    return FileResponse(fp, media_type="image/png", headers={"Access-Control-Allow-Origin": "*"})
