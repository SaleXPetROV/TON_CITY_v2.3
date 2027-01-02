/** The map's data from the server (GET /api/island), kept between visits of the map.
 *  The whole map is loaded once; after that the server is asked only «what changed since version X» — usually nothing. */
import { resolveSkinMeta, resolveSkinSize, resolveSkinUrl } from '@/lib/skins';

const API = `${process.env.REACT_APP_BACKEND_URL || ''}/api`;
const keyOf = (c) => `${c.x},${c.y}`;
const transient = (status) => status === 429 || (status >= 500 && status <= 599);

let island = null;             // {version, head, lots: Map("x,y" -> lot as the server sends it)}
let queue = Promise.resolve();

async function request(url) {
  let res = null, error = null;
  // behind a proxy with strict limits a request right after a reload may get 429/5xx: up to three attempts
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      res = await fetch(url, { cache: 'no-cache' });
      if (res.ok) return res.json();
      error = Object.assign(new Error(`island: ${res.status}`), { status: res.status });
      if (!transient(res.status)) break;
    } catch (e) { error = e; }
    await new Promise((r) => setTimeout(r, 400 * 2 ** attempt + Math.floor(Math.random() * 200)));
  }
  throw error;
}

async function load(fresh) {
  const q = [island && `since=${island.version}`, fresh && 'fresh=1'].filter(Boolean).join('&');
  const data = await request(`${API}/island${q ? `?${q}` : ''}`);
  if (island && data.since === island.version) {
    data.cells.forEach((c) => island.lots.set(keyOf(c), c));
    island.version = data.snapshot;
    if (data.stats) island.head.stats = data.stats;
    return { head: island.head, lots: island.lots, changed: data.cells };
  }
  const { cells = [], ...head } = data;
  // an answer without a version (an older server) is never asked «what changed»
  const now = { version: data.snapshot, head, lots: new Map(cells.map((c) => [keyOf(c), c])) };
  island = data.snapshot ? now : null;
  return { head, lots: now.lots, changed: null };
}

/** {head, lots, changed}: `changed` — the lots that differ from the previous call, null — the whole map is new.
 *  `fresh` — after the player's own action: the answer already contains it. Calls go one after another. */
export function loadIsland({ fresh = false } = {}) {
  const next = queue.then(() => load(fresh));
  queue = next.catch(() => {});
  return next;
}

/** A lot of the server as the map draws it. `overlay` = the business shown on the lot reserved by the tutorial. */
export function toMapCell(cell, { types = {}, skins, sizes, overlay = null }) {
  // Real (built) business takes priority; pre_business is just a "preview" icon
  // for unowned plots showing what kind of business CAN be built there.
  const real = cell.business;
  const isTutorialPlot = !!overlay && overlay.x === cell.x && overlay.y === cell.y && !real && !cell.owner;
  const planned = isTutorialPlot ? overlay.type : cell.pre_business;
  const type = real?.type || planned;
  const common = {
    type,
    name: cell.business_name || types[type]?.name,
    icon: cell.business_icon || types[type]?.icon,
    tier: cell.business_tier || real?.tier || types[type]?.tier || 1,
    monthlyIncome: cell.monthly_income_city || 0,
  };
  let building = null;
  if (real) {
    const group = real.skin_group || 'standard';
    const level = real.level ?? 1;                      // a level-0 (claimed) business stays level 0…
    const shown = Math.max(1, level);                   // …its picture is the level-1 one
    const size = resolveSkinSize(sizes, group, type, shown);
    building = {
      ...common, level,
      isZero: level === 0 || !!real.is_zero_business,
      is_active: real.is_active !== false,
      durability: real.durability ?? 100,
      isPreview: false,
      shiftEndsAt: real.shift_ends_at || null,
      workReason: real.work_status_reason || null,
      skinGroup: group,
      skinUrl: resolveSkinUrl(skins, group, type, shown),
      skinMeta: resolveSkinMeta(group, type, shown),
      skinHeightPct: size.h, skinWidthPct: size.w,
    };
  } else if (planned && !cell.owner) {
    building = { ...common, level: 1, is_active: true, durability: 100, isPreview: true };
  }
  return {
    q: cell.x, r: cell.y,
    w: cell.w || 1, h: cell.h || 1,                     // lot size on the city map
    district: cell.district, slotId: cell.slot_id,
    zone: cell.zone,
    price: cell.price_city || cell.price || 0,
    priceTon: cell.price_ton || cell.price || 0,
    owner: cell.owner,
    ownerAvatar: cell.owner_avatar,
    ownerUsername: cell.owner_username,
    ownerAllianceTag: cell.owner_alliance_tag,
    // While the tutorial shows a business on this lot it should look like a buyable plot, not a "GRAM City" sign.
    isEmptyPlot: !isTutorialPlot && cell.is_empty === true,
    building,
  };
}
