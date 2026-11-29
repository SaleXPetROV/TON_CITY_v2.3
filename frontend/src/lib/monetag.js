/** Monetag rewarded ads for the Telegram Mini App.
 *  The SDK tag is set by the admin (admin → «Данные» → «Monetag»); /api/ads/config returns what was parsed from it:
 *  sdk_src (e.g. https://libtl.com/sdk.js), zone_id (data-zone) and sdk_fn (data-sdk, e.g. show_10012345).
 *
 *  showRewardedAd(cfg, ymid, requestVar):
 *    1) preload with a timeout — «no ad right now» (Empty feed) or a slow network fails in seconds instead of
 *       leaving the button spinning forever;
 *    2) show (type 'end') with the SAME ymid/requestVar (Monetag reuses the preloaded ad only then);
 *    3) a safety timeout: if the SDK never settles the promise, it rejects with «Timeout».
 *  Resolves with Monetag's result ({reward_event_type: 'valued' | 'non_valued'} on zones with reward postback,
 *  otherwise undefined). Rejects with an Error whose .code is 'no_fill' | 'timeout' | 'sdk' | 'failed'. */
const loaded = {};
let inFlight = null;

// Report what the browser's Content-Security-Policy blocks while ads run (once per host per session) — the admin
// sees it in «Данные» → «Monetag» → errors, e.g. «csp:script-src-elem:yoszi.com» or «csp:script-src:eval».
let cspHooked = false;
const cspSeen = new Set();
function hookCspReports() {
  if (cspHooked || typeof document === 'undefined') return;
  cspHooked = true;
  document.addEventListener('securitypolicyviolation', (e) => {
    try {
      let host = e.blockedURI || '';
      if (host && host !== 'eval' && host !== 'inline') { try { host = new URL(host).host; } catch (_) { /* keep */ } }
      const key = `csp:${e.effectiveDirective || e.violatedDirective}:${host || 'inline'}`;
      if (cspSeen.has(key) || cspSeen.size > 20) return;
      cspSeen.add(key);
      const token = localStorage.getItem('token');
      if (!token) return;
      fetch(`${process.env.REACT_APP_BACKEND_URL || ''}/api/ads/client-error`, {
        method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ message: key }),
      }).catch(() => {});
    } catch (_) { /* never break the page */ }
  });
}

// The SDK script must load within this time. A blocked ad domain often does not fail at once — the connection just
// hangs (some providers / countries) — and without a limit the «Смотреть рекламу» button would spin forever.
const SDK_LOAD_MS = 8000;

function loadSdk({ zone_id: zone, sdk_src: src, sdk_fn: fnName }) {
  hookCspReports();
  const fn = fnName || `show_${zone}`;
  const key = `${src}|${fn}`;
  if (loaded[key]) return loaded[key];
  loaded[key] = new Promise((resolve, reject) => {
    if (typeof window[fn] === 'function') { resolve(window[fn]); return; }
    const s = document.createElement('script');
    const tm = setTimeout(() => {                 // neither loaded nor failed in time → «no ad», try again next time
      delete loaded[key]; s.remove(); reject(Object.assign(new Error('sdk timeout'), { code: 'sdk' }));
    }, SDK_LOAD_MS);
    s.src = src || 'https://libtl.com/sdk.js';
    s.async = true;
    s.dataset.zone = String(zone);
    s.dataset.sdk = fn;
    s.onload = () => {
      clearTimeout(tm);
      let tries = 0;
      const wait = () => {                      // the SDK defines show_<zone> right after loading
        if (typeof window[fn] === 'function') resolve(window[fn]);
        else if (tries++ > 50) { delete loaded[key]; reject(Object.assign(new Error('sdk'), { code: 'sdk' })); }
        else setTimeout(wait, 100);
      };
      wait();
    };
    s.onerror = () => { clearTimeout(tm); delete loaded[key]; s.remove(); reject(Object.assign(new Error('sdk'), { code: 'sdk' })); };
    document.head.appendChild(s);
  });
  return loaded[key];
}

function norm(e) {
  const msg = String((e && e.message) || e || 'failed');
  const low = msg.toLowerCase();
  const code = low.includes('empty') ? 'no_fill' : low.includes('timeout') ? 'timeout' : (e && e.code) || 'failed';
  return Object.assign(new Error(msg), { code });
}

function withTimeout(p, ms) {
  let tm;
  return Promise.race([
    p.finally(() => clearTimeout(tm)),
    new Promise((_, rej) => { tm = setTimeout(() => rej(Object.assign(new Error('Timeout'), { code: 'timeout' })), ms); }),
  ]);
}

/* ───────── early preload (Monetag's advice) ─────────
 * The ad is preloaded in the background when the Mini App opens / the daily-bonus page opens — not at the moment of
 * the press — so it is ready by then. At the press: preloaded → shown at once; still loading → wait a few seconds;
 * preload failed (no ad for this player right now) → no Monetag this time, the next network in the admin's order
 * is used instead of a 25-second «Timeout». The preload is tied to its ymid (the same ymid must be shown). */
const WARM_TTL_MS = 10 * 60 * 1000;
const WARM_WAIT_MS = 5000;
let warm = null;           // {ymid, requestVar, state: 'loading' | 'ready' | 'failed', at, promise, error}

export function warmUpMonetag(cfg, ymid, requestVar = 'daily_bonus') {
  if (!cfg?.zone_id || cfg?.monetag === false || !ymid) return null;
  if (warm && warm.state !== 'failed' && Date.now() - warm.at < WARM_TTL_MS) return warm;
  const w = { ymid, requestVar, state: 'loading', at: Date.now() };
  w.promise = (async () => {
    try {
      const show = await loadSdk(cfg);
      await withTimeout(show({ type: 'preload', ymid, requestVar, timeout: 60 }), 65000);
      w.state = 'ready';
    } catch (e) {
      w.state = 'failed';
      w.error = norm(e);
    }
    return w;
  })();
  warm = w;
  return w;
}

/** The ymid of a fresh early preload for this placement (the caller shows the ad with it), or null. */
export function warmYmid(requestVar = 'daily_bonus') {
  if (!warm || warm.requestVar !== requestVar || Date.now() - warm.at >= WARM_TTL_MS) return null;
  if (warm.state === 'failed' && Date.now() - warm.at > 60000) return null;     // an old failure: try again
  return warm.ymid;
}

/** opts (all optional): onStep(step, data) — the admin's «Проверка рекламы» logs every step with its time;
 *  skipPreload — show at once (type 'end' preloads by itself); preloadTimeout — seconds for the preload. */
function showMonetag(cfg, ymid, requestVar, opts, step) {
  const preloadSec = Number(opts.preloadTimeout) || 15;
  return (async () => {
    let t0 = performance.now();
    step('sdk_load', { src: cfg?.sdk_src, fn: cfg?.sdk_fn || `show_${cfg?.zone_id}`, already: typeof window[cfg?.sdk_fn || `show_${cfg?.zone_id}`] === 'function' });
    const show = await loadSdk(cfg);
    step('sdk_ready', { ms: Math.round(performance.now() - t0) });
    const opts2 = { ymid: ymid || undefined, requestVar };
    let preloaded = false;
    const w = warm && ymid && warm.ymid === ymid ? warm : null;
    if (w) {
      warm = null;                                     // a preload is shown once
      if (w.state === 'loading') {
        step('warm_wait', { s: Math.round((Date.now() - w.at) / 1000) });
        await Promise.race([w.promise, new Promise((ok) => setTimeout(ok, WARM_WAIT_MS))]);
      }
      if (w.state === 'failed') {
        step('warm_failed', { code: w.error?.code, message: w.error?.message });
        throw Object.assign(new Error(w.error?.message || 'no ad'), { code: 'no_fill' });   // → the next network
      }
      step(w.state === 'ready' ? 'warm_ready' : 'warm_still_loading', { s: Math.round((Date.now() - w.at) / 1000) });
      preloaded = w.state === 'ready';
      opts.skipPreload = true;
    }
    if (!opts.skipPreload) {
      t0 = performance.now();
      step('preload_start', { timeout_s: preloadSec });
      try {
        await withTimeout(show({ type: 'preload', ...opts2, timeout: preloadSec }), (preloadSec + 5) * 1000);
        step('preload_ok', { ms: Math.round(performance.now() - t0) });
        preloaded = true;
      } catch (e) {
        const n = norm(e);
        step('preload_error', { ms: Math.round(performance.now() - t0), code: n.code, message: n.message });
        if (n.code === 'no_fill' || n.code === 'timeout') throw n;
        // other preload errors: try to show anyway (older SDK builds)
      }
    }
    t0 = performance.now();
    step('show_start', {});
    try {
      // 'timeout' limits only the loading step (the time on screen is not limited): an ad that does not open within
      // 20 s counts as «no ad» (the daily bonus is then given without it) instead of a long spinner
      const res = await withTimeout(show({ type: 'end', ...opts2, timeout: preloaded ? 20 : preloadSec }), 180000);
      step('show_closed', { ms: Math.round(performance.now() - t0), result: res ?? null });
      return res;
    } catch (e) {
      const n = norm(e);
      step('show_error', { ms: Math.round(performance.now() - t0), code: n.code, message: n.message });
      throw n;
    }
  })();
}

/* ───────── AdsGram (ads made for Telegram Mini Apps): https://docs.adsgram.ai ───────── */
const ADSGRAM_SRC = 'https://sad.adsgram.ai/js/sad.min.js';
let adsgramLoading = null;
export function loadAdsgram() {
  if (typeof window !== 'undefined' && window.Adsgram) return Promise.resolve(window.Adsgram);
  if (adsgramLoading) return adsgramLoading;
  adsgramLoading = new Promise((resolve, reject) => {
    const s = document.createElement('script');
    const tm = setTimeout(() => {                 // a hanging connection (blocked domain): give up, retry next time
      adsgramLoading = null; s.remove(); reject(Object.assign(new Error('sdk timeout'), { code: 'sdk' }));
    }, SDK_LOAD_MS);
    s.src = ADSGRAM_SRC; s.async = true;
    s.onload = () => { clearTimeout(tm); if (window.Adsgram) resolve(window.Adsgram); else { adsgramLoading = null; reject(Object.assign(new Error('sdk'), { code: 'sdk' })); } };
    s.onerror = () => { clearTimeout(tm); adsgramLoading = null; s.remove(); reject(Object.assign(new Error('sdk'), { code: 'sdk' })); };
    document.head.appendChild(s);
  });
  return adsgramLoading;
}
async function showAdsgram(cfg, opts, step) {
  const blockId = String(cfg?.adsgram?.block_id || '');
  let t0 = performance.now();
  if (!window.Telegram?.WebApp?.initData) {
    // AdsGram works only inside a Telegram Mini App (it reads Telegram's launch parameters): in a browser it would
    // spend ~30 s and fail with «Unable to retrieve launch parameters» — skip it at once (the next network is tried)
    step('adsgram_error', { code: 'sdk', description: 'AdsGram работает только внутри Telegram (Mini App) — в браузере пропущен' });
    throw Object.assign(new Error('AdsGram работает только внутри Telegram'), { code: 'sdk', adsgram: { not_telegram: true } });
  }
  step('adsgram_load', { block_id: blockId });
  const A = await loadAdsgram();
  step('adsgram_ready', { ms: Math.round(performance.now() - t0) });
  t0 = performance.now();
  step('adsgram_show', {});
  try {
    const ctrl = A.init({ blockId, ...(opts.adsgramDebug ? { debug: true } : {}) });
    const r = await withTimeout(Promise.resolve(ctrl.show()), 180000);
    step('adsgram_result', { ms: Math.round(performance.now() - t0), result: r });
    if (r && r.done === false) throw Object.assign(new Error(r.description || 'skipped'), { code: 'skipped', adsgram: r });
    return { network: 'adsgram', reward_event_type: 'valued' };
  } catch (e) {
    if (e?.code) throw e;
    const r = e || {};                                   // AdsGram rejects with {done, description, state, error}
    const d = String(r.description || r.message || 'failed');
    const code = /no.*banner|not.*found|no ads|empty/i.test(d) ? 'no_fill' : r.error === false ? 'skipped' : 'failed';
    step('adsgram_error', { ms: Math.round(performance.now() - t0), code, description: d, state: r.state });
    if (/not active|moderation/i.test(d)) {
      // the block is on moderation / switched off: the server stops sending players to AdsGram for 2 hours
      try {
        const token = localStorage.getItem('token');
        if (token) {
          fetch(`${process.env.REACT_APP_BACKEND_URL || ''}/api/ads/adsgram-inactive`, {
            method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
            body: JSON.stringify({ description: d.slice(0, 200) }),
          }).catch(() => {});
        }
      } catch (_) { /* ignore */ }
    }
    throw Object.assign(new Error(d), { code, adsgram: r });
  }
}

/** Shows ONE rewarded ad: the networks are tried in the admin's order («Monetag, если нет рекламы — AdsGram» …);
 *  the next one is used only when the first has no ad / did not load. opts.only = 'monetag' | 'adsgram' (admin tests). */
/** The player gave up on an ad that never loaded: forget the hanging show, so the next press starts a new one
 *  (otherwise the next press would get the same stuck promise back and hang again). */
export function abandonRewardedAd() { inFlight = null; }

/* ───────── more networks: RichAds · GigaPub · TADS · a network by its cabinet code (OnClickA, …) ─────────
 * Every adapter: loads its SDK (within cfg.load_timeout_ms — a hanging / blocked domain fails fast and the next network
 * is tried), calls mark() right before the ad starts (the load time for the statistics), resolves when the ad was
 * watched, rejects with {code: 'no_fill' | 'timeout' | 'sdk' | 'failed' | 'skipped'}.
 * Docs: RichAds docs.richads.com/publishers/tma-integration.html · GigaPub docs.giga.pub/integration-guide.html ·
 * TADS npm react-tads-widget (w.tads.me/widget.js, window.tads.init) · the custom network: its cabinet code. */
const scripts = {};
function loadScript(src, ready, ms) {
  if (ready()) return Promise.resolve();
  if (scripts[src]) return scripts[src];
  const p = new Promise((resolve, reject) => {
    const s = document.createElement('script');
    let settled = false;                         // a late poll of a timed-out try must not touch a newer try
    const fail = (why) => {
      if (settled) return;
      settled = true; clearTimeout(tm);
      if (scripts[src] === p) delete scripts[src];
      s.remove(); reject(Object.assign(new Error(why), { code: 'sdk' }));
    };
    const tm = setTimeout(() => fail('sdk timeout'), ms);
    s.src = src; s.async = true;
    s.onload = () => {
      let tries = 0;
      const wait = () => {                       // the global may appear a moment after the script ran
        if (settled) return;
        if (ready()) { settled = true; clearTimeout(tm); resolve(); } else if (tries++ > 30) fail('sdk: no global'); else setTimeout(wait, 100);
      };
      wait();
    };
    s.onerror = () => fail('sdk');
    document.head.appendChild(s);
  });
  scripts[src] = p;
  return p;
}
const loadMs = (cfg) => Math.max(1000, Number(cfg?.load_timeout_ms) || 3000);
const noFillText = (e) => /no.?ad|no.?fill|not.?found|empty|нет реклам/i.test(String(e?.message || e?.description || e || ''));
const closedText = (e) => /clos|skip|cancel|dismiss|interrupt|not.?(watched|complet|finish)/i.test(String(e?.message || e?.description || e || ''));
/** An ad promise that rejected without its own code → no_fill / skipped / failed. The SDKs (RichAds, GigaPub, a cabinet
 *  network) don't document a «closed» result: a rejection that says so, or one that comes ≥ 4 s after the ad started
 *  (it was playing, then the player closed it) counts as skipped — the queue stops, no second ad is shown. */
function adError(e, startedAt) {
  if (e?.code) return e;
  const code = noFillText(e) ? 'no_fill' : (closedText(e) || Date.now() - startedAt >= 4000) ? 'skipped' : 'failed';
  return Object.assign(new Error(String(e?.message || e || code)), { code });
}

let richadsCtrl = null;
async function richadsReady(cfg) {
  await loadScript('https://richinfo.co/richpartners/telegram/js/tg-ob.js', () => typeof window.TelegramAdsController === 'function', loadMs(cfg));
  if (!richadsCtrl) {
    richadsCtrl = new window.TelegramAdsController();
    richadsCtrl.initialize({ pubId: String(cfg.richads.pub_id), appId: String(cfg.richads.app_id), debug: false });
  }
  return richadsCtrl;
}
async function showRichads(cfg, mark) {
  const c = await richadsReady(cfg);
  mark();
  const t0 = Date.now();
  try {
    const r = await withTimeout(Promise.resolve(c.triggerInterstitialVideo()), 180000);
    return { reward_event_type: 'valued', sdk: r ?? null };
  } catch (e) {
    throw adError(e, t0);
  }
}

const gigaSrc = (cfg, host) => `https://${host}/script?id=${encodeURIComponent(String(cfg.gigapub.project_id))}`;
async function gigapubReady(cfg) {
  const ok = () => typeof window.showGiga === 'function';
  try { await loadScript(gigaSrc(cfg, 'ad.gigapub.tech'), ok, loadMs(cfg)); } catch (_) {
    await loadScript(gigaSrc(cfg, 'ru-ad.gigapub.tech'), ok, loadMs(cfg));     // GigaPub's backup host
  }
}
async function showGigapub(cfg, mark) {
  await gigapubReady(cfg);
  mark();
  const t0 = Date.now();
  try {
    const r = await withTimeout(Promise.resolve(window.showGiga()), 180000);
    return { reward_event_type: 'valued', sdk: r ?? null };
  } catch (e) {
    throw adError(e, t0);
  }
}

async function showTads(cfg, mark) {
  const id = String(cfg.tads.widget_id);
  await loadScript('https://w.tads.me/widget.js', () => !!(window.tads && typeof window.tads.init === 'function'), loadMs(cfg));
  let box = document.getElementById(`tads-container-${id}`);
  if (!box) { box = document.createElement('div'); box.id = `tads-container-${id}`; document.body.appendChild(box); }
  return new Promise((resolve, reject) => {
    let done = false;
    const end = (fn, v) => { if (!done) { done = true; clearTimeout(tm); fn(v); } };
    // TADS has no «closed without reward» callback: a closed ad ends here (not in 3 min), so the other ad buttons don't hang
    const tm = setTimeout(() => end(reject, Object.assign(new Error('Timeout'), { code: 'timeout' })), 90000);
    try {
      const ctrl = window.tads.init({
        widgetId: id, debug: false,
        onShowReward: () => end(resolve, { reward_event_type: 'valued' }),
        onAdsNotFound: () => end(reject, Object.assign(new Error('no ads'), { code: 'no_fill' })),
      });
      withTimeout(Promise.resolve(ctrl.loadAd()), loadMs(cfg) + 4000)
        .then(() => { mark(); return ctrl.showAd(); })
        .catch((e) => end(reject, Object.assign(new Error(String(e?.message || e || 'no ads')), { code: e?.code === 'timeout' ? 'timeout' : 'no_fill' })));
    } catch (e) { end(reject, Object.assign(new Error(String(e?.message || e)), { code: 'sdk' })); }
  });
}

function globalFn(path) {
  return String(path || '').replace(/^window\./, '').split('.').reduce((o, k) => (o == null ? undefined : o[k]), window);
}
async function showCustom(cfg, mark) {
  const c = cfg.custom || {};
  await loadScript(c.sdk_src, () => typeof globalFn(c.show_fn) === 'function', loadMs(cfg));
  let args;
  try { args = c.args ? JSON.parse(c.args) : undefined; } catch (_) { args = undefined; }
  mark();
  const t0 = Date.now();
  try {
    const fn = globalFn(c.show_fn);
    const r = await withTimeout(Promise.resolve(args === undefined ? fn() : fn(args)), 180000);
    if (r === false || r?.done === false) throw Object.assign(new Error('skipped'), { code: 'skipped' });
    return { reward_event_type: 'valued', sdk: r ?? null };
  } catch (e) {
    throw adError(e, t0);
  }
}

/* ───────── statistics of every try (POST /api/ads/telemetry, batched) and the «cool-down» of a failing network ───────── */
const tele = [];
let teleTimer = null;
function track(network, status, loadMs, placement) {
  tele.push({ network, status, load_ms: Math.round(loadMs || 0), placement: placement || '' });
  armTele(2500);
}
function armTele(ms) {
  if (teleTimer) return;
  teleTimer = setTimeout(() => {
    teleTimer = null;
    const events = tele.splice(0, 20);             // the server takes at most 20 per call — the rest go right after
    if (tele.length) armTele(300);
    let token = null;
    try { token = localStorage.getItem('token') || localStorage.getItem('ton_city_token'); } catch (_) { /* no storage */ }
    if (!token || !events.length) return;
    fetch(`${process.env.REACT_APP_BACKEND_URL || ''}/api/ads/telemetry`, {
      method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify({ events }), keepalive: true,
    }).catch(() => {});
  }, ms);
}
const fails = {};          // network → {n: failures in a row, until: ms}
function coolingDown(cfg, n) { return (fails[n]?.until || 0) > Date.now(); }
function noteResult(cfg, n, ok) {
  if (ok) { delete fails[n]; return; }
  const f = fails[n] || { n: 0, until: 0 };
  f.n += 1;
  if (f.n >= Math.max(1, Number(cfg?.cooldown_fails) || 2)) { f.until = Date.now() + Math.max(0, Number(cfg?.cooldown_min) || 4) * 60000; f.n = 0; }
  fails[n] = f;
}

function hasNetwork(cfg, n) {
  if (n === 'monetag') return cfg?.monetag !== false && !!cfg?.zone_id;
  if (n === 'adsgram') return !!cfg?.adsgram?.enabled && !!cfg?.adsgram?.block_id;
  if (n === 'richads') return !!(cfg?.richads?.pub_id && cfg?.richads?.app_id);
  if (n === 'gigapub') return !!cfg?.gigapub?.project_id;
  if (n === 'tads') return !!cfg?.tads?.widget_id;
  if (n === 'custom') return !!(cfg?.custom?.sdk_src && cfg?.custom?.show_fn);
  return false;
}
export const NETWORK_NAMES = { monetag: 'Monetag', adsgram: 'AdsGram', richads: 'RichAds', gigapub: 'GigaPub', tads: 'TADS', custom: 'Своя сеть' };

/** Background warm-up, once per app start: preconnect to the networks' hosts at once, load their SDKs a moment later
 *  (cfg.warm_delay_ms after the app is drawn — never before the game itself), so the press shows the ad without
 *  waiting for DNS / TLS / the script. Nothing is shown here. */
let warmed = false;
export function warmAdNetworks(cfg) {
  if (warmed || !cfg?.enabled || typeof document === 'undefined') return;
  warmed = true;
  for (const h of cfg.hosts || []) {
    for (const rel of ['preconnect', 'dns-prefetch']) {
      if (document.head.querySelector(`link[rel="${rel}"][href="${h}"]`)) continue;
      const l = document.createElement('link'); l.rel = rel; l.href = h; if (rel === 'preconnect') l.crossOrigin = 'anonymous';
      document.head.appendChild(l);
    }
  }
  setTimeout(() => {
    const nets = cfg.networks || [];
    if (nets.includes('richads') && hasNetwork(cfg, 'richads')) richadsReady(cfg).catch(() => {});
    if (nets.includes('gigapub') && hasNetwork(cfg, 'gigapub')) gigapubReady(cfg).catch(() => {});
    if (nets.includes('tads') && hasNetwork(cfg, 'tads')) loadScript('https://w.tads.me/widget.js', () => !!window.tads, loadMs(cfg)).catch(() => {});
    if (nets.includes('custom') && hasNetwork(cfg, 'custom')) loadScript(cfg.custom.sdk_src, () => typeof globalFn(cfg.custom.show_fn) === 'function', loadMs(cfg)).catch(() => {});
  }, Math.max(0, Number(cfg.warm_delay_ms) || 1000));
}

/** Shows ONE rewarded ad. The networks are tried in the admin's queue (cfg.networks — «авто-порядок» puts the ones
 *  with the best fill rate first); the next one is used when a network has no ad, did not load in time or failed.
 *  A network that failed `cooldown_fails` times in a row is skipped for `cooldown_min` minutes in this session.
 *  Closing the ad («skipped») stops the queue — that is the player's choice. opts.only = one network (admin tests). */
export function showRewardedAd(cfg, ymid, requestVar = 'daily_bonus', opts = {}) {
  if (inFlight) return inFlight;               // never call the SDK twice at the same time
  const step = (k, d) => { try { if (opts.onStep) opts.onStep(k, d); } catch (_) { /* ignore */ } };
  let nets;
  if (Array.isArray(cfg?.networks) && cfg.networks.length) nets = [...cfg.networks];
  else {
    const order = cfg?.order || 'monetag_first';
    nets = order === 'adsgram_first' ? ['adsgram', 'monetag'] : order === 'adsgram' ? ['adsgram'] : order === 'monetag' ? ['monetag'] : ['monetag', 'adsgram'];
  }
  nets = nets.filter((n) => hasNetwork(cfg, n));
  if (opts.only) nets = [opts.only];
  const me = (async () => {
    let last = Object.assign(new Error('no_network'), { code: 'sdk' });
    const live = nets.filter((n) => opts.only || !coolingDown(cfg, n));
    nets.filter((n) => !live.includes(n)).forEach((n) => { step('cooldown', { network: n }); track(n, 'cooldown', 0, requestVar); });
    for (const n of (live.length ? live : nets)) {
      const t0 = performance.now();
      let ready = null;
      const mark = () => { if (ready === null) ready = performance.now() - t0; };
      try {
        let res;
        if (n === 'adsgram') res = await showAdsgram(cfg, opts, (k, d) => { if (k === 'adsgram_show') mark(); step(k, d); });
        else if (n === 'monetag') res = await showMonetag(cfg, ymid, requestVar, opts, (k, d) => { if (k === 'show_start' || k === 'warm_ready' || k === 'preload_ok') mark(); step(k, d); });
        else if (n === 'richads') { step('richads_load', {}); res = await showRichads(cfg, mark); }
        else if (n === 'gigapub') { step('gigapub_load', {}); res = await showGigapub(cfg, mark); }
        else if (n === 'tads') { step('tads_load', {}); res = await showTads(cfg, mark); }
        else { step('custom_load', { name: cfg?.custom?.name }); res = await showCustom(cfg, mark); }
        noteResult(cfg, n, true);
        track(n, 'shown', ready ?? performance.now() - t0, requestVar);
        step(`${n}_done`, { load_ms: Math.round(ready ?? 0) });
        return res && typeof res === 'object' ? { network: n, ...res } : { network: n };
      } catch (e) {
        last = e;
        const code = e?.code || 'failed';
        track(n, ['no_fill', 'timeout', 'sdk', 'failed', 'skipped'].includes(code) ? code : 'failed', performance.now() - t0, requestVar);
        // the player closed / skipped the ad → no second ad; ANY other failure of a network (no ad, slow, the SDK did
        // not load, «Block … is not active», …) → the next network in the queue
        if (code === 'skipped') throw e;
        noteResult(cfg, n, false);
        step('next_network', { failed: n, code });
      }
    }
    throw last;
  })().finally(() => { if (inFlight === me) inFlight = null; });
  inFlight = me;
  return me;
}
