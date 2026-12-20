"""Доставка по контрактам: a contract delivery is a truck that drives along the island's roads.

At the contract's clearing the money moves as before, the goods leave the supplier's warehouse and go on the road:
a SHIPMENT drives from the supplier's business to the buyer's business along the real streets of the map (every tile
that is not a lot and not a park is a road). It arrives after `tiles × min_per_tile` minutes (clamped), then the goods
land in the buyer's warehouse (whatever fits; the rest waits at the gate until there is room).

  • Blackout (only when the admin starts one; by default the city is lit): a dark district's streets take ×1.5 as long —
    the truck keeps driving, slower, and its arrival time moves on accordingly.
  • Paid speed-up: the buyer or the supplier can make a truck arrive NOW for `speedup_city_per_min` $CITY per minute
    that is left (at least `speedup_min_fee`). The money goes to the project's treasury (ledger kind delivery_speedup).
  • Map: the buyer and the supplier see their truck AND its road; everybody else sees only the trucks moving
    (no road). The client gets departed/arrives + the road's corner points and moves the truck itself — no polling of
    positions, no load on the server or the map.
  • A business whose every input is covered by active contracts runs its shifts by itself (auto-shift).

Collections: shipments. Settings: admin_settings type "deliveries".
"""
from __future__ import annotations

import logging
import math
import uuid
import heapq
from collections import deque
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

CITY = 1000.0
LANGS = ("ru", "en", "es", "zh", "fr", "de", "ja", "ko", "id")

DEFAULTS: Dict[str, Any] = {
    "enabled": True,
    "min_per_tile": 3.0,         # minutes a truck needs for one road tile
    "min_minutes": 10,
    "max_minutes": 240,
    "speedup_enabled": True,
    "speedup_city_per_min": 2.0,  # $CITY per minute left
    "speedup_min_fee": 10.0,
    "blackout_delays": True,     # a blackout (started by the admin) slows trucks on dark streets
    "blackout_slowdown": 1.5,    # …a dark tile takes this many times longer; the truck keeps driving
    "others_on_map": 60,         # how many trucks of other players a map shows at most
    "auto_shift": True,
    "gate_spoilage": True,       # goods waiting at the gate spoil like the warehouse overflow (warehouse_spoilage.over_pct)
    "gate_max_days": 14,         # …and are written off after this many days at the gate (UTC timestamps, player online or not)
}
NUM = {"min_per_tile": (0.1, 60), "min_minutes": (0, 1440), "max_minutes": (1, 2880), "speedup_city_per_min": (0, 100000),
       "speedup_min_fee": (0, 1000000), "others_on_map": (0, 500), "blackout_slowdown": (1, 5), "gate_max_days": (1, 90)}
BOOL = ("enabled", "speedup_enabled", "blackout_delays", "auto_shift", "gate_spoilage")
OPEN = ("in_transit", "waiting_room")

T = {
    "arr_t": {"ru": "🚚 Груз прибыл", "en": "🚚 Cargo arrived", "es": "🚚 Llegó la carga", "zh": "🚚 货物已到达", "fr": "🚚 Cargaison arrivée",
              "de": "🚚 Ladung angekommen", "ja": "🚚 荷物が到着", "ko": "🚚 화물 도착", "id": "🚚 Muatan tiba"},
    "arr_m": {"ru": "{qty} {res} от @{seller} — на складе.", "en": "{qty} {res} from @{seller} is in your warehouse.",
              "es": "{qty} {res} de @{seller} ya está en tu almacén.", "zh": "来自 @{seller} 的 {qty} 个{res}已入库。",
              "fr": "{qty} {res} de @{seller} est dans votre entrepôt.", "de": "{qty} {res} von @{seller} ist im Lager.",
              "ja": "@{seller} からの{res} {qty} 個が倉庫に入りました。", "ko": "@{seller}의 {res} {qty}개가 창고에 들어왔습니다.",
              "id": "{qty} {res} dari @{seller} sudah di gudangmu."},
    "room_t": {"ru": "📦 Груз ждёт у ворот", "en": "📦 Cargo is waiting at the gate", "es": "📦 La carga espera en la puerta",
               "zh": "📦 货物在门口等待", "fr": "📦 La cargaison attend au portail", "de": "📦 Ladung wartet am Tor",
               "ja": "📦 荷物が門で待っています", "ko": "📦 화물이 문 앞에서 대기 중", "id": "📦 Muatan menunggu di gerbang"},
    "room_m": {"ru": "{qty} {res} от @{seller} не помещаются на склад. Освободите место — груз разгрузится сам.",
               "en": "{qty} {res} from @{seller} don't fit in the warehouse. Free some room — it unloads by itself.",
               "es": "{qty} {res} de @{seller} no caben en el almacén. Libera espacio y se descargará solo.",
               "zh": "来自 @{seller} 的 {qty} 个{res}放不进仓库。腾出空间后会自动卸货。",
               "fr": "{qty} {res} de @{seller} ne rentrent pas dans l’entrepôt. Libérez de la place — le déchargement se fera seul.",
               "de": "{qty} {res} von @{seller} passen nicht ins Lager. Mach Platz — sie werden von selbst entladen.",
               "ja": "@{seller} からの{res} {qty} 個が倉庫に入りません。空きを作れば自動で荷下ろしされます。",
               "ko": "@{seller}의 {res} {qty}개가 창고에 들어가지 않습니다. 공간을 비우면 자동으로 하역됩니다.",
               "id": "{qty} {res} dari @{seller} tidak muat di gudang. Kosongkan tempat — akan dibongkar sendiri."},
    "rule": {"ru": " У ворот груз портится как излишек склада (−{pct}% в сутки) и через {days} дн. списывается.",
             "en": " At the gate the cargo spoils like warehouse overflow (−{pct}% a day) and is written off after {days} days.",
             "es": " En la puerta la carga se estropea como el excedente del almacén (−{pct}% al día) y se da de baja a los {days} días.",
             "zh": " 门口的货物会像仓库溢出部分一样变质（每天 −{pct}%），{days} 天后报废。",
             "fr": " Au portail, la cargaison se gâte comme le surplus de l’entrepôt (−{pct}% par jour) et est perdue après {days} jours.",
             "de": " Am Tor verdirbt die Ladung wie der Lagerüberschuss (−{pct}% pro Tag) und wird nach {days} Tagen abgeschrieben.",
             "ja": " 門の荷物は倉庫の超過分と同じく劣化し（1日 −{pct}%）、{days} 日後に廃棄されます。",
             "ko": " 문 앞의 화물은 창고 초과분처럼 상합니다(하루 −{pct}%). {days}일 후 폐기됩니다.",
             "id": " Di gerbang muatan rusak seperti kelebihan gudang (−{pct}% per hari) dan dihapus setelah {days} hari."},
    "spoil_t": {"ru": "📦 Груз у ворот портится", "en": "📦 Cargo at the gate is spoiling", "es": "📦 La carga en la puerta se estropea",
                "zh": "📦 门口的货物正在变质", "fr": "📦 La cargaison au portail se gâte", "de": "📦 Ladung am Tor verdirbt",
                "ja": "📦 門の荷物が劣化しています", "ko": "📦 문 앞 화물이 상하고 있습니다", "id": "📦 Muatan di gerbang rusak"},
    "spoil_m": {"ru": "Испортилось {qty} {res} от @{seller}. Освободите место на складе, чтобы груз разгрузился.",
                "en": "{qty} {res} from @{seller} spoiled. Free some warehouse room so the cargo can unload.",
                "es": "Se estropearon {qty} {res} de @{seller}. Libera espacio en el almacén para descargar.",
                "zh": "来自 @{seller} 的 {qty} 个{res}已变质。请腾出仓库空间以便卸货。",
                "fr": "{qty} {res} de @{seller} se sont gâtés. Libérez de la place pour décharger.",
                "de": "{qty} {res} von @{seller} sind verdorben. Mach Platz im Lager, damit entladen wird.",
                "ja": "@{seller} からの{res} {qty} 個が劣化しました。倉庫に空きを作ってください。",
                "ko": "@{seller}의 {res} {qty}개가 상했습니다. 하역하려면 창고 공간을 비우세요.",
                "id": "{qty} {res} dari @{seller} rusak. Kosongkan gudang agar muatan dibongkar."},
    "gone_t": {"ru": "📦 Груз у ворот списан", "en": "📦 Cargo at the gate written off", "es": "📦 Carga en la puerta dada de baja",
               "zh": "📦 门口的货物已报废", "fr": "📦 Cargaison au portail perdue", "de": "📦 Ladung am Tor abgeschrieben",
               "ja": "📦 門の荷物が廃棄されました", "ko": "📦 문 앞 화물이 폐기되었습니다", "id": "📦 Muatan di gerbang dihapus"},
    "gone_m": {"ru": "{qty} {res} от @{seller} пролежали у ворот слишком долго и списаны.",
               "en": "{qty} {res} from @{seller} waited at the gate too long and were written off.",
               "es": "{qty} {res} de @{seller} esperaron demasiado en la puerta y se dieron de baja.",
               "zh": "来自 @{seller} 的 {qty} 个{res}在门口停留过久，已报废。",
               "fr": "{qty} {res} de @{seller} ont attendu trop longtemps au portail et sont perdus.",
               "de": "{qty} {res} von @{seller} warteten zu lange am Tor und wurden abgeschrieben.",
               "ja": "@{seller} からの{res} {qty} 個は門で長く待ちすぎたため廃棄されました。",
               "ko": "@{seller}의 {res} {qty}개가 문 앞에 너무 오래 있어 폐기되었습니다.",
               "id": "{qty} {res} dari @{seller} terlalu lama di gerbang dan dihapus."},
    "open": {"ru": "Контракты", "en": "Contracts", "es": "Contratos", "zh": "合同", "fr": "Contrats", "de": "Verträge", "ja": "契約",
             "ko": "계약", "id": "Kontrak"},
}


class DeliveryError(Exception):
    def __init__(self, code: str, **extra):
        super().__init__(code)
        self.code = code
        self.extra = extra


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(d: Optional[datetime] = None) -> str:
    return (d or _now()).isoformat()


def _dt(v) -> Optional[datetime]:
    if not v:
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _lang(u: Optional[dict]) -> str:
    lg = ((u or {}).get("language") or "en")[:2]
    return lg if lg in LANGS else "en"


def tr(key: str, lang: str, **kw) -> str:
    t = T[key].get(lang) or T[key]["en"]
    try:
        return t.format(**kw)
    except (KeyError, IndexError):
        return t


def res_name(r: str, lang: str) -> str:
    try:
        from wiki_content.effects import RES
        x = RES.get(r) or {}
        return x.get(lang) or x.get("en") or r
    except Exception:  # noqa: BLE001
        return r


async def get_settings(db) -> Dict[str, Any]:
    doc = await db.admin_settings.find_one({"type": "deliveries"}, {"_id": 0}) or {}
    s = dict(DEFAULTS)
    s.update({k: v for k, v in doc.items() if k in DEFAULTS})
    return s


async def save_settings(db, body: Dict[str, Any]) -> Dict[str, Any]:
    s = await get_settings(db)
    for k, (lo, hi) in NUM.items():
        if k in body and body[k] not in (None, ""):
            v = float(body[k])
            if not lo <= v <= hi:
                raise ValueError(k)
            s[k] = int(v) if k in ("min_minutes", "max_minutes", "others_on_map", "gate_max_days") else v
    for k in BOOL:
        if k in body:
            s[k] = bool(body[k])
    if s["min_minutes"] > s["max_minutes"]:
        raise ValueError("min_minutes")
    await db.admin_settings.update_one({"type": "deliveries"}, {"$set": {**s, "type": "deliveries"}}, upsert=True)
    return s


async def ensure_indexes(db) -> None:
    try:
        await db.shipments.create_index("id", unique=True)
        await db.shipments.create_index([("status", 1), ("arrives_at", 1)])
        await db.shipments.create_index("buyer_id")
        await db.shipments.create_index("seller_id")
        await db.shipments.create_index("contract_id")
    except Exception as e:  # noqa: BLE001
        logger.debug(f"shipments indexes: {e}")


# ───────────────────────────── the road graph ─────────────────────────────
@lru_cache(maxsize=1)
def _roads() -> Dict[str, Any]:
    """Road tiles of the island (not a lot, not a park), each with the district it belongs to (the nearest lot's)."""
    from city_island import load_layout
    lay = load_layout()
    n = int(lay["grid"])
    cover, slots = {}, {}
    for s in lay["slots"]:
        slots[(s["x"], s["y"])] = s
        for i in range(s["w"]):
            for j in range(s["h"]):
                cover[(s["x"] + i, s["y"] + j)] = s
    parks = {tuple(p) if isinstance(p, (list, tuple)) else tuple(int(v) for v in str(p).split(",")) for p in lay["parks"]}
    road = {(x, y) for x in range(n) for y in range(n) if (x, y) not in cover and (x, y) not in parks}
    centres = [((s["x"] + s["w"] / 2.0, s["y"] + s["h"] / 2.0), int(s["district"])) for s in lay["slots"]]
    dist = {}
    for (x, y) in road:
        best, bd = None, 1e9
        for (cx, cy), d in centres:
            dd = (cx - x - 0.5) ** 2 + (cy - y - 0.5) ** 2
            if dd < bd:
                bd, best = dd, d
        dist[(x, y)] = best or 1
    return {"n": n, "road": road, "slots": slots, "district": dist}


def _gates(x: int, y: int, w: int, h: int) -> List[Tuple[int, int]]:
    """Road tiles touching a lot (where a truck can stop)."""
    R = _roads()["road"]
    out = []
    for i in range(-1, w + 1):
        for j in range(-1, h + 1):
            inside = 0 <= i < w and 0 <= j < h
            corner = (i in (-1, w)) and (j in (-1, h))
            if inside or corner:
                continue
            p = (x + i, y + j)
            if p in R:
                out.append(p)
    if out:
        return out
    # a lot inside a block (only other lots / parks around it): its gate is the nearest street
    n = _roads()["n"]
    start = [(x + i, y + j) for i in range(w) for j in range(h)]
    seen = set(start)
    q = deque((p, 0) for p in start)
    best = None
    while q:
        p, dd = q.popleft()
        if best is not None and dd > best:
            break
        for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nb = (p[0] + d[0], p[1] + d[1])
            if nb in seen or not (0 <= nb[0] < n and 0 <= nb[1] < n):
                continue
            seen.add(nb)
            if nb in R:
                best = dd + 1
                out.append(nb)
            else:
                q.append((nb, dd + 1))
    return out


def _corners(path: List[Tuple[int, int]]) -> List[List[int]]:
    """Keep only the points where the road turns (a short list for the client)."""
    if len(path) <= 2:
        return [list(p) for p in path]
    out = [list(path[0])]
    for a, b, c in zip(path, path[1:], path[2:]):
        if (b[0] - a[0], b[1] - a[1]) != (c[0] - b[0], c[1] - b[1]):
            out.append(list(b))
    out.append(list(path[-1]))
    return out


@lru_cache(maxsize=4096)
def road_between(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int]) -> Dict[str, Any]:
    """The shortest street route from lot `a` (x, y, w, h) to lot `b`: {tiles, corners, districts}."""
    R = _roads()
    src, dst = _gates(*a), set(_gates(*b))
    if not src or not dst:
        ax, ay, bx, by = a[0], a[1], b[0], b[1]
        tiles = abs(ax - bx) + abs(ay - by)
        return {"tiles": max(1, tiles), "corners": [[ax, ay], [bx, ay], [bx, by]], "districts": []}
    # shortest by tiles, and among equally short ones the one with the fewest turns: a truck follows the street
    # instead of zig-zagging across a square (a turn costs a little, never a longer road)
    TURN = 0.01
    best = {}
    heap = []
    for p0 in src:
        best[(p0, None)] = 0.0
        heapq.heappush(heap, (0.0, p0, None))
    prev = {}
    end = None
    while heap:
        c, p, d0 = heapq.heappop(heap)
        if c > best.get((p, d0), 1e18):
            continue
        if p in dst:
            end = (p, d0)
            break
        for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nb = (p[0] + d[0], p[1] + d[1])
            if nb not in R["road"]:
                continue
            nc = c + 1.0 + (TURN if d0 is not None and d != d0 else 0.0)
            if nc < best.get((nb, d), 1e18):
                best[(nb, d)] = nc
                prev[(nb, d)] = (p, d0)
                heapq.heappush(heap, (nc, nb, d))
    if end is None:
        return {"tiles": abs(a[0] - b[0]) + abs(a[1] - b[1]), "corners": [[a[0], a[1]], [b[0], b[1]]], "districts": []}
    path = []
    st = end
    while st is not None:
        path.append(st[0])
        st = prev.get(st)
    path.reverse()
    seen, dists = set(), []
    for p in path:
        d = R["district"].get(p)
        if d and d not in seen:
            seen.add(d)
            dists.append(d)
    return {"tiles": len(path), "corners": _corners(path), "districts": dists}


def _pack(corners: List[List[int]]) -> List[str]:
    """Road points as "x,y" strings: portable (some Mongo-compatible stores reject nested arrays) and compact."""
    return [f"{int(x)},{int(y)}" for x, y in corners]


def _unpack(v) -> List[List[int]]:
    out = []
    for p in v or []:
        if isinstance(p, str):
            x, y = p.split(",")
            out.append([int(x), int(y)])
        elif isinstance(p, (list, tuple)) and len(p) == 2:
            out.append([int(p[0]), int(p[1])])
    return out


def _lot_of(b: Dict[str, Any]) -> Optional[Tuple[int, int, int, int]]:
    if not b or b.get("x") is None or b.get("y") is None:
        return None
    s = _roads()["slots"].get((int(b["x"]), int(b["y"])))
    fp = b.get("footprint") or {}
    w = (s or {}).get("w") or fp.get("w") or 1
    h = (s or {}).get("h") or fp.get("h") or 1
    return (int(b["x"]), int(b["y"]), int(w), int(h))


@lru_cache(maxsize=4096)
def _path_of(corners: Tuple[Tuple[int, int], ...]) -> Tuple[Tuple[int, int], ...]:
    """The road tiles again from its turning points (each leg is straight along one axis)."""
    if not corners:
        return ()
    out = [corners[0]]
    for (ax, ay), (bx, by) in zip(corners, corners[1:]):
        dx, dy = (bx > ax) - (bx < ax), (by > ay) - (by < ay)
        x, y = ax, ay
        while (x, y) != (bx, by):
            x, y = x + dx, y + dy
            out.append((x, y))
            if len(out) > 10000:
                break
    return tuple(out)


def _tile_districts(sh: Dict[str, Any]) -> List[Optional[int]]:
    path = _path_of(tuple(tuple(p) for p in _unpack(sh.get("corners"))))
    D = _roads()["district"]
    return [D.get(p) for p in path]


def minutes_for(tiles: int, s: Dict[str, Any]) -> int:
    return int(max(s["min_minutes"], min(s["max_minutes"], math.ceil(tiles * float(s["min_per_tile"])))))


async def _business_for(db, user_id: str, resource: str, want: str) -> Optional[Dict[str, Any]]:
    """want='produce' → the supplier's business making the resource; 'consume' → the buyer's business eating it."""
    from business_config import BUSINESSES, BUSINESS_KEY_MAP, get_consumption_breakdown
    best, score = None, -1.0
    async for b in db.businesses.find({"owner": user_id}, {"_id": 0}):
        t = BUSINESS_KEY_MAP.get(b.get("business_type"), b.get("business_type"))
        if want == "produce":
            sc = float(b.get("level") or 0) if (BUSINESSES.get(t) or {}).get("produces") == resource else -1
        else:
            sc = float((get_consumption_breakdown(t, int(b.get("level") or 1)) or {}).get(resource, 0) or 0)
        if sc > score or best is None:
            best, score = b, sc
    return best


# ───────────────────────────── dispatch / arrive ─────────────────────────────
async def dispatch(db, contract: Dict[str, Any], qty: float, now: Optional[datetime] = None, *,
                   session=None, notify: bool = True) -> Optional[Dict[str, Any]]:
    """The goods have left the supplier (tenders clearing took them). Put them on the road to the buyer.
    Returns the shipment — or None when deliveries are off (the caller then credits the buyer at once)."""
    s = await get_settings(db)
    if not s.get("enabled"):
        return None
    now = now or _now()
    res = contract["resource_type"]
    sb = await _business_for(db, contract["seller_id"], res, "produce")
    bb = await _business_for(db, contract["buyer_id"], res, "consume")
    a, b = _lot_of(sb), _lot_of(bb)
    if a and b:
        road = road_between(a, b)
    else:
        road = {"tiles": 20, "corners": [], "districts": []}
    mins = minutes_for(road["tiles"], s)
    sh = {
        "id": str(uuid.uuid4()), "contract_id": contract["id"], "resource": res, "qty": float(qty), "qty_left": float(qty),
        "seller_id": contract["seller_id"], "buyer_id": contract["buyer_id"],
        "seller_name": contract.get("seller_username"), "buyer_name": contract.get("buyer_username"),
        "from": list(a) if a else None, "to": list(b) if b else None, "from_biz": (sb or {}).get("id"), "to_biz": (bb or {}).get("id"),
        "corners": _pack(road["corners"]), "districts": road["districts"], "tiles": road["tiles"], "minutes": mins,
        "departed_at": _iso(now), "arrives_at": _iso(now + timedelta(minutes=mins)), "status": "in_transit",
        "dark": False, "slow": False, "delayed_min": 0, "speedup_paid_city": 0.0, "created_at": _iso(now),
        "pos": 0.0, "pos_n": len(_path_of(tuple(tuple(p) for p in road["corners"]))) or max(1, int(road["tiles"])), "tick_at": _iso(now),
    }
    await db.shipments.insert_one(dict(sh), session=session)
    if notify and session is None:
        await _ws(sh, "shipment_departed")
    return sh


async def _ws(sh: Dict[str, Any], kind: str) -> None:
    try:
        from core.websocket import manager
        msg = {"type": kind, "shipment_id": sh["id"], "contract_id": sh.get("contract_id")}
        await manager.send_personal(msg, sh["buyer_id"])
        await manager.send_personal(msg, sh["seller_id"])
    except Exception:  # noqa: BLE001
        pass


async def _notify(db, sh: Dict[str, Any], kt: str, km: str, qty: float, priority: str = "info",
                  extra: Optional[Tuple[str, Dict[str, Any]]] = None) -> None:
    try:
        u = await db.users.find_one({"id": sh["buyer_id"]}, {"_id": 0})
        if not u:
            return
        lang = _lang(u)
        from core.notify import notify_user
        message = tr(km, lang, qty=int(round(qty)), res=res_name(sh["resource"], lang), seller=sh.get("seller_name") or "—")
        if extra:
            message += tr(extra[0], lang, **extra[1])
        await notify_user(db, u, title=tr(kt, lang), message=message,
                          type_key="delivery", priority=priority,
                          payload={"shipment_id": sh["id"], "open_path": "/trading?tab=operations", "open_label": tr("open", lang)},
                          pretranslated=True, telegram=False)
    except Exception as e:  # noqa: BLE001
        logger.debug(f"delivery notify: {e}")


def _left_filter(sh: Dict[str, Any]) -> Dict[str, Any]:
    """Compare-and-set on the cargo left as it was read (legacy shipments have no qty_left)."""
    return {"qty_left": sh["qty_left"]} if "qty_left" in sh else {"qty_left": {"$exists": False}}


async def _unload(db, sh: Dict[str, Any], now: datetime) -> str:
    """Put what fits into the buyer's warehouse; the rest waits at the gate.

    ТЗ L4: idempotent and atomic. The shipment's qty_left is compare-and-set against the value read and the
    warehouse $inc happens in the SAME transaction, so a speed-up racing the tick (or a repeated call)
    unloads the cargo once; a loser of the race only reports the shipment's current status."""
    from core import atomic, warehouse as wh
    buyer = await db.users.find_one({"id": sh["buyer_id"]}, {"_id": 0})
    if not buyer:
        await db.shipments.update_one({"id": sh["id"], "status": {"$in": list(OPEN)}},
                                      {"$set": {"status": "lost", "closed_at": _iso(now)}})
        return "lost"
    left = float(sh.get("qty_left", sh["qty"]))
    room = max(0.0, float(await wh.room_for(db, buyer, sh["resource"])))
    put = min(left, math.floor(room) if room < left else left)
    rest = round(left - put, 6)
    delivered = rest <= 1e-9
    patch = {"status": "delivered", "qty_left": 0, "delivered_at": _iso(now)} if delivered else \
        {"status": "waiting_room", "qty_left": rest, "waiting_since": sh.get("waiting_since") or _iso(now)}

    async def work(store):
        moved = await store.shipments.update_one(
            {"id": sh["id"], "status": {"$in": list(OPEN)}, **_left_filter(sh)},
            {"$set": patch, "$inc": {"unloads": 1}})
        if not moved.modified_count:
            return False
        if put > 0:
            await store.users.update_one({"id": sh["buyer_id"]}, {"$inc": {f"resources.{sh['resource']}": put}})
            await store.resource_transactions.insert_one({
                "_id": f"unload:{sh['id']}:{left:g}", "type": "delivery_unload", "user_id": sh["buyer_id"],
                "shipment_id": sh["id"], "resource_type": sh["resource"], "amount": put, "created_at": _iso(now)})
        return True

    if not await atomic.run(db, work):
        cur = await db.shipments.find_one({"id": sh["id"]}, {"_id": 0, "status": 1})
        return (cur or {}).get("status") or "lost"
    if delivered:
        await _notify(db, sh, "arr_t", "arr_m", sh["qty"])
        await _ws(sh, "shipment_arrived")
        return "delivered"
    if sh.get("status") != "waiting_room":
        s = await get_settings(db)
        extra = None
        if s.get("gate_spoilage"):
            import warehouse_spoilage
            pct = (await warehouse_spoilage.get_settings(db)).get("over_pct")
            extra = ("rule", {"pct": f"{float(pct):g}", "days": int(s.get("gate_max_days") or 14)})
        await _notify(db, sh, "room_t", "room_m", rest, priority="warning", extra=extra)
        await _ws(sh, "shipment_waiting")
    return "waiting_room"


async def _age_gate(db, sh: Dict[str, Any], now: datetime, s: Dict[str, Any]) -> Dict[str, Any]:
    """ТЗ L4: cargo waiting at the gate is not a free endless warehouse. By UTC timestamps (the player may be
    offline): every whole day at the gate it loses the warehouse OVERFLOW share (warehouse_spoilage.over_pct,
    at least min_units, whole units; tier-3 and tutorial goods don't spoil — the same rule as the warehouse),
    and after gate_max_days it is written off. Every loss is journalled (resource_transactions). Returns the
    shipment as it is now."""
    if not s.get("gate_spoilage") or sh.get("status") != "waiting_room":
        return sh
    since = _dt(sh.get("waiting_since"))
    if not since:
        return sh
    left = float(sh.get("qty_left", sh["qty"]) or 0)
    res = sh["resource"]
    max_days = int(s.get("gate_max_days") or 14)
    if now - since >= timedelta(days=max_days):
        patch = {"status": "expired", "qty_left": 0, "closed_at": _iso(now), "expired_qty": left}
        moved = await db.shipments.update_one({"id": sh["id"], "status": "waiting_room", **_left_filter(sh)}, {"$set": patch})
        if moved.modified_count:
            if left > 0:
                await db.resource_transactions.insert_one({
                    "_id": f"gate_expired:{sh['id']}", "type": "gate_expired", "user_id": sh["buyer_id"],
                    "shipment_id": sh["id"], "resource_type": res, "amount": -left, "created_at": _iso(now)})
            await _notify(db, sh, "gone_t", "gone_m", left, priority="warning")
            return {**sh, **patch}
        return await db.shipments.find_one({"id": sh["id"]}, {"_id": 0}) or sh
    aged = _dt(sh.get("gate_aged_at")) or since
    days = int((now - aged).total_seconds() // 86400)
    if days < 1 or left <= 0:
        return sh
    from business_config import RESOURCE_TYPES
    import warehouse_spoilage
    cfg = await warehouse_spoilage.get_settings(db)
    spoils = not str(res).endswith("_tutorial") and int((RESOURCE_TYPES.get(res) or {}).get("tier", 1) or 1) < 3
    rest = left
    if spoils:
        for _ in range(days):
            loss = max(float(cfg.get("min_units") or 0), math.floor(rest * float(cfg.get("over_pct") or 0) / 100.0 + 1e-9))
            rest = max(0.0, rest - min(rest, float(math.floor(loss + 1e-9))))
    lost = round(left - rest, 6)
    patch = {"gate_aged_at": _iso(aged + timedelta(days=days)), "qty_left": round(rest, 6)}
    if rest <= 1e-9:
        patch.update(status="expired", qty_left=0, closed_at=_iso(now))
    moved = await db.shipments.update_one(
        {"id": sh["id"], "status": "waiting_room", **_left_filter(sh), "gate_aged_at": sh.get("gate_aged_at")},
        {"$set": patch, "$inc": {"gate_spoiled": lost}})
    if not moved.modified_count:
        return await db.shipments.find_one({"id": sh["id"]}, {"_id": 0}) or sh
    if lost > 0:
        await db.resource_transactions.insert_one({
            "_id": f"gate_spoilage:{sh['id']}:{patch['gate_aged_at']}", "type": "gate_spoilage",
            "user_id": sh["buyer_id"], "shipment_id": sh["id"], "resource_type": res, "amount": -lost,
            "created_at": _iso(now)})
        await _notify(db, sh, "spoil_t", "spoil_m", lost, priority="warning")
    return {**sh, **patch}


async def _dark_districts(db) -> set:
    try:
        import blackout
        ev = await blackout.current(db)
        return {int(d) for d, x in ((ev or {}).get("districts") or {}).items() if not x.get("lit_at")}
    except Exception:  # noqa: BLE001
        return set()


def _drive(sh: Dict[str, Any], dark: set, k: float, now: datetime) -> Dict[str, Any]:
    """Move the truck on by the time since its last tick and work out when it arrives.
    A tile costs base seconds (the trip's minutes spread over its tiles); a tile in a dark district costs k× as long —
    the truck keeps driving, only slower. Returns {pos (tiles done), n, arrives_at, dark (on a dark tile now),
    slow (a dark tile still ahead), delayed_min}."""
    dists = _tile_districts(sh)
    n = len(dists) or max(1, int(sh.get("tiles") or 1))
    dep = _dt(sh.get("departed_at")) or now
    base = max(1.0, float(sh.get("minutes") or 1) * 60.0) / n
    cost = [base * (k if (dists and dists[i] in dark) else 1.0) for i in range(n)]
    pos = sh.get("pos")
    last = _dt(sh.get("tick_at")) or dep
    if pos is None:                                   # a truck from before this model: where it is by its old timetable
        arr0 = _dt(sh.get("arrives_at")) or now
        span = max(1.0, (arr0 - dep).total_seconds())
        pos = n * min(1.0, max(0.0, (last - dep).total_seconds() / span))
    pos = float(pos)
    left = max(0.0, (now - last).total_seconds())
    while left > 1e-9 and pos < n - 1e-9:
        idx = int(pos)
        need = (idx + 1 - pos) * cost[idx]
        if left >= need:
            left -= need
            pos = float(idx + 1)
        else:
            pos += left / cost[idx]
            left = 0.0
    pos = min(float(n), pos)
    idx = min(n - 1, int(pos))
    rest = 0.0 if pos >= n - 1e-9 else (idx + 1 - pos) * cost[idx] + sum(cost[idx + 1:])
    arr = now + timedelta(seconds=rest)
    plain = dep + timedelta(minutes=float(sh.get("minutes") or 0))
    return {"pos": round(pos, 4), "n": n, "arrives_at": arr, "dark": bool(dists) and pos < n and dists[idx] in dark,
            "slow": bool(dists) and any(d in dark for d in dists[idx:]) and pos < n,
            "delayed_min": round(max(float(sh.get("delayed_min") or 0), (arr - plain).total_seconds() / 60.0, 0.0), 1)}


async def tick(db, now: Optional[datetime] = None) -> Dict[str, int]:
    """Every minute: trucks move on (slower on dark streets), trucks that got there unload, goods at the gate retry."""
    s = await get_settings(db)
    now = now or _now()
    out = {"arrived": 0, "waiting": 0, "slow": 0}
    dark = await _dark_districts(db) if s.get("blackout_delays") else set()
    k = float(s.get("blackout_slowdown") or 1.5)
    done = set()                                      # one unload per shipment per tick
    async for sh in db.shipments.find({"status": "in_transit"}, {"_id": 0}).limit(2000):
        d = _drive(sh, dark, k, now)
        upd = {"tick_at": _iso(now), "pos": d["pos"], "pos_n": d["n"], "arrives_at": _iso(d["arrives_at"]), "dark": d["dark"],
               "slow": d["slow"], "delayed_min": d["delayed_min"]}
        if d["slow"]:
            out["slow"] += 1
        await db.shipments.update_one({"id": sh["id"], "status": "in_transit"}, {"$set": upd})
        if d["pos"] >= d["n"] - 1e-6:
            done.add(sh["id"])
            r = await _unload(db, {**sh, **upd}, now)
            out["arrived" if r == "delivered" else "waiting"] += 1
    async for sh in db.shipments.find({"status": "waiting_room"}, {"_id": 0}).limit(500):
        if sh["id"] in done:
            continue
        sh = await _age_gate(db, sh, now, s)
        if sh.get("status") != "waiting_room":
            out["expired"] = out.get("expired", 0) + 1
            continue
        r = await _unload(db, sh, now)
        if r == "delivered":
            out["arrived"] += 1
    return out


# ───────────────────────────── paid speed-up ─────────────────────────────
def speedup_price(sh: Dict[str, Any], s: Dict[str, Any], now: Optional[datetime] = None) -> Optional[float]:
    if not s.get("speedup_enabled") or sh.get("status") != "in_transit":
        return None
    left = max(0.0, ((_dt(sh.get("arrives_at")) or _now()) - (now or _now())).total_seconds() / 60.0)
    if left <= 0.5:
        return None
    return round(max(float(s["speedup_min_fee"]), math.ceil(left) * float(s["speedup_city_per_min"])), 2)


async def speedup(db, user: Dict[str, Any], shipment_id: str) -> Dict[str, Any]:
    """«Доставить сейчас»: the buyer or the supplier pays; the money goes to the project's treasury."""
    s = await get_settings(db)
    sh = await db.shipments.find_one({"id": shipment_id}, {"_id": 0})
    if not sh or user["id"] not in (sh["buyer_id"], sh["seller_id"]):
        raise DeliveryError("not_found")
    now = _now()
    price = speedup_price(sh, s, now)
    if price is None:
        raise DeliveryError("cannot")
    # claim first: two quick taps never pay twice
    claim = await db.shipments.update_one({"id": shipment_id, "status": "in_transit", "speeding": {"$ne": True}}, {"$set": {"speeding": True}})
    if not claim.modified_count:
        raise DeliveryError("cannot")
    from core.balance import debit_user_split
    pay = await debit_user_split(db, {"id": user["id"]}, price / CITY)
    if not pay.get("ok"):
        await db.shipments.update_one({"id": shipment_id}, {"$set": {"speeding": False}})
        raise DeliveryError("no_money", price=price)
    await db.admin_stats.update_one({"type": "treasury"}, {"$inc": {"delivery_speedup_ton": price / CITY, "total_tax": price / CITY}}, upsert=True)
    try:
        import ledger
        await ledger.record(db, "delivery_speedup", price / CITY, real_ton=pay.get("from_real", 0), user_id=user["id"], ref=shipment_id,
                            note="Ускорение доставки")
    except Exception:  # noqa: BLE001
        pass
    await db.transactions.insert_one({"id": str(uuid.uuid4()), "user_id": user["id"], "type": "delivery_speedup", "tx_type": "delivery_speedup",
                                      "amount": -price / CITY, "amount_ton": -price / CITY, "amount_city": -price, "shipment_id": shipment_id,
                                      "resource_type": sh["resource"], "resource_amount": sh["qty"], "status": "completed",
                                      "description": f"Ускорение доставки: {int(sh['qty'])} {res_name(sh['resource'], 'ru')}",
                                      "created_at": _iso(now)})
    await db.shipments.update_one({"id": shipment_id}, {"$set": {"arrives_at": _iso(now), "speeding": False, "dark": False, "slow": False},
                                                        "$inc": {"speedup_paid_city": price}})
    sh = await db.shipments.find_one({"id": shipment_id}, {"_id": 0})
    r = await _unload(db, sh, now)
    return {"ok": True, "paid_city": price, "status": r}


# ───────────────────────────── reads ─────────────────────────────
def _frac(sh: Dict[str, Any]) -> float:
    """How much of the road is behind the truck at `pos_at` (0…1); the client moves it on from there to `arrives_at`."""
    if sh.get("pos") is None:
        return 0.0
    return round(min(1.0, max(0.0, float(sh["pos"]) / max(1, int(sh.get("pos_n") or sh.get("tiles") or 1)))), 4)


def pub(sh: Dict[str, Any], me: Optional[str], s: Dict[str, Any], lang: str, now: datetime, with_road: bool = True) -> Dict[str, Any]:
    side = "in" if sh["buyer_id"] == me else "out" if sh["seller_id"] == me else None
    out = {"id": sh["id"], "contract_id": sh.get("contract_id"), "resource": sh["resource"], "res_name": res_name(sh["resource"], lang),
           "qty": sh["qty"], "qty_left": sh.get("qty_left", sh["qty"]), "status": sh["status"], "side": side,
           "departed_at": sh["departed_at"], "arrives_at": sh["arrives_at"], "minutes": sh.get("minutes"), "dark": bool(sh.get("dark")),
           "slow": bool(sh.get("slow")), "pos": _frac(sh), "pos_at": sh.get("tick_at") or sh["departed_at"],
           "delayed_min": sh.get("delayed_min", 0), "seller_name": sh.get("seller_name"), "buyer_name": sh.get("buyer_name"),
           "from": sh.get("from"), "to": sh.get("to"), "delivered_at": sh.get("delivered_at")}
    if side:
        out["speedup_price"] = speedup_price(sh, s, now)
    if with_road:
        out["corners"] = _unpack(sh.get("corners"))
    return out


async def my_shipments(db, user: Dict[str, Any]) -> Dict[str, Any]:
    s = await get_settings(db)
    now = _now()
    me = user["id"]
    lang = _lang(await db.users.find_one({"id": me}, {"_id": 0, "language": 1}))
    rows = [x async for x in db.shipments.find({"$or": [{"buyer_id": me}, {"seller_id": me}]}, {"_id": 0}).sort("created_at", -1).limit(40)]
    return {"shipments": [pub(x, me, s, lang, now, with_road=False) for x in rows], "server_now": _iso(now),
            "settings": {"speedup_enabled": s["speedup_enabled"], "speedup_city_per_min": s["speedup_city_per_min"],
                         "speedup_min_fee": s["speedup_min_fee"], "blackout_slowdown": s.get("blackout_slowdown", 1.5)}}


async def map_data(db, user: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Trucks on the road. Mine (buyer or supplier) come with their road; the others' trucks come with the road too
    (the client needs it to move the truck along the streets) but the client never draws it."""
    s = await get_settings(db)
    now = _now()
    me = (user or {}).get("id")
    mine, others = [], []
    q = {"status": "in_transit"}
    async for sh in db.shipments.find(q, {"_id": 0}).sort("departed_at", -1).limit(2000):
        if not sh.get("corners"):
            continue
        row = {"id": sh["id"], "corners": _unpack(sh["corners"]), "departed_at": sh["departed_at"], "arrives_at": sh["arrives_at"],
               "pos": _frac(sh), "pos_at": sh.get("tick_at") or sh["departed_at"], "dark": bool(sh.get("dark")),
               "slow": bool(sh.get("slow")), "resource": sh["resource"],
               "from": sh.get("from"), "to": sh.get("to")}            # the two lots: the road is drawn building → building
        if me and me in (sh["buyer_id"], sh["seller_id"]):
            row["side"] = "in" if sh["buyer_id"] == me else "out"
            mine.append(row)
        elif len(others) < int(s["others_on_map"]):
            others.append(row)
    return {"mine": mine, "others": others, "server_now": _iso(now)}


def allocate_feed(contracts: List[Dict[str, Any]], businesses: List[Dict[str, Any]], need_of) -> Dict[str, Dict[str, float]]:
    """ТЗ L5: which businesses an owner's active delivery contracts really feed, and from which contract.

    Each contract's daily amount is reserved ONCE: a business is fed only when its whole daily need can be
    reserved from what is left of the contracts; the reserve is then taken away from the others. A contract
    with an explicit ``business_ids`` list serves only those businesses (they are served first); a contract
    without the list serves the owner's businesses in a fixed order (by id) until its amount runs out.
    Pure and deterministic. Returns {business_id: {contract_id: reserved per day}}."""
    left = {c["id"]: float(c.get("daily_amount") or 0) for c in contracts}
    named = {bid for c in contracts for bid in (c.get("business_ids") or [])}
    order = sorted(businesses, key=lambda b: (b["id"] not in named, str(b["id"])))
    fed: Dict[str, Dict[str, float]] = {}
    for b in order:
        need = {r: float(v) for r, v in (need_of(b) or {}).items() if float(v or 0) > 0}
        if not need:
            continue
        plan: Dict[str, float] = {}
        for res, qty in need.items():
            pool = [c for c in contracts if c.get("resource_type") == res
                    and (not c.get("business_ids") or b["id"] in c["business_ids"])]
            pool.sort(key=lambda c: (not c.get("business_ids"), str(c["id"])))
            want = qty
            for c in pool:
                take = min(want, left[c["id"]] - plan.get(c["id"], 0.0))
                if take > 1e-9:
                    plan[c["id"]] = plan.get(c["id"], 0.0) + take
                    want -= take
                if want <= 1e-9:
                    break
            if want > 1e-9:
                plan = {}
                break
        if plan:
            for cid, qty in plan.items():
                left[cid] -= qty
            fed[b["id"]] = plan
    return fed


async def contract_fed_business_ids(db) -> set:
    """Businesses whose every input is reserved from the owner's active contracts — they run shifts by themselves.
    One contract feeds only as many businesses as its daily amount covers (allocate_feed)."""
    s = await get_settings(db)
    if not s.get("auto_shift"):
        return set()
    per: Dict[str, List[Dict[str, Any]]] = {}
    async for c in db.tender_contracts.find({"status": "ACTIVE"}, {"_id": 0, "id": 1, "buyer_id": 1, "resource_type": 1,
                                                                   "daily_amount": 1, "business_ids": 1}):
        per.setdefault(c["buyer_id"], []).append(c)
    if not per:
        return set()
    from business_config import BUSINESS_KEY_MAP, get_consumption_breakdown

    def need_of(b):
        t = BUSINESS_KEY_MAP.get(b.get("business_type"), b.get("business_type"))
        return get_consumption_breakdown(t, int(b.get("level") or 1)) or {}
    groups: Dict[str, List[Dict[str, Any]]] = {}
    async for b in db.businesses.find({"owner": {"$in": list(per)}}, {"_id": 0, "id": 1, "owner": 1, "business_type": 1, "level": 1}):
        groups.setdefault(b["owner"], []).append(b)
    out = set()
    for owner, group in groups.items():
        out |= set(allocate_feed(per.get(owner, []), group, need_of))
    return out


async def bind_contract(db, uid: str, contract_id: str, business_ids: List[str]) -> Dict[str, Any]:
    """The buyer chooses which of his businesses a delivery contract feeds (empty list — automatic order)."""
    c = await db.tender_contracts.find_one({"id": contract_id, "buyer_id": uid}, {"_id": 0, "id": 1, "resource_type": 1})
    if not c:
        raise DeliveryError("not_found")
    ids = sorted({str(x) for x in (business_ids or [])})[:50]
    if ids:
        from business_config import BUSINESS_KEY_MAP, get_consumption_breakdown
        own = [b async for b in db.businesses.find({"id": {"$in": ids}, "owner": uid},
                                                   {"_id": 0, "id": 1, "business_type": 1, "level": 1})]
        if len(own) != len(ids):
            raise DeliveryError("not_found")
        res = c.get("resource_type")
        for b in own:
            t = BUSINESS_KEY_MAP.get(b.get("business_type"), b.get("business_type"))
            if float((get_consumption_breakdown(t, int(b.get("level") or 1)) or {}).get(res, 0) or 0) <= 0:
                raise DeliveryError("cannot")
    await db.tender_contracts.update_one({"id": contract_id, "buyer_id": uid},
                                         {"$set": {"business_ids": ids}} if ids else {"$unset": {"business_ids": ""}})
    return {"ok": True, "contract_id": contract_id, "business_ids": ids}


async def availability(db, btype: str, level: int, lang: str) -> List[Dict[str, Any]]:
    """Before buying a business: can its raw materials be had? (players who make them, market lots, open tenders)"""
    from business_config import BUSINESSES, BUSINESS_KEY_MAP, get_consumption_breakdown
    t = BUSINESS_KEY_MAP.get(btype, btype)
    out = []
    for r, day in (get_consumption_breakdown(t, int(level or 1)) or {}).items():
        if float(day) <= 0:
            continue
        prods = [k for k, c in BUSINESSES.items() if c.get("produces") == r]
        players = len(await db.businesses.distinct("owner", {"business_type": {"$in": prods}, "level": {"$gte": 1}})) if prods else 0
        lots = await db.market_listings.count_documents({"resource_type": r, "status": "active"})
        out.append({"resource": r, "res_name": res_name(r, lang), "per_day": round(float(day), 1), "players": players,
                    "market_lots": lots, "ok": bool(players or lots)})
    return out


async def admin_state(db) -> Dict[str, Any]:
    now = _now()
    since = _iso(now - timedelta(hours=24))
    st = {"in_transit": await db.shipments.count_documents({"status": "in_transit"}),
          "waiting": await db.shipments.count_documents({"status": "waiting_room"}),
          "delivered_24h": await db.shipments.count_documents({"status": "delivered", "delivered_at": {"$gte": since}})}
    sp24 = mins = n = 0.0
    async for x in db.shipments.find({"created_at": {"$gte": since}}, {"_id": 0, "speedup_paid_city": 1, "minutes": 1}):
        sp24 += float(x.get("speedup_paid_city") or 0)
        mins += float(x.get("minutes") or 0)
        n += 1
    tr_doc = await db.admin_stats.find_one({"type": "treasury"}, {"_id": 0, "delivery_speedup_ton": 1}) or {}
    st.update({"speedup_24h_city": round(sp24, 2), "speedup_total_city": round(float(tr_doc.get("delivery_speedup_ton") or 0) * CITY, 2),
               "avg_minutes": round(mins / n, 1) if n else 0})
    s = await get_settings(db)
    rows = [pub(x, None, s, "ru", now, with_road=False) for x in await db.shipments.find({}, {"_id": 0}).sort("created_at", -1).to_list(100)]
    return {"settings": s, "stats": st, "shipments": rows}


# ───────────────────────────── one-time cleanup (round 3 rework) ─────────────────────────────
async def retire_legacy(db) -> Dict[str, int]:
    """The oligarchs (round 2) and the separate supply routes (round 3) were removed: clear what they left in the DB.
    Runs once (flag in admin_settings type "migrations")."""
    flag = await db.admin_settings.find_one({"type": "migrations"}, {"_id": 0}) or {}
    out = {}
    if not flag.get("retire_legacy_notifications"):
        # the bell: notices of the removed routes / oligarchs (their «Снабжение» button leads nowhere now)
        try:
            out["notices"] = (await db.notifications.delete_many({"$or": [
                {"type": {"$regex": "^(supply_route|oligarch)"}},
                {"payload.open_path": {"$in": ["/supply", "/oligarchs"]}}]})).deleted_count
            await db.admin_settings.update_one({"type": "migrations"}, {"$set": {"type": "migrations",
                                                                                 "retire_legacy_notifications": _iso()}}, upsert=True)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"retire legacy notices: {e}")
    if flag.get("retire_oligarchs_routes"):
        return {k: v for k, v in out.items() if v}
    try:
        out["npc_lots"] = (await db.market_listings.update_many({"seller_id": {"$regex": "^npc-"}, "status": "active"},
                                                                {"$set": {"status": "cancelled", "cancelled_at": _iso()}})).modified_count
        out["npc_chat"] = (await db.chat_messages.delete_many({"$or": [{"sender_id": {"$regex": "^npc-"}},
                                                                       {"recipient_id": {"$regex": "^npc-"}}]})).deleted_count
        out["npc_users"] = (await db.users.delete_many({"id": {"$regex": "^npc-"}, "is_npc": True})).deleted_count
        out["deals"] = (await db.oligarch_deals.update_many({"status": "open"}, {"$set": {"status": "closed"}})).modified_count
        out["routes"] = (await db.supply_routes.update_many({"status": {"$in": ["proposed", "countered", "active", "paused"]}},
                                                            {"$set": {"status": "ended", "end_reason": "removed"}})).modified_count
        await db.admin_settings.update_one({"type": "oligarchs"}, {"$set": {"enabled": False}})
        await db.admin_settings.update_one({"type": "migrations"}, {"$set": {"type": "migrations", "retire_oligarchs_routes": _iso()}}, upsert=True)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"retire oligarchs/routes: {e}")
    return out
