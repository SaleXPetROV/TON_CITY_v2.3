/**
 * A booster offer (backend/boosters.py) → a readable line: «🔁 Auto-shift 24 h», «💎 Neuro core (gift)».
 * Used by the global prompt (BoosterOfferPrompt) and Resources → «Усилители» (BoostersPanel), with the rules of
 * «Активировать» right from an offer.
 */
import { getResource, boosterName } from '@/lib/resourceConfig';
import ResIcon from '@/components/ResIcon';

const offerKind = (o) => (o.key === 'repair_all' ? 'repair_all' : String(o.key || '').replace(/_\d+h$/, ''));

/**
 * Can the offered booster be switched on right now (POST /api/boosters/offers/{id}/activate)? It needs no free
 * slot; the usual rules apply: not more than 2 effects at once (a running effect may be extended, «repair all» is
 * instant), a tier-3 buff must not be running already. `active` = GET /api/boosters → active.
 * Returns { ok } or { ok: false, reason } — `reason` is a translation key.
 */
export function offerActivation(o, active = []) {
  if (o.kind === 't3') {
    const base = (r) => String(r || '').replace(/_tutorial$/, '');
    if (active.some((a) => a.kind === 't3_buff' && base(a.resource) === base(o.resource))) return { ok: false, reason: 'boostAlreadyActive' };
    return active.length >= 2 ? { ok: false, reason: 'boostMaxTwo' } : { ok: true };
  }
  const kind = offerKind(o);
  if (kind === 'repair_all' || active.some((a) => a.kind === kind)) return { ok: true };
  return active.length >= 2 ? { ok: false, reason: 'boostMaxTwo' } : { ok: true };
}

/** The server's refusal of an offer action → the text for the player. */
export function offerError(e, t) {
  const det = e?.response?.data?.detail;
  return {
    boosters_full: t('bo_full_err'), offer_closed: t('bo_offer_closed'), boosters_limit: t('boostMaxTwo'),
    tutorial_buff_needs_business: t('boostNeedsBusiness'),
  }[det] || (typeof det === 'string' ? det : 'Error');
}

export function offerLabel(o, t, lang) {
  if (!o) return '';
  if (o.kind === 't3') {
    const res = getResource(o.resource, lang);
    return <><ResIcon id={o.resource} boost /> {boosterName(o.resource, lang) || res?.name || o.resource}</>;
  }
  const kind = offerKind(o);
  const h = o.hours;
  switch (kind) {
    case 'auto_shift': return `🔁 ${(t('passRwAutoShift') || 'Auto-shift {h}h').replace('{h}', h)}`;
    case 'warehouse_guard': return `🛡️ ${(t('passRwGuard') || 'Warehouse guard {h}h').replace('{h}', h)}`;
    case 'xp_x2': return `✨ ×2 XP · ${(t('bs_hours') || '{n} h').replace('{n}', h)}`;
    case 'repair_all': return `🔧 ${t('passRwRepair') || 'Repair all'}`;
    default: return `🎁 ${o.key || ''}`;
  }
}
