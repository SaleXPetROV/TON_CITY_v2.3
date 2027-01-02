/**
 * CityMapEngine — the new city map (districts, lots of 1x1 / 1x2 / 2x2 / 3x3, roads, parks).
 *
 * Same public interface as the old IsometricMapEngine, so TonIslandPage keeps all its
 * panels, buy / level-0 / tutorial flows:  new CityMapEngine(container, {width, height,
 * onCellClick, onCellHover}) · init() · destroy() · resize(w, h) · zoomIn() · zoomOut() ·
 * resetCamera() · applyInitialView() · setNightMode(on).  Data comes from mapStore.
 *
 * Light by design: plain Canvas 2D (no WebGL scene kept in memory), a frame is drawn ONLY when something changed.
 * A frame has two parts:
 *   the scene   — ground, roads, parks, buildings, outlines: drawn once into an off-screen picture that is a little
 *                 bigger than the screen (_renderScene), again only when the data / a picture / the zoom changed or
 *                 the camera left the picture;
 *   the overlay — the scene picture moved to the camera's place + trucks, price tags, plaques, the mini-map
 *                 (_draw). Dragging and the pulsing beacons need nothing else.
 * So: _invalidate() — something in the scene changed; _repaint() — only the camera or the overlay did.
 */
import { mapStore } from './mapStore';

const TW = 32, TH = 16;                                // tile half-size at zoom 1
const MIN_Z = 0.35, MAX_Z = 3.2;
const SPR = '/sprites/city/';
const TO_SPRITE = { chip_factory: 'chips_factory', logistics: 'logistics_hub', repair_zone: 'repair_shop', cold_storage: 'hydro_cooling' };
const DCOL = { 1: '#ff2bd6', 2: '#00f0ff', 3: '#ffd84d', 4: '#39ff88' };
const DISPLAY = { '1x1': 0.92, '1x2': 0.94, '2x2': 0.8, '3x3': 0.72 };
const fmt = (v) => Math.round(v || 0).toLocaleString('ru-RU');
const SCENE_MAX_PX = 9e6;      // the off-screen picture: ≤ 36 MB
const SCENE_MARGIN = 0.35;     // … and this much of the screen beyond each of its edges, if the limit allows
const NIGHT = 'rgba(2,5,26,0.62)';
const LIVE_ZOOM = 0.8;   // zoomed in at least this much: night lights, blackout and animated skins move
const absUrl = (u) => (u && u.startsWith('/api/') ? `${process.env.REACT_APP_BACKEND_URL || ''}${u}` : u);
const stageOf = (lvl) => (lvl <= 3 ? 1 : lvl <= 6 ? 2 : 3);
const hexA = (hex, a) => { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; };

export class CityMapEngine {
  constructor(container, opts = {}) {
    this.container = container;
    this.opts = opts;
    this.w = opts.width || container.clientWidth || 360;
    this.h = opts.height || container.clientHeight || 640;
    this.cam = { x: 0, y: 0, z: 1 };
    this.night = false;
    this.images = new Map();                           // url -> HTMLImageElement
    this.manifest = null; this.tuning = {};
    this.raf = 0;
    this._scene = null; this._sceneDirty = true;       // the off-screen picture and the place it shows
    this._sprites = new WeakMap();                     // lot / park square -> its picture and place (_sprite)
    this._fits = { px: 0, n: 0, of: new Map() };
    this._widths = new Map(); this._stamps = new Map();
    this._down = null; this._pointers = new Map(); this._pinch = null;
  }

  // ───────────────────────── lifecycle ─────────────────────────
  async init() {
    const c = document.createElement('canvas');
    c.style.cssText = 'width:100%;height:100%;display:block;touch-action:none;cursor:grab';
    this.container.appendChild(c);
    this.canvas = c; this.ctx = c.getContext('2d');
    this._applySize();
    this._bind();
    this._unsub = mapStore.subscribe((_, what) => {
      if (what !== 'SET_SELECTED' && what !== 'SET_HOVERED') this._invalidate();   // these two are not drawn
    });
    try {
      const [m, t] = await Promise.all([
        fetch(SPR + 'manifest.json').then((r) => r.json()),
        fetch(`${process.env.REACT_APP_BACKEND_URL || ''}/api/city-sprites/tuning`).then((r) => (r.ok ? r.json() : { tuning: {} })),
      ]);
      this.manifest = m;
      this.setSpriteData(t);
    } catch (e) { this.manifest = { types: {} }; }
    try { this.parkManifest = await fetch(SPR + 'parks/manifest.json').then((r) => (r.ok ? r.json() : null)); }   // park pictures 1x1 / 2x2
    catch (e) { this.parkManifest = null; }
    this._parkLists = null;
    this.applyInitialView();
    this._restyle();
  }

  destroy() {
    cancelAnimationFrame(this.raf); clearTimeout(this._beaconTimer); clearTimeout(this._crispTimer); clearTimeout(this._loadTimer); clearTimeout(this._wakeTimer); this._gone = true; this._scene = null; this._stamps.clear(); clearTimeout(this._animTimer); clearInterval(this._nightTimer); clearInterval(this._boTimer); clearInterval(this._shipTimer); this._nightCache = null; this._deadCache = null;
    if (this._unsub) this._unsub();
    this._unbind();
    if (this.canvas && this.canvas.parentNode) this.canvas.parentNode.removeChild(this.canvas);
    this.images.clear();
  }

  /** Sprite settings from /api/city-sprites/tuning (also called by the admin editor after a save / upload). */
  setSpriteData(t) {
    t = t || {};
    this.tuning = t.tuning || {};
    this.tuningAlt = t.tuning_alt || {};               // 1×2 businesses: tuning of the second view (2×1 lot)
    this.slotViews = t.slot_views || {};               // {slot_id: {view: auto|main|alt, mirror}} — set per place by the admin
    this.overrides = t.overrides || {}; this.overridesAlt = t.overrides_alt || {};   // sprites replaced by the admin
    this.parkTuning = t.park_tuning || {}; this.parkOverrides = t.park_overrides || {}; this.parkExtra = t.park_extra || {};
    this._parkLists = null;
    this._restyle();
  }

  /** The pictures or their places changed: work every lot out again. */
  _restyle() { this._sprites = new WeakMap(); this._invalidate(); }

  /** Admin editor: show a sprite «in its place». pv = {kind:'building', type, stage, tune, key} |
   *  {kind:'park', id, tune, key} | null. `key` = the lot / park square shown (highlighted; gets the
   *  sprite even if something else stands there). Every building of `type` uses `stage` and `tune`. */
  setPreview(pv) { this.preview = pv || null; this._restyle(); }

  /** Places where a sprite can be looked at: lots with this business (or empty lots of its size),
   *  park squares with this picture (or squares of its size). [{key, q, r, w, h, ghost}] */
  findPreviewSpots(kind, id) {
    const m = this._model();
    if (kind === 'park') {
      const size = id.startsWith('park2_') ? 2 : 1;
      const same = m.parkBlocks.filter((p) => p.w === size);
      const own = same.filter((p) => (this._parkVariant(p) || {}).id === id);
      return (own.length ? own : same).map((p) => ({ key: `p${p.q},${p.r}`, q: p.q, r: p.r, w: p.w, h: p.h, ghost: !own.length }));
    }
    const typeOf = (c) => (c.building ? (TO_SPRITE[c.building.type] || c.building.type) : null);
    const bySlot = (a, b) => (a.slotId ?? 0) - (b.slotId ?? 0);
    const own = m.cells.filter((c) => typeOf(c) === id).sort(bySlot);
    let list = own;
    if (!list.length) {
      const fp = ((this.manifest && this.manifest.types[id]) || {}).footprint || '1x1';
      const [a, b] = fp.split('x').map(Number);
      list = m.cells.filter((c) => !c.building && (((c.w || 1) === a && (c.h || 1) === b) || ((c.w || 1) === b && (c.h || 1) === a))).sort(bySlot);
    }
    return list.map((c) => ({ key: `${c.q},${c.r}`, q: c.q, r: c.r, w: c.w || 1, h: c.h || 1, slotId: c.slotId, ghost: !own.length }));
  }

  focusSpot(sp, z = 1.9) {
    if (!sp) return;
    const [x, y] = this._iso(sp.q + sp.w / 2, sp.r + sp.h / 2);
    this._flyTo(x, y - 18, Math.max(Math.min(z, MAX_Z), MIN_Z));
  }

  resize(w, h) { this.w = w; this.h = h; this._applySize(); this._invalidate(); }

  /** Map filter («Фильтр»): pred(cell, sale) → true for buildings to outline in red; null clears it.
   *  `sale` = what makes the lot buyable now: {kind: 'city' | 'market' | 'rent', price} or null. */
  setHighlight(pred) { this.hl = typeof pred === 'function' ? pred : null; this._hlIdx = -1; this._invalidate(); }

  /** What makes a cell buyable now (city presale lot, another player's lot on the marketplace, a rent offer). */
  saleInfo(c) {
    if (!c || this._mine(c) || this._closed(c)) return null;
    const lot = this._listing(c);
    if (lot) return { kind: 'market', price: lot.price_city || 0 };
    const ro = (this._state().rentOffers || {})[`${c.q},${c.r}`];
    if (ro) return { kind: 'rent', price: ro.price_city || 0 };
    if (this._available(c) && c.building) return { kind: 'city', price: c.price || 0 };
    return null;
  }

  /** Cells matching the current filter (only buildings that are on sale). */
  highlighted() {
    if (!this.hl) return [];
    return this._model().cells.filter((c) => { const s = c.building && this.saleInfo(c); return s && this.hl(c, s); })
      .sort((a, b) => (a.slotId ?? 0) - (b.slotId ?? 0));
  }

  /** Fly to the next building matching the filter (cycles); returns how many match. */
  focusNextHighlighted() {
    const list = this.highlighted(); if (!list.length) return 0;
    this._hlIdx = ((this._hlIdx ?? -1) + 1) % list.length;
    const c = list[this._hlIdx];
    const [x, y] = this._iso(c.q + (c.w || 1) / 2, c.r + (c.h || 1) / 2);
    this._flyTo(x, y - 20, Math.max(this.cam.z, 1.6));
    return list.length;
  }
  setNightMode(on) {
    this.night = !!on; clearInterval(this._nightTimer); this._nightTimer = 0;
    try { localStorage.setItem('gc_map_night', this.night ? '1' : '0'); } catch (e) { /* private mode */ }
    if (mapStore.getState().isNight !== this.night) mapStore.dispatch({ type: 'SET_NIGHT_MODE', isNight: this.night });
    // a slow «breathing» of the lights: ~7 frames/s, only while night is on, the tab is visible, the map is zoomed in
    // (from far away it can't be seen — no redraws then) and motion is allowed
    const calm = typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (this.night && !calm) this._nightTimer = setInterval(() => { if (!document.hidden && !this._down && this.cam.z >= LIVE_ZOOM) this._invalidate(); }, 150);
    this._invalidate();
  }
  /** «Блэкаут острова»: {active, towers} from /api/blackout. While a blackout is on, the map is night and every
   *  district that is still dark has dead windows and no street light; a lit district glows. The names of the top
   *  suppliers stand over each district («towers») and their buildings shine gold until the next blackout. */
  setBlackout(bo, fmtPct) {
    const was = !!(this.blackout && this.blackout.active);
    this.blackout = bo || null;
    if (fmtPct) this._boFmt = fmtPct;
    const on = !!(bo && bo.active);
    const ids = new Set();
    Object.values((bo && bo.towers) || {}).forEach((t) => (t.ids || []).forEach((id) => id && ids.add(id)));
    this._heroIds = ids;
    if (on && !this._boTimer && !this.night) {         // the dead city still «breathes» in the lit districts
      this._boTimer = setInterval(() => { if (!document.hidden && !this._down && this.cam.z >= LIVE_ZOOM) this._invalidate(); }, 200);
    }
    if (!on && this._boTimer) { clearInterval(this._boTimer); this._boTimer = 0; }
    if (was !== on) this._nightCache = this._nightCache || null;
    this._invalidate();
  }

  /** fireworks over a district for ~3.5 s (when it lights up) */
  fireworks(d) {
    const k = this._model().centers[d]; if (!k) return;
    const [wx, wy] = this._iso(k.x / k.n, k.y / k.n);
    const cols = ['#ffd84d', '#ffb02e', '#fff3b0', '#00f0ff', '#ff6bd6'];
    this._fw = this._fw || [];
    const t0 = performance.now();
    [0, 300, 650, 1000, 1400].forEach((dt, i) => setTimeout(() => {
      const c = cols[(i + d) % cols.length], ox = (i % 2 ? 1 : -1) * (10 + i * 12), oy = -60 - (i % 3) * 22;
      for (let j = 0; j < 40; j++) {
        const a = (Math.PI * 2 * j) / 40, v = 1.2 + Math.random() * 2;
        this._fw.push({ x: wx + ox, y: wy + oy, vx: Math.cos(a) * v, vy: Math.sin(a) * v, life: 1, c });
      }
    }, dt));
    const step = () => {
      this._repaint();
      if (performance.now() - t0 < 4200) requestAnimationFrame(step); else this._fw = [];
    };
    requestAnimationFrame(step);
  }

  _boDark(d) {                                        // is this district dark right now (blackout on, not lit yet)?
    const a = this.blackout && this.blackout.active;
    if (!a || d == null) return false;
    const x = a.districts && a.districts[String(d)];
    return !!(x && !x.lit_at);
  }

  _tileDistrict(m, x, y) {                             // roads belong to the nearest district centre
    this._tileD = this._tileD || new Map();
    const key = `${m.grid}:${x},${y}`;
    if (this._tileD.has(key)) return this._tileD.get(key);
    let best = null, bd = 1e9;
    for (const [d, k] of Object.entries(m.centers)) {
      const dx = k.x / k.n - x, dy = k.y / k.n - y, dd = dx * dx + dy * dy;
      if (dd < bd) { bd = dd; best = d; }
    }
    this._tileD.set(key, best); return best;
  }

  /** A dead picture: the whole building dark, its windows too. Built once per image. */
  _deadOf(im) {
    const C = this._deadCache || (this._deadCache = new Map());
    if (C.has(im.src)) return C.get(im.src);
    let out = null;
    try {
      const k = Math.min(1, 512 / Math.max(im.naturalWidth, im.naturalHeight));
      const W = Math.max(1, Math.round(im.naturalWidth * k)), H = Math.max(1, Math.round(im.naturalHeight * k));
      const cv = document.createElement('canvas'); cv.width = W; cv.height = H;
      const x = cv.getContext('2d'); x.drawImage(im, 0, 0, W, H);
      x.globalCompositeOperation = 'source-atop'; x.fillStyle = 'rgba(3,6,20,0.8)'; x.fillRect(0, 0, W, H);
      out = cv;
    } catch (e) { out = false; }
    C.set(im.src, out); return out;
  }

  zoomIn() { this._zoomAt(this.w / 2, this.h / 2, 1.25); }
  zoomOut() { this._zoomAt(this.w / 2, this.h / 2, 0.8); }
  resetCamera() { this.applyInitialView(); }

  /** Fly to the next own building (cycles); returns how many the player has. */
  focusNextMine() {
    const mine = this._model().cells.filter((c) => this._mine(c)).sort((a, b) => (a.slotId ?? 0) - (b.slotId ?? 0));
    if (!mine.length) return 0;
    this._mineIdx = ((this._mineIdx ?? -1) + 1) % mine.length;
    const c = mine[this._mineIdx];
    const [x, y] = this._iso(c.q + (c.w || 1) / 2, c.r + (c.h || 1) / 2);
    this._flyTo(x, y - 20, Math.max(this.cam.z, 1.6));
    return mine.length;
  }

  /** «%»: a marker with the price over every building on sale — by the city AND on the marketplace. */
  setSaleFilter(on) { this.saleOnly = !!on; this._invalidate(); }

  _flyTo(x, y, z) {                                    // short smooth camera flight
    const from = { ...this.cam }, t0 = performance.now(), dur = 450;
    const step = (t) => {
      const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      this.cam = { x: from.x + (x - from.x) * e, y: from.y + (y - from.y) * e, z: from.z + (z - from.z) * e };
      this._repaint(); if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  applyInitialView() {
    const b = this._bounds();
    if (!b) { this._viewPending = true; return; }       // no cells yet: frame the city when they arrive
    this._viewPending = false;
    // the whole island fits the screen; the camera looks at the Central Core
    const fit = Math.min(this.w / (b.maxX - b.minX + 40), (this.h - 140) / (b.maxY - b.minY + 120));
    const core = this._model().centers[1];
    const [cx, cy] = core ? this._iso(core.x / core.n, core.y / core.n) : [(b.minX + b.maxX) / 2, (b.minY + b.maxY) / 2];
    this.cam = { x: cx, y: cy - 30, z: Math.max(MIN_Z, Math.min(MAX_Z, fit * 1.9)) };
    this._repaint();
  }

  _applySize() {
    if (!this.canvas) return;
    this.dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.canvas.width = Math.round(this.w * this.dpr); this.canvas.height = Math.round(this.h * this.dpr);
    this._scene = null;
  }

  // ───────────────────────── data ─────────────────────────
  _state() { return mapStore.getState(); }

  _model() {                                           // cells + derived geometry, rebuilt when the cells change
    const st = this._state();
    if (this._modelCells === st.cellsVersion && this._modelVer === st.layoutVersion && this._m) return this._m;
    const cells = [...st.cells.values()];
    const grid = (st.layout && st.layout.width) || 39;
    const cover = new Map();                            // "x,y" of every covered tile -> cell
    for (const c of cells) {
      const w = c.w || 1, h = c.h || 1;
      for (let i = 0; i < w; i++) for (let j = 0; j < h; j++) cover.set(`${c.q + i},${c.r + j}`, c);
    }
    const parks = new Set(((st.layout && st.layout.parks) || []).map((p) => (Array.isArray(p) ? `${p[0]},${p[1]}` : String(p))));
    // district rank of every lot (big first, as the server orders them)
    const rank = new Map(), seen = {};
    [...cells].filter((c) => c.slotId != null).sort((a, b) => a.slotId - b.slotId)
      .forEach((c) => { const d = c.district; rank.set(c, seen[d] = (seen[d] ?? -1) + 1); });
    const centers = {};
    for (const c of cells) {
      if (!c.district) continue;
      const k = (centers[c.district] = centers[c.district] || { x: 0, y: 0, n: 0 });
      k.x += c.q + (c.w || 1) / 2; k.y += c.r + (c.h || 1) / 2; k.n++;
    }
    // park blocks: 2x2 wherever four park tiles make a square, the rest 1x1 (a stable picture per block)
    const parkBlocks = [], used = new Set();
    const ptiles = [...parks].map((k) => k.split(',').map(Number)).sort((a, b) => a[1] - b[1] || a[0] - b[0]);
    for (const [x, y] of ptiles) {
      if (used.has(`${x},${y}`)) continue;
      const sq = [[x + 1, y], [x, y + 1], [x + 1, y + 1]].every(([a, b]) => parks.has(`${a},${b}`) && !used.has(`${a},${b}`));
      const size = sq ? 2 : 1;
      for (let i = 0; i < size; i++) for (let j = 0; j < size; j++) used.add(`${x + i},${y + j}`);
      parkBlocks.push({ q: x, r: y, w: size, h: size, park: true, seed: (x * 73856093) ^ (y * 19349663) });
    }
    // what stands on the ground, back to front, sorted by the CENTRE of the lot.
    // (Sorting by the front corner put a 2×2 park / a 3×3 building AFTER the 1×1 lot standing in front of it —
    // same corner sum — so the park / big building was drawn over it. With lots that never overlap, the centre
    // sum orders every pair correctly: checked on the whole city layout.)
    const standing = [...cells, ...parkBlocks].map((c) => {
      const w = c.w || 1, h = c.h || 1, [px, py] = this._iso(c.q + w / 2, c.r + h / 2);
      return { c, px, py, k: 2 * c.q + w + 2 * c.r + h };
    }).sort((a, b) => a.k - b.k || a.c.q - b.c.q);
    this._m = { cells, grid, cover, parks, parkBlocks, rank, centers, standing, hasLayout: !!(st.layout && st.layout.parks) };
    this._modelCells = st.cellsVersion; this._modelVer = st.layoutVersion;
    return this._m;
  }

  _bounds() {
    const m = this._model(); if (!m.cells.length) return null;
    if (m.bounds) return m.bounds;
    const n = m.hasLayout ? m.grid : Math.max(...m.cells.map((c) => Math.max(c.q, c.r))) + 2;
    const pts = [this._iso(0, 0), this._iso(n, 0), this._iso(n, n), this._iso(0, n)];
    return m.bounds = { minX: Math.min(...pts.map((p) => p[0])), maxX: Math.max(...pts.map((p) => p[0])),
             minY: Math.min(...pts.map((p) => p[1])), maxY: Math.max(...pts.map((p) => p[1])) };
  }

  _iso(gx, gy) { return [(gx - gy) * TW, (gx + gy) * TH]; }
  _fromIsoTile(px, py) { const u = px / TW, v = py / TH; return [Math.floor((u + v) / 2), Math.floor((v - u) / 2)]; }
  _toScreen(wx, wy) { return [(wx - this.cam.x) * this.cam.z + this.w / 2, (wy - this.cam.y) * this.cam.z + this.h / 2]; }
  _toWorld(sx, sy) { return [(sx - this.w / 2) / this.cam.z + this.cam.x, (sy - this.h / 2) / this.cam.z + this.cam.y]; }

  _img(url) {
    let im = this.images.get(url);
    if (!im) {
      im = new Image(); im.decoding = 'async';
      im.onload = () => {
        const ready = () => { im.ready = true; this._imageReady(); };
        if (im.decode) im.decode().then(ready, ready); else ready();      // unpacked beforehand, not during a frame
      };
      im.src = url; this.images.set(url, im);
    }
    return im.ready && im.naturalWidth ? im : null;
  }

  _imageReady() {                                      // pictures come in bursts: show them together, ≤ 8 times a second
    if (this._loadTimer || this._gone) return;
    this._loadTimer = setTimeout(() => { this._loadTimer = 0; this._restyle(); }, 120);
  }

  // is a free lot open for sale (zone schedule + district settings)?
  _closed(c) {                                      // a district closed by the admin: nothing is shown there
    const d = this._state().districts;
    return !!(c.district && d && d.unlocked && d.unlocked[String(c.district)] === false);
  }

  _available(c) {
    if (c.owner || c.isEmptyPlot || this._closed(c)) return false;
    const st = this._state();
    // a plot chosen in the admin «Пресейл» is on sale too
    if (st.presaleSet && st.presaleSet.has && st.presaleSet.has(`${c.q},${c.r}`)) return true;
    const open = st.trading && st.trading[c.zone];
    if (open && Date.now() < new Date(open).getTime()) return false;
    // new map: a lot is on sale ONLY when the admin put it into the presale (checked above) —
    // the same rule the buy endpoint applies (the old «мест в продаже» per district is gone)
    if (c.district) return false;
    return true;
  }

  _listing(c) {                                      // marketplace lot of another player on this cell
    const l = this._state().listings; if (!l || this._closed(c)) return null;
    const x = l[`${c.q},${c.r}`]; return x && !this._mine(c) ? x : null;
  }

  _mine(c) {
    const st = this._state();
    return !!c.owner && (c.owner === st.userId || (st.userWallet && c.owner === st.userWallet));
  }

  /** 1×2 businesses (cyber_cafe, repair_shop, vr_club): which view stands on this place and whether it is
   *  mirrored. «main» = the building long along y (a 1×2 lot), «alt» = long along x (2×1). The admin can set
   *  every place on its own (slot_views); the editor's unsaved choice for the previewed place wins. */
  _orient(c) {
    const w = c.w || 1, h = c.h || 1;
    const pv = this.preview && this.preview.kind === 'building' ? this.preview : null;
    const sv = (pv && pv.slotView && pv.key === `${c.q},${c.r}`) ? pv.slotView : ((this.slotViews || {})[String(c.slotId)] || {});
    const view = sv.view === 'main' || sv.view === 'alt' ? sv.view : (h > w ? 'main' : 'alt');
    return { view, mirror: !!sv.mirror };
  }

  /** The picture of a lot and its place on the map; worked out once (until _restyle). */
  _sprite(c) { return this._once(c, () => this._placeSprite(c)); }
  _once(key, make) {
    let s = this._sprites.get(key);
    if (!s) { s = make(); if (s && !s.pending) this._sprites.set(key, s); }
    return s;
  }

  // sprite placement — the same math as the admin preview (CitySpritesPanel)
  _placeSprite(c) {
    const pv = this.preview && this.preview.kind === 'building' ? this.preview : null;
    let b = c.building;
    if (pv && pv.key === `${c.q},${c.r}` && !(b && (TO_SPRITE[b.type] || b.type) === pv.type)) b = { type: pv.type, level: 1 };   // shown on this lot
    if (!b || !this.manifest) return null;
    const w = c.w || 1, h = c.h || 1;
    const size = w === h ? `${w}x${h}` : '1x2';
    const slotW = (w + h) * TW;
    const [cx, cy] = this._iso(c.q + w / 2, c.r + h / 2);
    const two = w !== h;                                // a 1×2 / 2×1 lot: the view and the mirror depend on the place
    const or = two ? this._orient(c) : { view: 'main', mirror: false };
    // fm: placement meta, t: tuning, mirror: draw flipped left↔right around the anchor (shifts flip with it)
    const place = (im, fm, t, mirror) => {
      const sz = fm.size || [400, 500];
      const base = slotW * (DISPLAY[size] || 0.9) / (fm.footprint_width || 0.9) * (t.scale || 1);
      const dw = base * (t.sx || 1), dh = base * sz[1] / sz[0] * (t.sy || 1);
      const an = fm.anchor || [0.5, 0.75];
      const ox = (mirror ? -1 : 1) * (t.dx || 0) * slotW, oy = (t.dy || 0) * slotW;
      const ax = cx + ox;                                // the anchor point stays on the lot centre (+ shift)
      const x = mirror ? ax - dw * (1 - an[0]) : ax - dw * an[0];
      const y = cy - dh * an[1] + oy;
      return { im, x, y, dw, dh, cx: ax, top: y + dh * (fm.top ?? 0.1), mirror: !!mirror };
    };
    const tuneOf = (saved, view) => (pv && pv.type === (TO_SPRITE[b.type] || b.type) && (pv.view || 'main') === view ? (pv.tune || {}) : (saved || {}));
    // a skin of a group (Crazy, …): main picture + optional second view, each with its own tuning
    const groupSkin = (url, meta) => {
      let u = url, fm = meta || {}, t = (meta || {}).tune, view = 'main', mirror = or.mirror;
      if (two && or.view === 'alt') {
        if (fm.alt && fm.alt.url) { u = absUrl(fm.alt.url); t = fm.alt.tune || fm.tune; fm = fm.alt; view = 'alt'; }
        else mirror = !mirror;                           // no 2×1 picture: the 1×2 one, mirrored, stands along x
      }
      const im = this._img(u); if (!im) return { pending: true };
      const s = place(im, fm, tuneOf(t, view), mirror);
      // an animated skin (GIF): its frames sheet; until it loads the still (first frame) is shown
      const a = fm.anim;
      if (a && a.url && (a.sheet = a.sheet || this._img(absUrl(a.url)))) {
        if (!a.ends) { let t = 0; a.ends = a.dur.map((d) => (t += d)); }   // when each frame ends in the loop
        s.anim = a;
      }
      return s;
    };
    // admin skin editor: every building of the edited type shows the group's picture with the unsaved sliders
    if (pv && pv.skin && pv.skin.url && (TO_SPRITE[b.type] || b.type) === pv.type) {
      return groupSkin(pv.skin.url, { ...(pv.skin.meta || {}), alt: pv.skin.alt || null });
    }
    if (b.skinUrl && b.skinGroup && b.skinGroup !== 'standard' && b.skinMeta && !(pv && pv.key === `${c.q},${c.r}`)) {   // processed skin: placed like a building
      return groupSkin(b.skinUrl, b.skinMeta);
    }
    if (b.skinUrl && b.skinGroup && b.skinGroup !== 'standard' && !(pv && pv.key === `${c.q},${c.r}`)) {          // the player's chosen skin
      const im = this._img(b.skinUrl); if (!im) return { pending: true };
      const dw = slotW * (DISPLAY[size] || 0.9) / 0.86 * ((b.skinWidthPct || 100) / 100);
      const dh = dw * im.naturalHeight / im.naturalWidth * ((b.skinHeightPct || 100) / 100);
      const bottom = cy + (w + h) * TH / 2 - (w + h) * TH * 0.08;
      return { im, x: cx - dw / 2, y: bottom - dh, dw, dh, cx, top: bottom - dh, mirror: false };
    }
    const type = TO_SPRITE[b.type] || b.type;
    const meta = this.manifest.types && this.manifest.types[type]; if (!meta) return null;
    const pvHere = pv && pv.type === type;             // admin editor: every building of this type in the edited stage
    const stage = pvHere ? String(pv.stage) : String(b.isPreview ? 1 : stageOf(b.level || 0));
    const B = process.env.REACT_APP_BACKEND_URL || '';
    let fm = (meta.files_meta || {})[stage] || meta;
    let url = SPR + `${type}/stage${stage}.webp`;
    const ov = ((this.overrides || {})[type] || {})[stage];
    if (ov) { fm = ov; url = B + ov.url; }                 // admin replaced this sprite
    let view = 'main', mirror = or.mirror;
    if (two) {
      // which picture is long along the axis the place wants: main (long_axis y) or the second view
      const want = or.view === 'main' ? 'y' : 'x';
      if (fm.long_axis && fm.long_axis !== want) {
        const ova = ((this.overridesAlt || {})[type] || {})[stage];
        const alt = (meta.files_alt || {})[stage];
        if (ova) { fm = ova; url = B + ova.url; view = 'alt'; }
        else if (alt && !ov) { fm = alt; url = SPR + alt.file; view = 'alt'; }
        else mirror = !mirror;                           // no picture for this orientation: mirror the other one
      } else if (!fm.long_axis && or.view === 'alt') {
        mirror = !mirror;
      }
    }
    const im = this._img(url); if (!im) return { pending: true };
    const saved = view === 'alt' ? (((this.tuningAlt[type] || {})[stage]) || ((this.tuning[type] || {})[stage])) : ((this.tuning[type] || {})[stage]);
    return place(im, fm, pvHere ? tuneOf(saved, view) : (saved || {}), mirror);
  }

  /** A one-colour silhouette of a sprite (cached per picture + colour) — for the outlines. */
  _silhouette(im, color) {
    this._silCache = this._silCache || new Map();
    const key = `${im.src}|${color}`;
    let cv = this._silCache.get(key);
    if (!cv) {
      const k = Math.min(1, 420 / Math.max(im.naturalWidth, im.naturalHeight));
      cv = document.createElement('canvas');
      cv.width = Math.max(1, Math.round(im.naturalWidth * k)); cv.height = Math.max(1, Math.round(im.naturalHeight * k));
      const x = cv.getContext('2d');
      x.drawImage(im, 0, 0, cv.width, cv.height);
      x.globalCompositeOperation = 'source-in'; x.fillStyle = color; x.fillRect(0, 0, cv.width, cv.height);
      this._silCache.set(key, cv);
    }
    return cv;
  }

  /** Outline along the sprite's own edge: the silhouette drawn around it (a soft halo + a crisp line). */
  _outline(g, s, color, halo, width = 2.2) {
    const z = this.cam.z, t = width / Math.max(z, 0.45), sil = this._silhouette(s.im, color);
    const ring = (r, alpha) => {
      g.globalAlpha = alpha;
      for (let i = 0; i < 12; i++) {
        const a = (i / 12) * Math.PI * 2, ox = Math.cos(a) * r, oy = Math.sin(a) * r;
        this._drawSprite(g, { ...s, im: sil, x: s.x + ox, y: s.y + oy });
      }
    };
    ring(t * 2.4, 0.22 * halo);                        // halo
    ring(t, 1);                                        // the line itself
    g.globalAlpha = 1;
  }

  /** Draw a building sprite (mirrored ones are flipped around their anchor). */
  _drawSprite(g, s) {
    const f = this._px ? this._fit(s) : null;
    if (f) g.drawImage(f, this._snap(s.x, this._ox), this._snap(s.y, this._oy), f.width / this._px, f.height / this._px);
    else this._blit(g, s, s.im, null, s.x, s.y, s.dw, s.dh);
  }

  /** The picture already brought to its size on the screen (and flipped if mirrored). The same few dozen pictures stand
   *  on hundreds of lots: each is shrunk once per zoom, and the lots are filled with exact copies, pixel to pixel. */
  _fit(s) {
    const W = Math.round(s.dw * this._px), H = Math.round(s.dh * this._px);
    if (W < 1 || H < 1 || W > 420 || H > 420) return null;             // big ones are few: drawn directly
    if (this._fits.px !== this._px || this._fits.n > 500) this._fits = { px: this._px, n: 0, of: new Map() };
    let sizes = this._fits.of.get(s.im);
    if (!sizes) this._fits.of.set(s.im, sizes = new Map());
    const key = `${W}x${H}${s.mirror ? 'm' : ''}`;
    let cv = sizes.get(key);
    if (!cv) {
      cv = document.createElement('canvas'); cv.width = W; cv.height = H;
      const x = cv.getContext('2d');
      if (s.mirror) { x.translate(W, 0); x.scale(-1, 1); }
      x.drawImage(s.im, 0, 0, W, H);
      sizes.set(key, cv); this._fits.n += 1;
    }
    return cv;
  }
  _snap(v, from) { return Math.round((v - from) * this._px) / this._px + from; }

  /** Draw `im` (or the `src` [x, y, w, h] part of it) at x, y, w, h; a mirrored sprite flipped around its anchor. */
  _blit(g, s, im, src, x, y, w, h) {
    if (s.mirror) { g.save(); g.translate(2 * s.cx, 0); g.scale(-1, 1); x = 2 * s.cx - x - w; }
    if (src) g.drawImage(im, src[0], src[1], src[2], src[3], x, y, w, h); else g.drawImage(im, x, y, w, h);
    if (s.mirror) g.restore();
  }

  /** A building by day: an animated skin plays its frames when zoomed in (like the night lights). */
  _drawBuilding(g, s) {
    if (s.anim && this.cam.z >= LIVE_ZOOM) this._drawFrame(g, s, s.anim); else this._drawSprite(g, s);
  }

  /** The current frame of an animated skin: a cell of its sheet, drawn over the box the animation moves in. */
  _drawFrame(g, s, a) {
    const { ends, cols, fw, fh, box } = a;
    const t = (this._animT || 0) % ends[ends.length - 1];
    let i = 0;
    while (i < ends.length - 1 && t >= ends[i]) i++;
    this._animNext = Math.min(this._animNext, ends[i] - t);          // when the next frame is due
    this._blit(g, s, a.sheet, [(i % cols) * fw, Math.floor(i / cols) * fh, fw, fh],
      s.x + box[0] * s.dw, s.y + box[1] * s.dh, box[2] * s.dw, box[3] * s.dh);
  }

  /** Night look of a picture, built once per image: the picture darkened to moonlight blue, its lit parts
   *  (bright + saturated pixels: windows, neon signs, lamps) kept at full brightness, and a small blurred
   *  copy of those lit parts for the glow. null while not ready / if the pixels can't be read (other origin). */
  _nightOf(im, park) {
    const C = this._nightCache || (this._nightCache = new Map());
    const key = (park ? 'p:' : '') + im.src, lo = park ? 190 : 120;   // park grass must not «glow»
    if (C.has(key)) return C.get(key);
    if ((this._nightBuilt = (this._nightBuilt || 0) + 1) > 4) { this._nightMore = true; return null; }  // ≤4 new per frame
    let out = null;
    try {
      const k = Math.min(1, 512 / Math.max(im.naturalWidth, im.naturalHeight));   // ~1 MB per picture
      const W = Math.max(1, Math.round(im.naturalWidth * k)), H = Math.max(1, Math.round(im.naturalHeight * k));
      const cv = document.createElement('canvas'); cv.width = W; cv.height = H;
      const x = cv.getContext('2d', { willReadFrequently: true }); x.drawImage(im, 0, 0, W, H);
      const d = x.getImageData(0, 0, W, H), p = d.data, lit = new Uint8ClampedArray(p.length);
      for (let i = 0; i < p.length; i += 4) {
        const r = p[i], g = p[i + 1], b = p[i + 2], a = p[i + 3]; if (!a) continue;
        const mx = r > g ? (r > b ? r : b) : (g > b ? g : b), mn = r < g ? (r < b ? r : b) : (g < b ? g : b);
        const sat = (mx - mn) / (mx || 1);
        let e = Math.min(1, Math.max(0, (mx - lo) / 90)) * Math.min(1, Math.max(0, (sat - 0.2) / 0.35));
        e = Math.max(e, 0.55 * Math.min(1, Math.max(0, (mx - 222) / 33)));   // near-white: lit, but smoke/steam only softly
        // dark base (moonlight blue) mixed back to the original colour where the pixel glows
        p[i] = r * (0.3 + 0.7 * e) + 4 * (1 - e); p[i + 1] = g * (0.3 + 0.7 * e) + 7 * (1 - e); p[i + 2] = b * (0.3 + 0.7 * e) + 21 * (1 - e);
        lit[i] = r; lit[i + 1] = g; lit[i + 2] = b; lit[i + 3] = 255 * e * (a / 255);
      }
      x.putImageData(d, 0, 0);
      // glow: the lit pixels on a 1/4-size canvas, blurred (where the browser can) and stretched back = soft bloom
      const lc = document.createElement('canvas'); lc.width = W; lc.height = H;
      lc.getContext('2d').putImageData(new ImageData(lit, W, H), 0, 0);
      const gw = Math.max(1, Math.round(W / 4)), gh = Math.max(1, Math.round(H / 4));
      const gc = document.createElement('canvas'); gc.width = gw + 8; gc.height = gh + 8;
      const gx = gc.getContext('2d'); if ('filter' in gx) gx.filter = 'blur(2.5px)';
      gx.drawImage(lc, 4, 4, gw, gh);
      out = { base: cv, glow: gc, gw, gh };
    } catch (e) {                                     // pixels of another origin can't be read: just darken it
      try {
        const W = im.naturalWidth, H = im.naturalHeight, cv = document.createElement('canvas'); cv.width = W; cv.height = H;
        const x = cv.getContext('2d'); x.drawImage(im, 0, 0); x.globalCompositeOperation = 'source-atop';
        x.fillStyle = 'rgba(3,7,26,0.62)'; x.fillRect(0, 0, W, H); out = { base: cv, glow: null };
      } catch (e2) { out = false; }
    }
    C.set(key, out); return out;
  }

  /** Draw a sprite in night mode: dark picture with lit windows, then the glow added on top (it is drawn in
   *  depth order, so a building in front still covers the glow of the one behind it). */
  _drawNight(g, s, phase, park) {
    const n = this._nightOf(s.im, park);
    if (!n) { this._drawSprite(g, s); return; }       // not built yet (next frame) — the day picture for a moment
    this._drawSprite(g, { ...s, im: n.base });
    if (!n.glow) return;
    const t = this._nightT || 0, a = 0.66 + 0.2 * Math.sin(t * 1.3 + phase) + 0.08 * Math.sin(t * 3.7 + phase * 2.1);
    const kx = s.dw / n.gw, ky = s.dh / n.gh;
    g.save(); g.globalCompositeOperation = 'lighter'; g.globalAlpha = Math.max(0, Math.min(1, a));
    this._drawSprite(g, { ...s, im: n.glow, x: s.x - 4 * kx, y: s.y - 4 * ky, dw: (n.gw + 8) * kx, dh: (n.gh + 8) * ky });
    g.restore();
  }

  /** Warm light on the roads at night: a pool at every crossing and every third tile of a straight road,
   *  each one breathing a little on its own. Additive, drawn before the buildings (they cover it). */
  _drawStreetLight(g, lamps, vis) {
    const t = this._nightT || 0;
    let pool = this._lampPool;                         // one warm light pool, drawn once, then stamped
    if (!pool) {
      pool = this._lampPool = document.createElement('canvas'); pool.width = 128; pool.height = 64;
      const x = pool.getContext('2d'); x.scale(1, 0.5);
      const gr = x.createRadialGradient(64, 64, 0, 64, 64, 64);
      gr.addColorStop(0, 'rgba(255,205,130,0.5)'); gr.addColorStop(0.35, 'rgba(255,170,90,0.22)'); gr.addColorStop(1, 'rgba(255,150,70,0)');
      x.fillStyle = gr; x.fillRect(0, 0, 128, 128);
    }
    g.save(); g.globalCompositeOperation = 'lighter';
    for (const { x, y, px, py, cross } of lamps) {
      if (!vis(px, py)) continue;
      const k = (cross ? 1 : 0.75) * (0.85 + 0.15 * Math.sin(t * 2 + x * 1.9 + y * 3.1)), R = TW * (cross ? 1.25 : 1);
      g.globalAlpha = k; g.drawImage(pool, px - R, py - R / 2, 2 * R, R);
    }
    g.restore();
  }

  /** Park pictures of one size: the built-in set (parks/manifest.json, a picture may be replaced by the
   *  admin) + pictures the admin added. [{id, url, fm}] */
  _parkList(sizeKey) {
    this._parkLists = this._parkLists || {};
    if (this._parkLists[sizeKey]) return this._parkLists[sizeKey];
    const B = process.env.REACT_APP_BACKEND_URL || '';
    const pm = (this.parkManifest && this.parkManifest.parks) || {};
    const list = (pm[sizeKey] || []).map((fm) => {
      const id = fm.file.replace(/\.webp$/, ''), ov = (this.parkOverrides || {})[id];
      return ov ? { id, url: B + ov.url, fm: ov } : { id, url: `${SPR}parks/${fm.file}`, fm };
    });
    Object.entries(this.parkExtra || {}).filter(([, e]) => e.size_key === sizeKey).sort((a, b) => a[0].localeCompare(b[0]))
      .forEach(([id, e]) => list.push({ id, url: B + e.url, fm: e }));
    this._parkLists[sizeKey] = list;
    return list;
  }

  _parkVariant(p) {
    const list = this._parkList(`${p.w}x${p.h}`); if (!list.length) return null;
    const pv = this.preview;
    if (pv && pv.kind === 'park' && pv.key === `p${p.q},${p.r}`) {
      const forced = list.find((v) => v.id === pv.id); if (forced) return forced;
    }
    return list[Math.abs(p.seed) % list.length];
  }

  _parkSprite(p) { return this._once(p, () => this._placePark(p)); }
  _placePark(p) {                                      // park picture placed like a building on its square
    const v = this._parkVariant(p); if (!v) return null;
    const im = this._img(v.url); if (!im) return { pending: true };
    const fm = v.fm, pv = this.preview;
    const t = (pv && pv.kind === 'park' && pv.id === v.id ? pv.tune : (this.parkTuning || {})[v.id]) || {};
    const slotW = (p.w + p.h) * TW, [cx, cy] = this._iso(p.q + p.w / 2, p.r + p.h / 2);
    const sz = fm.size || [512, 512], base = slotW / (fm.footprint_width || 0.94) * (t.scale || 1);
    const dw = base * (t.sx || 1), dh = base * sz[1] / sz[0] * (t.sy || 1);
    const ox = (t.dx || 0) * slotW, oy = (t.dy || 0) * slotW;
    return { im, x: cx - dw * fm.anchor[0] + ox, y: cy - dh * fm.anchor[1] + oy, dw, dh };
  }

  // ───────────────────────── drawing ─────────────────────────
  /** Something in the scene changed: draw it again in the next frame. */
  _invalidate() { this._sceneDirty = true; this._repaint(); }

  /** Only the camera moved or the overlay changed: the scene picture stays. */
  _repaint() {
    if (this._viewPending && this._state().cells.size) this.applyInitialView();
    if (!this.raf) this.raf = requestAnimationFrame(() => { this.raf = 0; this._draw(); });
  }

  _poly(pts, fill, stroke, lw = 1) {
    const g = this.ctx; g.beginPath(); g.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length; i++) g.lineTo(pts[i][0], pts[i][1]);
    g.closePath(); if (fill) { g.fillStyle = fill; g.fill(); } if (stroke) { g.strokeStyle = stroke; g.lineWidth = lw; g.stroke(); }
  }
  _lot(c, inset = 0) {
    const w = c.w || 1, h = c.h || 1;
    return [this._iso(c.q + inset, c.r + inset), this._iso(c.q + w - inset, c.r + inset), this._iso(c.q + w - inset, c.r + h - inset), this._iso(c.q + inset, c.r + h - inset)];
  }

  /** The ground as ready shapes (built once per layout): lots, parks, kerbs, zebras, centre lines, lamps. */
  _ground(m) {
    if (m.ground) return m.ground;
    const n = m.grid, P = () => new Path2D();
    const G = { all: P(), lots: [P(), P()], lotEdges: P(), parks: [P(), P()], parkEdges: P(), kerbs: P(), zebras: P(), lines: P(), edge: P(), lamps: [] };
    const poly = (path, pts) => { pts.forEach(([x, y], i) => (i ? path.lineTo(x, y) : path.moveTo(x, y))); path.closePath(); };
    const line = (path, ax, ay, bx, by) => { path.moveTo(...this._iso(ax, ay)); path.lineTo(...this._iso(bx, by)); };
    const kind = new Uint8Array(n * n);                 // 0 road, 1 lot, 2 park
    for (const c of m.cells) for (let i = 0; i < (c.w || 1); i++) for (let j = 0; j < (c.h || 1); j++) if (c.q + i < n && c.r + j < n) kind[(c.r + j) * n + c.q + i] = 1;
    for (const p of m.parkBlocks) for (let i = 0; i < p.w; i++) for (let j = 0; j < p.h; j++) { const at = (p.r + j) * n + p.q + i; if (!kind[at]) kind[at] = 2; }
    const isRoad = (x, y) => x >= 0 && y >= 0 && x < n && y < n && !kind[y * n + x];
    poly(G.all, [this._iso(0, 0), this._iso(n, 0), this._iso(n, n), this._iso(0, n)]);
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
      const what = kind[y * n + x];
      if (what) {
        const pts = [this._iso(x, y), this._iso(x + 1, y), this._iso(x + 1, y + 1), this._iso(x, y + 1)];
        poly(what === 1 ? G.lots[(x + y) % 2] : G.parks[(x * 7 + y * 3) % 3 ? 1 : 0], pts);
        poly(what === 1 ? G.lotEdges : G.parkEdges, pts);
        continue;
      }
      const ex = isRoad(x - 1, y) || isRoad(x + 1, y), ey = isRoad(x, y - 1) || isRoad(x, y + 1), cross = ex && ey;
      // kerbs: a light edge where the road meets a lot or a park
      if (!isRoad(x, y - 1)) line(G.kerbs, x, y, x + 1, y);
      if (!isRoad(x + 1, y)) line(G.kerbs, x + 1, y, x + 1, y + 1);
      if (!isRoad(x, y + 1)) line(G.kerbs, x, y + 1, x + 1, y + 1);
      if (!isRoad(x - 1, y)) line(G.kerbs, x, y, x, y + 1);
      if (cross) {                                       // crossing: zebra (the street lamps were removed on request)
        for (let k = 0; k < 3; k++) { const a = this._iso(x + 0.2 + k * 0.25, y + 0.06), b = this._iso(x + 0.3 + k * 0.25, y + 0.06); G.zebras.rect(a[0] - 1, a[1] - 1, Math.max(2, b[0] - a[0]), 2.2); }
      } else if (ex) line(G.lines, x, y + 0.5, x + 1, y + 0.5);   // dashed yellow centre line
      else line(G.lines, x + 0.5, y, x + 0.5, y + 1);
      if (cross || !((x * 3 + y * 5) % 3)) { const [px, py] = this._iso(x + 0.5, y + 0.5); G.lamps.push({ x, y, px, py, cross }); }
    }
    // island edge (raised)
    [this._iso(0, n), this._iso(n, n), this._iso(n, 0)].forEach(([x, y], i) => (i ? G.edge.lineTo(x, y + 10) : G.edge.moveTo(x, y + 10)));
    return m.ground = G;
  }

  _drawGround(g, m, z) {
    const G = this._ground(m);
    const fill = (path, color) => { g.fillStyle = color; g.fill(path); };
    const stroke = (path, color, width) => { g.strokeStyle = color; g.lineWidth = width; g.stroke(path); };
    fill(G.all, '#2a3044');                              // asphalt everywhere, the rest on top of it: no seams
    fill(G.lots[0], '#3f4a68'); fill(G.lots[1], '#434f6e'); stroke(G.lotEdges, '#353f5c', 1);
    fill(G.parks[0], '#2c744f'); fill(G.parks[1], '#2f7d55'); stroke(G.parkEdges, '#28684a', 1);
    stroke(G.kerbs, 'rgba(190,205,230,0.55)', 1.4 / Math.max(z, 0.5));
    if (z >= 0.6) {                                      // street details only when close enough to read them
      fill(G.zebras, 'rgba(235,240,250,0.55)');
      g.setLineDash([4, 4]); stroke(G.lines, 'rgba(255,214,90,0.75)', 1.3 / Math.max(z, 0.7)); g.setLineDash([]);
    }
    stroke(G.edge, 'rgba(0,240,255,0.6)', 2 / z);
  }

  /** What the scene picture has to show for this camera: the part of the island on the screen (world units). */
  _view(margin = 0) {
    const b = this._bounds(), hw = this.w / 2 / this.cam.z, hh = this.h / 2 / this.cam.z, mx = 2 * hw * margin, my = 2 * hh * margin;
    const v = { x0: this.cam.x - hw - mx, y0: this.cam.y - hh - my, x1: this.cam.x + hw + mx, y1: this.cam.y + hh + my };
    if (!b) return v;
    // nothing is drawn beyond the island (+ tall buildings at its far edge)
    return { x0: Math.max(v.x0, b.minX - 120), y0: Math.max(v.y0, b.minY - 320), x1: Math.min(v.x1, b.maxX + 120), y1: Math.min(v.y1, b.maxY + 120) };
  }

  /** Is the scene picture good for the camera as it is now? While the zoom is moving, a stretched picture will do;
   *  the sharp one is drawn as soon as it stops. */
  _sceneFits() {
    const s = this._scene; if (!s || this._sceneDirty) return false;
    const v = this._view(), e = 1;
    if (v.x1 > v.x0 && v.y1 > v.y0 && (v.x0 < s.x0 - e || v.y0 < s.y0 - e || v.x1 > s.x1 + e || v.y1 > s.y1 + e)) return false;
    const k = this.cam.z / s.z;
    if (Math.abs(k - 1) < 1e-4) return true;
    if (k < 0.6 || k > 1.7 || this._crisp) return false;
    clearTimeout(this._crispTimer);
    this._crispTimer = setTimeout(() => { this._crisp = true; this._repaint(); }, 120);
    return true;
  }

  _renderScene() {
    this._sceneDirty = false; this._crisp = false; clearTimeout(this._crispTimer);
    const m = this._model(), st = this._state(), z = this.cam.z, scale = z * this.dpr;
    const bo = !!(this.blackout && this.blackout.active), night = this.night || bo;
    this._nightBuilt = 0; this._nightMore = false; this._nightT = performance.now() / 1000; this._animT = performance.now(); this._animNext = Infinity;
    // a moving scene (night lights) is drawn anew several times a second: only the screen itself then
    const live = night && z >= LIVE_ZOOM && !this._down && !this._pinch;
    const room = (Math.sqrt(SCENE_MAX_PX / Math.max(1, this.canvas.width * this.canvas.height)) - 1) / 2;
    const R = this._view(live ? 0.02 : Math.max(0.05, Math.min(SCENE_MARGIN, room)));
    const W = Math.max(1, Math.ceil((R.x1 - R.x0) * scale)), H = Math.max(1, Math.ceil((R.y1 - R.y0) * scale));
    const cv = (this._scene && this._scene.cv) || document.createElement('canvas');
    if (cv.width < W || cv.height < H || cv.width > W + 512 || cv.height > H + 512) { cv.width = Math.ceil(W / 128) * 128; cv.height = Math.ceil(H / 128) * 128; }
    const g = cv.getContext('2d');
    g.setTransform(1, 0, 0, 1, 0, 0); g.clearRect(0, 0, cv.width, cv.height);
    this._scene = { cv, W, H, z, x0: R.x0, y0: R.y0, x1: R.x1, y1: R.y1 };
    const screen = this.ctx; this.ctx = g;                // the drawing helpers below draw into the picture
    this._px = scale; this._ox = R.x0; this._oy = R.y0;
    try {
      g.setTransform(scale, 0, 0, scale, -R.x0 * scale, -R.y0 * scale);
      this._paintScene(g, m, st, z, R, night, bo);
    } finally { this.ctx = screen; this._px = 0; }
    this._tagItems = null; this._miniDirty = true;
    this._wakeUp(m, st);
    if (this._nightMore) this._invalidate();              // more night pictures still to build: next frame
    // animated skins on screen: redraw when their next frame is due, at most ~12 times a second (nothing animated
    // in view: no timer). A hidden tab or a drag only checks back later.
    if (this._animNext < Infinity && !this._animTimer) {
      const tick = () => {
        this._animTimer = 0;
        if (document.hidden || this._down) { this._animTimer = setTimeout(tick, 500); return; }
        this._invalidate();
      };
      this._animTimer = setTimeout(tick, Math.max(80, this._animNext));
    }
  }

  /** The picture changes by itself at known moments — sales open in a zone, my shift ends: draw it again then. */
  _wakeUp(m, st) {
    clearTimeout(this._wakeTimer);
    const now = Date.now(), times = Object.values(st.trading || {});
    for (const c of m.cells) if (c.building && c.building.shiftEndsAt && this._mine(c)) times.push(c.building.shiftEndsAt);
    const next = Math.min(...times.map((t) => (t ? new Date(t).getTime() : NaN)).filter((t) => t > now));
    if (Number.isFinite(next)) this._wakeTimer = setTimeout(() => this._invalidate(), Math.min(next - now + 500, 3600e3));
  }

  _paintScene(g, m, st, z, area, night, bo) {
    // visible world rectangle (+ margin for tall buildings)
    const vis = (x, y) => x > area.x0 - 200 && x < area.x1 + 200 && y > area.y0 - 80 && y < area.y1 + 320;
    const n = m.hasLayout ? m.grid : 0;

    // 1) ground: lots, roads, parks
    if (n) this._drawGround(g, m, z);
    else for (const c of m.cells) this._poly(this._lot(c), '#3f4a68', '#353f5c');

    // night: the ground goes dark (the sea — in _draw), warm pools of street light lie on the roads
    // (no lamp posts — only their light)
    if (night) {
      g.save(); g.globalCompositeOperation = 'source-atop'; g.fillStyle = NIGHT; g.fillRect(area.x0 - 10, area.y0 - 10, area.x1 - area.x0 + 20, area.y1 - area.y0 + 20); g.restore();
      if (n) this._drawStreetLight(g, this._ground(m).lamps, bo ? (x, y) => vis(x, y) && !this._boDark(this._tileDistrict(m, ...this._fromIsoTile(x, y))) : vis);
    }

    // 1b) the roads of my deliveries, on the asphalt
    this._drawShipRoads(vis);

    // 2) lot outlines: mine (gold), for sale (green)
    const wanted = (c) => { if (!this.hl || !c.building) return false; const sale = this.saleInfo(c); return !!(sale && this.hl(c, sale)); };
    for (const { c, px, py } of m.standing) {
      if (c.park || !vis(px, py)) continue;
      if (this._mine(c)) this._poly(this._lot(c, 0.05), 'rgba(255,213,74,0.20)', '#ffd54a', 2.5 / Math.max(z, 0.6));
      else if (wanted(c)) this._poly(this._lot(c, 0.05), 'rgba(255,43,58,0.20)', '#ff2b3a', 2.6 / Math.max(z, 0.6));
      else if (this._available(c)) this._poly(this._lot(c, 0.06), null, 'rgba(57,255,136,0.85)', 2 / Math.max(z, 0.6));
    }

    // 3) park trees — the old drawn trees, only when the park pictures are missing
    if (n && z > 0.55 && !(this.parkManifest && this.parkManifest.parks)) {
      for (const key of m.parks) {
        const [x, y] = key.split(',').map(Number); const [px, py] = this._iso(x + 0.5, y + 0.5);
        if (!vis(px, py)) continue;
        g.fillStyle = 'rgba(0,0,0,0.25)'; g.beginPath(); g.ellipse(px + 2, py, 8, 4, 0, 0, 7); g.fill();
        g.fillStyle = '#4a3a3a'; g.fillRect(px - 1.5, py - 10, 3, 10);
        g.fillStyle = (x + y) % 2 ? '#2fae6a' : '#3fd08a'; g.beginPath(); g.arc(px, py - 15, 9, 0, 7); g.fill();
      }
    }

    // 4) buildings and parks, back to front (m.standing), culled
    const pvKey = this.preview ? this.preview.key : null;
    this._hit = [];
    for (const { c, px, py } of m.standing) {
      if (!vis(px, py)) continue;
      if (c.park) {                                    // parks are drawn in depth order but are not clickable
        const ps = this._parkSprite(c); if (!ps || ps.pending) continue;
        if (ps.x + ps.dw > area.x0 && ps.x < area.x1 && ps.y + ps.dh > area.y0 && ps.y < area.y1) {
          // a park never spills sideways onto the lot next to it: clip the picture to its own column
          // (left..right corner of its square); trees may still rise above it, the front edge stays whole
          const L = this._iso(c.q, c.r + c.h), R = this._iso(c.q + c.w, c.r);
          g.save(); g.beginPath(); g.rect(L[0], ps.y - 10, R[0] - L[0], ps.dh + 20); g.clip();
          if (bo && this._boDark(this._tileDistrict(m, c.q, c.r))) this._drawSprite(g, { ...ps, im: this._deadOf(ps.im) || ps.im });
          else if (night) this._drawNight(g, ps, c.q * 0.7 + c.r * 1.3, true); else this._drawSprite(g, ps);
          g.restore();
        }
        continue;
      }
      const s = this._sprite(c); if (!s || s.pending) continue;
      if (!(s.x + s.dw > area.x0 && s.x < area.x1 && s.y + s.dh > area.y0 && s.y < area.y1)) continue;
      // own buildings: a golden edge · buildings matching the map filter (and on sale): a red edge
      if (this._mine(c)) this._outline(g, s, '#ffd54a', 1);
      else if (this.hl) { const sale = this.saleInfo(c); if (sale && this.hl(c, sale)) this._outline(g, s, '#ff2b3a', 1.5, 3); }
      if (bo && this._boDark(c.district)) {           // blackout: a dead building
        const dead = this._deadOf(s.im);
        this._drawSprite(g, dead ? { ...s, im: dead } : s);
      } else if (night) this._drawNight(g, s, c.q * 1.7 + c.r * 2.9); else this._drawBuilding(g, s);
      // the heroes of the last blackout: their buildings shine gold
      if (this._heroIds && this._heroIds.size && c.owner && this._heroIds.has(c.owner)) this._outline(g, s, '#ffc94a', 2.4, 2.6);
      this._hit.push({ c, x: s.x, y: s.top, w: s.dw, h: s.y + s.dh - s.top, cx: s.cx, top: s.top, im: s.im, sx: s.x, sy: s.y, dw: s.dw, dh: s.dh, mirror: s.mirror });
    }

    // 4b) admin editor: the previewed place
    if (pvKey) {
      const pc = this.preview.kind === 'park' ? m.parkBlocks.find((p) => `p${p.q},${p.r}` === pvKey) : m.cells.find((c) => `${c.q},${c.r}` === pvKey);
      if (pc) {
        const w = pc.w || 1, h = pc.h || 1;
        this._poly([this._iso(pc.q, pc.r), this._iso(pc.q + w, pc.r), this._iso(pc.q + w, pc.r + h), this._iso(pc.q, pc.r + h)],
          'rgba(255,43,214,0.10)', '#ff2bd6', 2.5 / Math.max(z, 0.6));
      }
    }

    // 5) locked districts
    if (st.districts && st.districts.unlocked) {
      for (const c of m.cells) if (this._closed(c)) this._poly(this._lot(c), 'rgba(4,6,14,0.62)');
    }
  }

  _draw() {
    if (!this._sceneFits()) this._renderScene();
    const g = this.ctx, m = this._model(), st = this._state(), z = this.cam.z, s = this._scene;
    const night = this.night || !!(this.blackout && this.blackout.active);
    g.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    const sea = g.createLinearGradient(0, 0, 0, this.h);
    if (night) { sea.addColorStop(0, '#061a33'); sea.addColorStop(1, '#010612'); }
    else { sea.addColorStop(0, '#0a3f63'); sea.addColorStop(1, '#041a2e'); }
    g.fillStyle = sea; g.fillRect(0, 0, this.w, this.h);
    if (night) { g.fillStyle = NIGHT; g.fillRect(0, 0, this.w, this.h); }

    // the scene, moved to where the camera is; at its own zoom — pixel to pixel, so it stays sharp
    const scale = z * this.dpr, same = Math.abs(z / s.z - 1) < 1e-4, k = same ? 1 : z / s.z;
    let sx = (s.x0 - this.cam.x) * scale + this.canvas.width / 2, sy = (s.y0 - this.cam.y) * scale + this.canvas.height / 2;
    if (same) { sx = Math.round(sx); sy = Math.round(sy); }
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.drawImage(s.cv, 0, 0, s.W, s.H, sx, sy, s.W * k, s.H * k);
    g.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);

    // what moves by itself on the map: fireworks over a district that just lit up, trucks on the roads
    const [vx0, vy0] = this._toWorld(-60, -200), [vx1, vy1] = this._toWorld(this.w + 60, this.h + 60);
    const vis = (x, y) => x > vx0 - 140 && x < vx1 + 140 && y > vy0 - 40 && y < vy1 + 260;
    g.save();
    g.translate(this.w / 2, this.h / 2); g.scale(z, z); g.translate(-this.cam.x, -this.cam.y);
    if (this._fw && this._fw.length) {
      g.save(); g.globalCompositeOperation = 'lighter';
      for (const p of this._fw) {
        if (p.life <= 0) continue;
        p.x += p.vx; p.y += p.vy; p.vy += 0.03; p.vx *= 0.985; p.vy *= 0.985; p.life -= 0.012;
        g.globalAlpha = Math.max(0, p.life); g.fillStyle = p.c; g.beginPath(); g.arc(p.x, p.y, 2.2 / Math.max(z, 0.6), 0, 7); g.fill();
      }
      g.restore();
    }
    this._drawShipRoutesTop(vis);
    this._drawTrucks(vis);
    g.restore();
    if (night) {                                       // a soft dark vignette around the screen edges
      const v = g.createRadialGradient(this.w / 2, this.h / 2, Math.min(this.w, this.h) * 0.35, this.w / 2, this.h / 2, Math.max(this.w, this.h) * 0.75);
      v.addColorStop(0, 'rgba(0,0,10,0)'); v.addColorStop(1, 'rgba(0,0,10,0.45)'); g.fillStyle = v; g.fillRect(0, 0, this.w, this.h);
    }

    // screen-space overlay: tags, district plaques, locks, the mini-map
    this._drawTags(m, st);
    this._drawDistricts(m, st);
    this._drawBlackout(m);
    this._drawMinimap(m);
  }

  /** Width of a text (measured once). */
  _textW(text, font) {
    const key = font + '|' + text; let w = this._widths.get(key);
    if (w == null) {
      if (this._widths.size > 4000) this._widths.clear();
      this.ctx.font = font; w = this.ctx.measureText(text).width; this._widths.set(key, w);
    }
    return w;
  }

  /** A small drawing used in many frames (a glow), drawn once: `draw(g)` around the centre (0, 0) of a w × h picture. */
  _stamp(key, w, h, draw) {
    let cv = this._stamps.get(key);
    if (!cv) {
      if (this._stamps.size > 300) this._stamps.clear();
      cv = document.createElement('canvas'); cv.width = Math.ceil(w * this.dpr); cv.height = Math.ceil(h * this.dpr);
      const g = cv.getContext('2d'); g.scale(this.dpr, this.dpr); g.translate(w / 2, h / 2); draw(g);
      this._stamps.set(key, cv);
    }
    return cv;
  }

  _pill(cx, cy, text, bg, fg, border, font = '800 12px "Segoe UI", Arial') {
    const g = this.ctx, w = this._textW(text, font) + 18, h = 22; g.font = font;
    g.fillStyle = bg; this._rr(cx - w / 2, cy - h, w, h, 11); g.fill();
    if (border) { g.strokeStyle = border; g.lineWidth = 1.5; g.stroke(); }
    g.beginPath(); g.moveTo(cx - 5, cy); g.lineTo(cx + 5, cy); g.lineTo(cx, cy + 6); g.closePath(); g.fill();
    g.fillStyle = fg; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(text, cx, cy - h / 2 + 1);
    return { x: cx - w / 2 - 3, y: cy - h - 3, w: w + 6, h: h + 10 };
  }
  _rr(x, y, w, h, r, g = this.ctx) { g.beginPath(); g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r); g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath(); }

  _drawTags(m, st) {
    const g = this.ctx, near = this.cam.z >= 1.05, viewer = st.viewer || 'level1';
    const L = { you: 'Вы · ур.', lvl0: 'ур. 0 · 3 дня', rent: 'Аренда {p} $CITY/сут', ...(st.labels || {}) };
    const placed = [], hit = (b) => placed.some((p) => b.x < p.x + p.w && b.x + b.w > p.x && b.y < p.y + p.h && b.y + b.h > p.y);
    this._tagHits = [];                                // price tags on screen → their building (a tap on a tag opens it)
    let cur = null;
    const placedPush = placed.push.bind(placed);
    placed.push = (b) => { if (cur) this._tagHits.push({ ...b, c: cur }); return placedPush(b); };
    const short = (v) => (v >= 1e6 ? `${(v / 1e6).toFixed(1).replace('.', ',')}M` : v >= 1e3 ? `${(v / 1e3).toFixed(1).replace('.', ',').replace(',0', '')}K` : fmt(v));
    // a full pill if it fits, otherwise a compact one, otherwise nothing (it appears when zooming in)
    const tryPill = (sx, sy, full, compact, bg, fg, border) => {
      for (const [text, font] of [[full, '800 12px "Segoe UI", Arial'], [compact, '800 10px "Segoe UI", Arial']]) {
        if (!text) continue;
        const w = this._textW(text, font) + 16, h = font.startsWith('800 12') ? 22 : 18;
        const box = { x: sx - w / 2 - 2, y: sy - h - 2, w: w + 4, h: h + 8 };
        if (hit(box)) continue;
        placed.push(this._pill(sx, sy, text, bg, fg, border, font)); return true;
      }
      return false;
    };
    const rentOf = (c) => (st.rentOffers && !this._mine(c) && !this._closed(c) ? st.rentOffers[`${c.q},${c.r}`] : null);
    const size = (c) => (c.w || 1) * (c.h || 1);
    const items = this._tagItems = this._tagItems || (this._hit || []).filter((h) => this._mine(h.c) || this._available(h.c) || (this.saleOnly && (this._listing(h.c) || rentOf(h.c))))
      .sort((a, b) => (this._mine(b.c) - this._mine(a.c)) || (size(b.c) - size(a.c)));
    const far = [];
    for (const h of items) {
      const [sx, sy] = this._toScreen(h.cx, h.top - 4);
      if (sx < -80 || sx > this.w + 80 || sy < -40 || sy > this.h + 40) continue;
      const c = h.c;
      cur = c;
      if (this._mine(c)) {
        const lvl = c.building?.level ?? 0;
        if (tryPill(sx, sy, `★ ${L.you} ${lvl}`, `★ ${lvl}`, '#ff8a00', '#1a0d00', '#ffd9a0')) {
          const pb = placed[placed.length - 1];
          this._statusIcons(c).forEach((ic, i) => {
            const bx = pb.x + pb.w + 9 + i * 20, by = sy - 11;
            g.fillStyle = 'rgba(8,12,24,0.92)'; g.beginPath(); g.arc(bx, by, 9, 0, 7); g.fill();
            g.strokeStyle = '#ffb347'; g.lineWidth = 1.2; g.stroke(); this._icon(ic, bx, by);
          });
        }
        continue;
      }
      if (this.saleOnly) {                             // «%»: city (green), marketplace (orange), rent (teal)
        const lot = this._listing(c), ro = !lot && rentOf(c), city = !lot && !ro && this._available(c);
        if (lot) tryPill(sx, sy, `% ${fmt(lot.price_city)} $CITY`, `% ${short(lot.price_city)}`, '#ffb347', '#2a1500', '#ffe0b0');
        else if (ro) tryPill(sx, sy, L.rent.replace('{p}', fmt(ro.price_city)), `⟳ ${short(ro.price_city)}`, '#22d3ee', '#022a33', '#a5f3fc');
        else if (city) tryPill(sx, sy, `% ${fmt(c.price || 0)} $CITY`, `% ${short(c.price || 0)}`, '#1fd17a', '#032313', '#a6ffd0');
        continue;
      }
      if (!near) {                                     // far away: a beacon (or a cluster) over every lot on sale, below
        if (this._available(c)) far.push({ sx, sy, c });
        continue;
      }
      const full = c.price || 0;
      if (viewer === 'newbie') {                       // crossed upgrade price + level-0 price
        g.font = '800 12px "Segoe UI", Arial';
        const a = fmt(full), b = '0 $CITY', wa = this._textW(a, g.font), wb = this._textW(b, g.font);
        const w = wa + wb + 26, box = { x: sx - w / 2 - 3, y: sy - 36, w: w + 6, h: 42 };
        if (hit(box)) { tryPill(sx, sy, null, `0 $CITY`, '#0d2a1d', '#39ff88', '#39ff88'); continue; }
        placed.push(box);
        g.fillStyle = '#0d2a1d'; this._rr(sx - w / 2, sy - 33, w, 33, 10); g.fill(); g.strokeStyle = '#39ff88'; g.lineWidth = 1.5; g.stroke();
        g.textBaseline = 'middle'; g.textAlign = 'left';
        const x0 = sx - (wa + wb + 8) / 2;
        g.fillStyle = '#8fa8a0'; g.fillText(a, x0, sy - 22);
        g.strokeStyle = '#ff5d7a'; g.lineWidth = 1.6; g.beginPath(); g.moveTo(x0 - 1, sy - 22); g.lineTo(x0 + wa + 1, sy - 22); g.stroke();
        g.fillStyle = '#39ff88'; g.fillText(b, x0 + wa + 8, sy - 22);
        g.font = '700 9px "Segoe UI", Arial'; g.fillStyle = '#bff8d6'; g.textAlign = 'center'; g.fillText(L.lvl0, sx, sy - 9);
        continue;
      }
      if (viewer === 'zero') tryPill(sx, sy, `🔒 ${fmt(full)} $CITY`, `🔒 ${short(full)}`, '#3a4256', '#c3cbe0', '#6b7590');
      else tryPill(sx, sy, `${fmt(full)} $CITY`, short(full), '#1fd17a', '#032313', '#a6ffd0');
    }
    cur = null;
    this._drawBeacons(far, short, viewer);
  }

  /** The whole map is visible (far zoom): lots on sale get screen-size beacons so a player sees them without
   *  zooming in. Close ones merge into a cluster «N»; a tap on a cluster zooms in there, on a beacon opens the lot. */
  _drawBeacons(far, short, viewer) {
    if (!far.length) return;
    const g = this.ctx, R = 46, cl = [];
    for (const f of far) {
      const k = cl.find((q) => Math.hypot(q.sx - f.sx, q.sy - f.sy) < R);
      if (k) { k.list.push(f); k.sx = (k.sx * (k.list.length - 1) + f.sx) / k.list.length; k.sy = (k.sy * (k.list.length - 1) + f.sy) / k.list.length; }
      else cl.push({ sx: f.sx, sy: f.sy, list: [f] });
    }
    const pulse = 0.5 + 0.5 * Math.sin(performance.now() / 380), F = '800 11px "Segoe UI", Arial';
    // the glow is a ready picture (a live shadow is the slowest thing a canvas can draw); only its strength breathes
    const glow = (key, w, h, x, y, shape) => {
      const W = w + 60, H = h + 60;
      const cv = this._stamp(key, W, H, (q) => { q.shadowColor = 'rgba(57,255,136,0.95)'; q.shadowBlur = 18 * this.dpr; q.fillStyle = '#1fd17a'; shape(q); q.fill(); });
      g.globalAlpha = 0.45 + 0.55 * pulse; g.drawImage(cv, x - W / 2, y - H / 2, W, H); g.globalAlpha = 1;
    };
    for (const k of cl) {
      if (k.list.length === 1) {
        const c = k.list[0].c;
        const text = viewer === 'newbie' ? '● 0 $CITY' : viewer === 'zero' ? `🔒 ${short(c.price || 0)}` : `● ${short(c.price || 0)}`;
        const w = Math.round(this._textW(text, F) + 18), h = 22;
        glow(`pill${w}`, w, h, k.sx, k.sy - h / 2, (q) => { q.beginPath(); q.rect(-w / 2 + 6, -h / 2, w - 12, h); });
        const box = this._pill(k.sx, k.sy, text, '#1fd17a', '#032313', '#d6ffe9', F);
        this._tagHits.push({ ...box, c });
        continue;
      }
      const n = k.list.length, r = 14 + Math.min(8, n);
      glow(`dot${r}`, 2 * r, 2 * r, k.sx, k.sy - r, (q) => { q.beginPath(); q.arc(0, 0, r, 0, 7); });
      g.fillStyle = '#1fd17a'; g.beginPath(); g.arc(k.sx, k.sy - r, r, 0, 7); g.fill();
      g.strokeStyle = '#d6ffe9'; g.lineWidth = 2; g.stroke();
      g.fillStyle = '#032313'; g.font = `900 ${n > 99 ? 11 : 13}px "Segoe UI", Arial`; g.textAlign = 'center'; g.textBaseline = 'middle';
      g.fillText(String(n), k.sx, k.sy - r + 1);
      const [wx, wy] = this._toWorld(k.sx, k.sy);
      this._tagHits.push({ x: k.sx - r - 4, y: k.sy - 2 * r - 4, w: 2 * r + 8, h: 2 * r + 8, c: null, zoomTo: [wx, wy] });
    }
    // a soft breathing glow: redraw a few times a second only while beacons are on screen
    clearTimeout(this._beaconTimer);
    const again = () => { if (document.hidden) this._beaconTimer = setTimeout(again, 1000); else this._repaint(); };
    this._beaconTimer = setTimeout(again, 120);
  }

  /** Every building that can be bought right now: by the city (presale), from a player, or rented. */
  saleList() {
    return this._model().cells.filter((c) => c.building).map((c) => ({ c, sale: this.saleInfo(c) })).filter((x) => x.sale);
  }

  /** Fly to a lot (and zoom in enough to see it). */
  focusCell(c, z = 1.7) {
    if (!c) return;
    const [x, y] = this._iso(c.q + (c.w || 1) / 2, c.r + (c.h || 1) / 2);
    this._flyTo(x, y - 20, Math.max(Math.min(z, MAX_Z), MIN_Z, this.cam.z));
  }

  _icon(kind, x, y) {                                  // drawn (not emoji): works without an emoji font
    const g = this.ctx;
    if (kind === '⏸') { g.fillStyle = '#ffd84d'; g.fillRect(x - 3.5, y - 4, 2.6, 8); g.fillRect(x + 0.9, y - 4, 2.6, 8); }
    else if (kind === '📦') { g.strokeStyle = '#7fe8ff'; g.lineWidth = 1.6; g.strokeRect(x - 4, y - 3, 8, 7); g.beginPath(); g.moveTo(x - 4, y); g.lineTo(x + 4, y); g.stroke(); }
    else { g.fillStyle = '#ff5d7a'; g.font = '900 11px "Segoe UI", Arial'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText('!', x, y + 1); }
  }

  _statusIcons(c) {                                    // ⏸ shift over · 📦 warehouse full · 🔧 needs repair
    const b = c.building || {}, out = [];
    const ends = b.shiftEndsAt ? new Date(b.shiftEndsAt).getTime() : 0;
    if (!ends || ends < Date.now()) out.push('⏸');
    if (b.workReason === 'storage_full') out.push('📦');
    if ((b.durability ?? 100) < 20) out.push('🔧');
    return out;
  }

  // mini-map (bottom-left): island, own lots, lots on sale, the visible area; tap = jump
  /** The mini-map's box on the screen (page px) — the guide outlines it on step 9. null before it is drawn. */
  minimapRect() {
    const mm = this._mm; if (!mm || !this.canvas) return null;
    const b = this.canvas.getBoundingClientRect();
    return { left: b.left + mm.x0 - 4, top: b.top + mm.y0 - 4, width: mm.W + 8, height: mm.H + 8 };
  }

  _drawMinimap(m) {
    if (!m.hasLayout) return;
    const g = this.ctx, n = m.grid, W = 112, H = 58, x0 = 10, y0 = this.h - H - 96, B = 6;
    this._mm = { x0, y0, W, H, n };
    const at = (left, top) => (gx, gy) => [left + W / 2 + (gx - gy) * (W / 2 / n), top + (gx + gy) * (H / 2 / n)];
    if (this._miniDirty) { this._miniDirty = false; this._stamps.delete('mini'); }
    const mini = this._stamp('mini', W + 2 * B, H + 2 * B, (q) => { q.translate(-W / 2, -H / 2); this._paintMinimap(q, m, W, H, at(0, 0)); });
    g.drawImage(mini, x0 - B, y0 - B, W + 2 * B, H + 2 * B);
    const P = at(x0, y0);
    // visible area
    const [wx0, wy0] = this._toWorld(0, 0), [wx1, wy1] = this._toWorld(this.w, this.h);
    const toMM = (wx, wy) => { const gx = (wx / TW + wy / TH) / 2, gy = (wy / TH - wx / TW) / 2; return P(gx, gy); };
    const c4 = [toMM(wx0, wy0), toMM(wx1, wy0), toMM(wx1, wy1), toMM(wx0, wy1)];
    g.save(); this._rr(x0 - 4, y0 - 4, W + 8, H + 8, 8); g.clip();
    g.strokeStyle = '#ffffff'; g.lineWidth = 1.2; g.beginPath(); c4.forEach(([a, b], i) => (i ? g.lineTo(a, b) : g.moveTo(a, b))); g.closePath(); g.stroke();
    g.restore();
  }

  _paintMinimap(g, m, W, H, P) {                       // everything except the camera's frame
    const n = m.grid;
    g.fillStyle = 'rgba(5,10,22,0.78)'; this._rr(-4, -4, W + 8, H + 8, 8, g); g.fill();
    g.strokeStyle = 'rgba(0,240,255,0.35)'; g.lineWidth = 1; g.stroke();
    const d = [P(0, 0), P(n, 0), P(n, n), P(0, n)];
    g.beginPath(); d.forEach(([a, b], i) => (i ? g.lineTo(a, b) : g.moveTo(a, b))); g.closePath();
    g.fillStyle = '#26304a'; g.fill();
    // colours = the price tags on the map: on sale by the city — green, on the marketplace — orange, for rent —
    // teal, bought by other players (not on sale) — grey, own buildings — gold (drawn last, on top)
    const rent = this._state().rentOffers || {}, mineCells = [];
    for (const c of m.cells) {
      if (this._closed(c)) continue;
      if (this._mine(c)) { mineCells.push(c); continue; }
      const col = this._listing(c) ? '#ff9f1c' : rent[`${c.q},${c.r}`] ? '#22d3ee' : this._available(c) ? '#39ff88' : c.owner ? '#c3cadc' : null;
      if (!col) continue;
      const [a, b] = P(c.q + (c.w || 1) / 2, c.r + (c.h || 1) / 2);
      g.fillStyle = col; g.fillRect(a - 1.2, b - 1.2, 2.4, 2.4);
    }
    for (const c of mineCells) {
      const [a, b] = P(c.q + (c.w || 1) / 2, c.r + (c.h || 1) / 2);
      g.fillStyle = '#ffd84d'; g.fillRect(a - 1.6, b - 1.6, 3.2, 3.2);
    }
  }

  _miniTap(sx, sy) {                                  // tap inside the mini-map -> move the camera there
    const mm = this._mm; if (!mm) return false;
    if (sx < mm.x0 - 4 || sx > mm.x0 + mm.W + 4 || sy < mm.y0 - 4 || sy > mm.y0 + mm.H + 4) return false;
    const u = (sx - mm.x0 - mm.W / 2) / (mm.W / 2 / mm.n), v = (sy - mm.y0) / (mm.H / 2 / mm.n);   // u = gx-gy, v = gx+gy
    const gx = (u + v) / 2, gy = (v - u) / 2, [wx, wy] = this._iso(gx, gy);
    this._flyTo(wx, wy, this.cam.z); return true;
  }

  /** Over each district: «⚡ 37%» while it is dark; the names of its top suppliers («the tower») when lit. */
  _drawBlackout(m) {
    this._plaqueHits = [];
    const bo = this.blackout;
    if (!bo) return;
    const a = bo && bo.active, towers = (bo && bo.towers) || {};
    const g = this.ctx;
    const safeR = this.opts.safeRight ?? 76, safeB = this.w < 768 ? 96 : 8;
    const pill = (sx0, sy, label, fg, bg, line, kind, d) => {
      g.font = '800 12px "Segoe UI", Arial';
      const w = Math.min(g.measureText(label).width + 22, this.w - safeR - 12), h = 24;
      // the district centre went off the screen (the map was dragged) → no plaque: it belongs to its place
      if (sx0 < 6 || sx0 > this.w - safeR) return;
      // a long name near the edge slides in, not disappears…
      const sx = Math.min(Math.max(sx0, w / 2 + 6), this.w - safeR - w / 2);
      if (sy - h < 4 || sy > this.h - safeB) return;
      // …and never on top of another plaque
      if (this._plaqueHits.some((b) => sx - w / 2 < b.x + b.w + 4 && sx + w / 2 > b.x - 4 && sy - h < b.y + b.h + 3 && sy > b.y - 3)) return;
      g.fillStyle = bg; this._rr(sx - w / 2, sy - h, w, h, 12); g.fill();
      g.strokeStyle = line; g.lineWidth = 1.5; g.stroke();
      g.fillStyle = fg; g.textAlign = 'center'; g.textBaseline = 'middle';
      g.fillText(label, sx, sy - h / 2 + 1, w - 14);
      this._plaqueHits.push({ x: sx - w / 2, y: sy - h, w, h, kind, district: Number(d) });
    };
    for (const [d, k] of Object.entries(m.centers)) {
      const [wx, wy] = this._iso(k.x / k.n, k.y / k.n), [sx, sy0] = this._toScreen(wx, wy);
      const dn = (this._boNames && this._boNames[d]) || '';
      const x = a && a.districts && a.districts[d];
      const names = x && x.lit_at ? (x.heroes || []).map((h) => h.username) : (towers[d] && towers[d].names) || [];
      // above the district centre — higher than the buildings' own «★ Вы» tags
      if (x && !x.lit_at) {
        const pct = this._boFmt ? this._boFmt(Math.floor(x.pct || 0)) : `${Math.floor(x.pct || 0)}%`;
        pill(sx, sy0 - 74, `⚡ ${dn ? dn + ' · ' : ''}${pct}`, '#ffd1da', 'rgba(6,8,20,0.92)', 'rgba(255,93,122,0.6)', 'blackout', d);
      } else if (names.length && (a || this.cam.z >= 0.9)) {
        pill(sx, sy0 - 74, `🏆 ${names.slice(0, 3).map((nm) => '@' + nm).join(' · ')}`, '#ffc94a', 'rgba(26,18,4,0.88)', 'rgba(255,201,74,0.75)', 'blackout', d);
      }
    }
  }

  /** Доставка по контрактам: trucks on the island's roads.
   *  data = {mine: [{id, corners:[[x,y]…], departed_at, arrives_at, pos, pos_at, slow, side:'in'|'out'}], others: [...same, no side], server_now}.
   *  My trucks come with their road drawn on the asphalt (under the buildings); everybody else's trucks are drawn
   *  WITHOUT a road. `pos` = the part of the road behind the truck at `pos_at`; from there it drives on evenly to
   *  `arrives_at` (on a dark street during a blackout the server has already moved `arrives_at` later — the truck simply
   *  drives slower, it never stops). No polling of positions; the frame is redrawn once a second only while a truck is
   *  on the screen. The truck is a sprite in 4 isometric directions (public/sprites/trucks). */
  setShipments(data) {
    const prep = (r, mine) => {
      const road = (r.corners || []).map(([x, y]) => this._iso(x + 0.5, y + 0.5));
      if (road.length < 2) return null;
      // the drawn route starts at the seller's building and ends at the buyer's (lot middle → its gate on the street);
      // the truck itself drives only on the street part
      const mid = (l) => (Array.isArray(l) && l.length >= 4 ? this._iso(l[0] + l[2] / 2, l[1] + l[3] / 2) : null);
      const A = mid(r.from), Z = mid(r.to);
      const pts = [...(A ? [A] : []), ...road, ...(Z ? [Z] : [])];
      const seg = []; let L = 0;
      for (let i = 1; i < road.length; i++) { const d = Math.hypot(road[i][0] - road[i - 1][0], road[i][1] - road[i - 1][1]); seg.push(d); L += d; }
      const t1 = new Date(r.arrives_at).getTime();
      const hasPos = r.pos != null && r.pos_at;
      const pa = hasPos ? new Date(r.pos_at).getTime() : new Date(r.departed_at).getTime();
      return { id: r.id, pts, road, seg, L, p0: hasPos ? +r.pos : 0, pa, t1, slow: !!(r.slow || r.dark), side: r.side || null, mine,
        hasA: !!A, hasZ: !!Z };
    };
    this._skew = data && data.server_now ? new Date(data.server_now).getTime() - Date.now() : 0;
    this.shipMine = ((data && data.mine) || []).map((r) => prep(r, true)).filter(Boolean);
    this.shipOthers = ((data && data.others) || []).map((r) => prep(r, false)).filter(Boolean);
    const any = this.shipMine.length + this.shipOthers.length > 0;
    if (any && !this._shipTimer) {
      this._shipTimer = setInterval(() => { if (!document.hidden && !this._down && this._shipOnScreen) this._repaint(); }, 1000);
    }
    if (!any && this._shipTimer) { clearInterval(this._shipTimer); this._shipTimer = 0; }
    this._invalidate();
  }

  _shipFrac(s, now) {
    if (!(s.t1 > s.pa)) return 1;
    return Math.min(1, Math.max(0, s.p0 + (1 - s.p0) * Math.min(1, Math.max(0, (now - s.pa) / (s.t1 - s.pa)))));
  }

  _shipPos(s) {                                       // [x, y, dir] in world space along the road; dir = 'dr'|'dl'|'ul'|'ur'
    const f = this._shipFrac(s, Date.now() + (this._skew || 0));
    let d = f * s.L;
    for (let i = 0; i < s.seg.length; i++) {
      const a = s.road[i], b = s.road[i + 1];
      if (d <= s.seg[i] || i === s.seg.length - 1) {
        const k = s.seg[i] ? Math.min(1, d / s.seg[i]) : 0;
        const dx = b[0] - a[0], dy = b[1] - a[1];
        return [a[0] + dx * k, a[1] + dy * k, (dy >= 0 ? 'd' : 'u') + (dx >= 0 ? 'r' : 'l')];
      }
      d -= s.seg[i];
    }
    const z = s.road[s.road.length - 1]; return [z[0], z[1], 'dr'];
  }

  /** world space, right after the ground: the roads of MY deliveries on the asphalt (buildings in front hide them) */
  _drawShipRoads(vis) {
    const list = this.shipMine; if (!list || !list.length) return;
    const g = this.ctx, z = this.cam.z;
    g.save();
    g.lineCap = 'round'; g.lineJoin = 'round';
    for (const s of list) {
      if (!s.pts.some(([x, y]) => vis(x, y))) continue;
      const col = s.slow ? '255,176,32' : s.side === 'in' ? '61,220,151' : '0,229,255';
      g.strokeStyle = `rgba(${col},0.35)`; g.lineWidth = 7 / Math.max(z, 0.5); g.setLineDash([]);
      g.beginPath(); g.moveTo(s.pts[0][0], s.pts[0][1]); for (let i = 1; i < s.pts.length; i++) g.lineTo(s.pts[i][0], s.pts[i][1]); g.stroke();
      g.strokeStyle = `rgba(${col},0.95)`; g.lineWidth = 2 / Math.max(z, 0.5); g.setLineDash([6, 5]);
      g.beginPath(); g.moveTo(s.pts[0][0], s.pts[0][1]); for (let i = 1; i < s.pts.length; i++) g.lineTo(s.pts[i][0], s.pts[i][1]); g.stroke();
      const e = s.pts[s.pts.length - 1];                // the buyer's gate
      g.setLineDash([]); g.beginPath(); g.ellipse(e[0], e[1], 9, 4.5, 0, 0, Math.PI * 2); g.stroke();
    }
    g.restore();
  }

  /** world space, over the buildings: the same road of MY deliveries once more — thin and half-transparent, so it
   *  never gets lost behind a house — with a marker on the seller's building (start) and the buyer's (finish). */
  _drawShipRoutesTop(vis) {
    const list = this.shipMine; if (!list || !list.length) return;
    const g = this.ctx, iz = 1 / Math.max(this.cam.z, 0.5);
    g.save(); g.lineCap = 'round'; g.lineJoin = 'round';
    for (const s of list) {
      if (!s.pts.some(([x, y]) => vis(x, y))) continue;
      const col = s.slow ? '255,176,32' : s.side === 'in' ? '61,220,151' : '0,229,255';
      g.strokeStyle = `rgba(${col},0.55)`; g.lineWidth = 1.6 * iz; g.setLineDash([4 * iz, 4 * iz]);
      g.beginPath(); g.moveTo(s.pts[0][0], s.pts[0][1]); for (let i = 1; i < s.pts.length; i++) g.lineTo(s.pts[i][0], s.pts[i][1]); g.stroke();
      g.setLineDash([]);
      const a = s.pts[0], z = s.pts[s.pts.length - 1];
      // start: a filled dot on the seller's building; finish: a double ring on the buyer's
      g.fillStyle = `rgba(${col},0.95)`; g.strokeStyle = 'rgba(0,0,0,0.6)'; g.lineWidth = 1.2 * iz;
      g.beginPath(); g.arc(a[0], a[1], 4 * iz, 0, Math.PI * 2); g.fill(); g.stroke();
      g.strokeStyle = `rgba(${col},0.95)`; g.lineWidth = 2 * iz;
      g.beginPath(); g.ellipse(z[0], z[1], 9 * iz, 4.5 * iz, 0, 0, Math.PI * 2); g.stroke();
      g.beginPath(); g.ellipse(z[0], z[1], 4 * iz, 2 * iz, 0, 0, Math.PI * 2); g.stroke();
    }
    g.restore();
  }

  /** world space, on top: every truck on the screen. The sprite keeps one size on the SCREEN at any zoom (a truck must
   *  stay visible on a zoomed-out island): mine bigger with a coloured ring under it, the others smaller. */
  _drawTrucks(vis) {
    const g = this.ctx;
    const z = this.cam.z;
    let on = false;
    // public/sprites/trucks/truck_<dir>[_night].webp — cut from the artist's isometric sheet; ax/ay = the middle of the
    // wheels' footprint (it stands on the road there), bw = the truck's width in the picture
    const SPR = { dr: { w: 284, h: 235, ax: 141.5, ay: 154.2, bw: 247 }, dl: { w: 246, h: 223, ax: 122.5, ay: 151.8, bw: 209 },
      ul: { w: 255, h: 209, ax: 127, ay: 135.5, bw: 218 }, ur: { w: 256, h: 210, ax: 127.5, ay: 136.2, bw: 219 } };
    const night = this.night || !!(this.blackout && this.blackout.active);
    const hits = [];
    g.save();
    g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high';
    const draw = (s) => {
      const [x, y, dir] = this._shipPos(s);
      if (!vis(x, y)) return;
      on = true;
      const m = SPR[dir] || SPR.dr;
      // a truck is about one road tile long (a tile is 64 wide on the map); on a zoomed-out island it keeps a minimum
      // size on the screen so it does not vanish
      const bw = Math.max(s.mine ? 24 : 20, (s.mine ? 20 : 15) / Math.max(z, 0.2));
      const k = bw / m.bw;
      const col = s.mine ? (s.slow ? '255,176,32' : s.side === 'in' ? '61,220,151' : '0,229,255') : null;
      g.fillStyle = night ? 'rgba(0,0,0,0.5)' : 'rgba(0,0,0,0.32)';           // shadow on the road
      g.beginPath(); g.ellipse(x, y, bw * 0.42, bw * 0.21, 0, 0, Math.PI * 2); g.fill();
      if (col) {                                                              // mine: a ring in the colour of the side
        g.strokeStyle = `rgba(${col},0.9)`; g.lineWidth = 2 / Math.max(z, 0.35);
        g.beginPath(); g.ellipse(x, y, bw * 0.56, bw * 0.28, 0, 0, Math.PI * 2); g.stroke();
      }
      const im = this._img(`/sprites/trucks/truck_${dir}${night ? '_night' : ''}.webp`);
      if (s.mine) {                                                           // a tap on my truck opens its card
        hits.push({ id: s.id, sx: (x - this.cam.x) * z + this.w / 2, sy: (y - bw * 0.22 - this.cam.y) * z + this.h / 2,
          r: Math.max(22, bw * z * 0.65) });
      }
      if (im) {
        g.globalAlpha = s.mine ? 1 : 0.92;
        g.drawImage(im, x - m.ax * k, y - m.ay * k, m.w * k, m.h * k);
        g.globalAlpha = 1;
      } else {                                                                // still loading: a small box for a moment
        g.fillStyle = col ? `rgb(${col})` : '#9fb1c9';
        this._rr(x - bw * 0.3, y - bw * 0.35, bw * 0.6, bw * 0.35, 3); g.fill();
      }
    };
    // back to front, so a nearer truck covers a farther one
    const all = [...(this.shipOthers || []), ...(this.shipMine || [])].map((s) => [s, this._shipPos(s)[1]]).sort((a, b) => a[1] - b[1]);
    for (const [s] of all) draw(s);
    g.restore();
    this._truckHits = hits;
    this._shipOnScreen = on;
  }
  setDistrictNames(names) { this._boNames = names || null; }

  _drawDistricts(m, st) {                            // names / numbers are admin-only: the map shows just the lock
    const g = this.ctx;
    const label = (st.labels && st.labels.closed) || 'СЕКТОР ЗАКРЫТ';
    // screen areas covered by the page UI: the right button column and the mini-map.
    // A lock whose plaque would land there is skipped, so it never sits under the buttons.
    const safeR = this.opts.safeRight ?? 76, safeB = this.w < 768 ? 96 : 8, mm = this._mm;   // phones: bottom menu
    const blocked = (x0, y0, x1, y1) =>
      x1 > this.w - safeR || x0 < 4 || y0 < 4 || y1 > this.h - safeB ||
      (mm && x0 < mm.x0 + mm.W + 8 && y1 > mm.y0 - 8);
    for (const [d, k] of Object.entries(m.centers)) {
      const locked = st.districts && st.districts.unlocked && st.districts.unlocked[d] === false;
      if (!locked) continue;
      const [wx, wy] = this._iso(k.x / k.n, k.y / k.n), [sx, sy] = this._toScreen(wx, wy);
      g.font = '900 12px "Segoe UI", Arial';
      const half = g.measureText(label).width / 2 + 10;
      if (blocked(sx - half, sy - 32, sx + half, sy + 24)) continue;
      g.textAlign = 'center'; g.textBaseline = 'middle';
      g.font = '28px sans-serif'; g.fillText('🔒', sx, sy - 14);
      g.font = '900 12px "Segoe UI", Arial';
      g.fillStyle = 'rgba(10,6,16,0.82)'; this._rr(sx - half, sy + 2, half * 2, 22, 11); g.fill();
      g.strokeStyle = 'rgba(255,93,122,0.45)'; g.lineWidth = 1.5; g.stroke();
      g.fillStyle = '#ff5d7a'; g.fillText(label, sx, sy + 13);
    }
  }

  // ───────────────────────── input ─────────────────────────
  _bind() {
    const c = this.canvas;
    this._h = {
      down: (e) => {
        c.setPointerCapture?.(e.pointerId); this._pointers.set(e.pointerId, [e.clientX, e.clientY]);
        if (this._pointers.size === 1) this._down = { x: e.clientX, y: e.clientY, cx: this.cam.x, cy: this.cam.y, moved: false };
        if (this._pointers.size === 2) { const [a, b] = [...this._pointers.values()]; this._pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), z: this.cam.z }; this._down = null; }
      },
      move: (e) => {
        if (this._pointers.has(e.pointerId)) this._pointers.set(e.pointerId, [e.clientX, e.clientY]);
        const r = c.getBoundingClientRect();
        if (this._pinch && this._pointers.size === 2) {
          const [a, b] = [...this._pointers.values()];
          const f = (this._pinch.z * Math.hypot(a[0] - b[0], a[1] - b[1]) / this._pinch.d) / this.cam.z;
          this._zoomAt((a[0] + b[0]) / 2 - r.left, (a[1] + b[1]) / 2 - r.top, f); return;
        }
        if (this._down) {
          const dx = e.clientX - this._down.x, dy = e.clientY - this._down.y;
          if (Math.abs(dx) + Math.abs(dy) > 6) this._down.moved = true;
          if (this._down.moved) { this.cam.x = this._down.cx - dx / this.cam.z; this.cam.y = this._down.cy - dy / this.cam.z; this._clamp(); this._repaint(); }
        } else if (e.pointerType === 'mouse' && this.opts.onCellHover) {
          this.opts.onCellHover(this._pick(e.clientX - r.left, e.clientY - r.top));
        }
      },
      up: (e) => {
        this._pointers.delete(e.pointerId);
        if (this._pointers.size < 2) this._pinch = null;
        if (this._down && !this._down.moved && e.type === 'pointerup') {
          const r = c.getBoundingClientRect();
          if (this._miniTap(e.clientX - r.left, e.clientY - r.top)) { this._down = null; return; }
          // a blackout plaque over a district → the blackout page
          const hit = (this._plaqueHits || []).find((b) => e.clientX - r.left >= b.x && e.clientX - r.left <= b.x + b.w && e.clientY - r.top >= b.y && e.clientY - r.top <= b.y + b.h);
          if (hit && this.opts.onPlaque) { this.opts.onPlaque(hit); this._down = null; return; }
          const px = e.clientX - r.left, py = e.clientY - r.top;
          // my truck (buyer / seller) → its card: what it carries, how much, time left, «Доставить сейчас»
          if (this.opts.onTruck) {
            let best = null, bd = 1e9;
            for (const t of this._truckHits || []) { const d = Math.hypot(px - t.sx, py - t.sy); if (d <= t.r && d < bd) { bd = d; best = t; } }
            if (best) { this.opts.onTruck(best.id); this._down = null; return; }
          }
          const cz = this._clusterAt(px, py);
          if (cz) { this._flyTo(cz[0], cz[1], Math.min(MAX_Z, Math.max(this.cam.z * 2.4, 1.15))); this._down = null; return; }
          const cell = this._tagAt(px, py) || this._pick(px, py);
          if (cell && this.opts.onCellClick) { mapStore.dispatch({ type: 'SET_SELECTED', cell }); this.opts.onCellClick(cell); }
        }
        if (this._pointers.size === 0) this._down = null;
      },
      wheel: (e) => { e.preventDefault(); const r = c.getBoundingClientRect(); this._zoomAt(e.clientX - r.left, e.clientY - r.top, Math.exp(-e.deltaY * 0.0015)); },
    };
    c.addEventListener('pointerdown', this._h.down); c.addEventListener('pointermove', this._h.move);
    c.addEventListener('pointerup', this._h.up); c.addEventListener('pointercancel', this._h.up);
    c.addEventListener('wheel', this._h.wheel, { passive: false });
  }
  _unbind() {
    const c = this.canvas; if (!c || !this._h) return;
    c.removeEventListener('pointerdown', this._h.down); c.removeEventListener('pointermove', this._h.move);
    c.removeEventListener('pointerup', this._h.up); c.removeEventListener('pointercancel', this._h.up);
    c.removeEventListener('wheel', this._h.wheel);
  }

  _zoomAt(sx, sy, f) {
    const [wx, wy] = this._toWorld(sx, sy);
    this.cam.z = Math.max(MIN_Z, Math.min(MAX_Z, this.cam.z * f));
    this.cam.x = wx - (sx - this.w / 2) / this.cam.z; this.cam.y = wy - (sy - this.h / 2) / this.cam.z;
    this._clamp(); this._repaint();
  }
  _clamp() {
    const b = this._bounds(); if (!b) return;
    this.cam.x = Math.max(b.minX, Math.min(b.maxX, this.cam.x)); this.cam.y = Math.max(b.minY - 100, Math.min(b.maxY, this.cam.y));
  }

  // alpha mask of a sprite (downscaled, cached): a tap counts only on the VISIBLE part of a building
  _alpha(im) {
    if (!im || !im.naturalWidth) return null;
    this._alphaCache = this._alphaCache || new Map();
    const key = im.src;
    if (this._alphaCache.has(key)) return this._alphaCache.get(key);
    let mask = null;
    try {
      const k = Math.min(1, 256 / Math.max(im.naturalWidth, im.naturalHeight));
      const w = Math.max(1, Math.round(im.naturalWidth * k)), h = Math.max(1, Math.round(im.naturalHeight * k));
      const cv = document.createElement('canvas'); cv.width = w; cv.height = h;
      const g = cv.getContext('2d', { willReadFrequently: true }); g.drawImage(im, 0, 0, w, h);
      const d = g.getImageData(0, 0, w, h).data, a = new Uint8Array(w * h);
      for (let i = 0; i < w * h; i++) a[i] = d[i * 4 + 3];
      mask = { w, h, a };
    } catch (_) { mask = null; }                       // a cross-origin picture: fall back to the box
    this._alphaCache.set(key, mask);
    return mask;
  }

  _opaqueAt(h, wx, wy) {
    if (wx < h.sx || wx > h.sx + h.dw || wy < h.sy || wy > h.sy + h.dh) return false;
    const m = this._alpha(h.im);
    if (!m) return wx >= h.x + h.w * 0.15 && wx <= h.x + h.w * 0.85 && wy >= h.y && wy <= h.y + h.h;
    let u = Math.min(m.w - 1, Math.max(0, Math.floor((wx - h.sx) / h.dw * m.w)));
    if (h.mirror) u = m.w - 1 - u;                       // the picture is drawn flipped
    const v = Math.min(m.h - 1, Math.max(0, Math.floor((wy - h.sy) / h.dh * m.h)));
    // a 1-px tolerance ring so thin antennas / edges are still easy to hit
    for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
      const x = u + dx, y = v + dy;
      if (x >= 0 && y >= 0 && x < m.w && y < m.h && m.a[y * m.w + x] > 60) return true;
    }
    return false;
  }

  _clusterAt(sx, sy) {
    const t = this._tagHits || [];
    for (let i = t.length - 1; i >= 0; i--) {
      const b = t[i];
      if (b.zoomTo && sx >= b.x && sx <= b.x + b.w && sy >= b.y && sy <= b.y + b.h) return b.zoomTo;
    }
    return null;
  }
  _tagAt(sx, sy) {                                     // the price tag under the finger (the last drawn is on top)
    const t = this._tagHits || [];
    for (let i = t.length - 1; i >= 0; i--) {
      const b = t[i];
      if (b.c && sx >= b.x - 4 && sx <= b.x + b.w + 4 && sy >= b.y - 4 && sy <= b.y + b.h + 2) return b.c;
    }
    return null;
  }

  _pick(sx, sy) {                                      // the building whose VISIBLE pixels are under the finger (front to back), then the ground tile
    const [wx, wy] = this._toWorld(sx, sy);
    for (let i = (this._hit || []).length - 1; i >= 0; i--) {
      const h = this._hit[i];
      if (this._opaqueAt(h, wx, wy)) return h.c;
    }
    const gx = Math.floor((wx / TW + wy / TH) / 2), gy = Math.floor((wy / TH - wx / TW) / 2);
    return this._model().cover.get(`${gx},${gy}`) || null;
  }

  /** URL of the picture drawn for a cell (the skin / building on the map) — for the info panel. */
  spriteUrl(c) {
    const s = c && this._sprite(c);
    return s && s.im ? s.im.src : null;
  }
}

export default CityMapEngine;
