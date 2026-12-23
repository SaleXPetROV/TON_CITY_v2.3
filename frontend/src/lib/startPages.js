/**
 * Bot buttons open the Mini App on a page: t.me/<bot>/<app>?startapp=go-<name>. Telegram start parameters allow only
 * letters, digits, _ and -, so the page is a short name. The same table as backend/core/miniapp_links.py PAGES
 * (backend/tests/test_miniapp_links.py compares them). Anything else in startapp is a referral code.
 */
export const START_PAGES = {
  businesses: '/my-businesses',
  upgrade: '/my-businesses?upgrade=1',
  map: '/ton-island',
  sale: '/ton-island?sale=1',
  trading: '/trading',
  purchases: '/trading?tab=operations&sub=purchases',
  supplies: '/trading?tab=operations&sub=supplies',
  wallet: '/settings?tab=wallet',
  settings: '/settings',
  security: '/security',
  support: '/support-only',
  wiki: '/wiki',
  tasks: '/tasks',
  games: '/games',
  season: '/season',
  'city-pass': '/city-pass',
  credit: '/credit',
  marketplace: '/marketplace',
  resources: '/resources',
  analytics: '/analytics',
  leaderboard: '/leaderboard',
  community: '/community',
  alliance: '/alliance',
  chat: '/chat',
  history: '/history',
  blackout: '/blackout',
  roadmap: '/roadmap',
  calculator: '/calculator',
  more: '/more',
  terms: '/terms',
  privacy: '/privacy',
};

/** The start parameter this launch came with ('' when none). */
export function startParam() {
  try {
    const q = new URLSearchParams(window.location.search);
    return String(window.Telegram?.WebApp?.initDataUnsafe?.start_param || q.get('tgWebAppStartParam') || q.get('startapp') || '').trim();
  } catch (_) { return ''; }
}

/** 'my_businesses' — the button of lease messages sent before 23 Dec 2026. */
export const isPageStart = (sp) => sp.startsWith('go-') || sp === 'my_businesses';

/** go-<name> → the path of the page; go-wiki-<slug> → an article; null — not a page. */
export function startPagePath(sp = startParam()) {
  if (sp === 'my_businesses') return START_PAGES.businesses;
  if (!sp.startsWith('go-')) return null;
  const name = sp.slice(3);
  if (Object.prototype.hasOwnProperty.call(START_PAGES, name)) return START_PAGES[name];
  const m = /^wiki-([A-Za-z0-9_-]{1,60})$/.exec(name);
  return m ? `/wiki/${m[1]}` : null;
}
