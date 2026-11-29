/**
 * A booster offer (backend/boosters.py) → a readable line: «🔁 Auto-shift 24 h», «💎 Neuro core (gift)».
 * Used by the global prompt (BoosterOfferPrompt) and Resources → «Усилители» (BoostersPanel).
 */
import { getResource, boosterName } from '@/lib/resourceConfig';
import ResIcon from '@/components/ResIcon';

export function offerLabel(o, t, lang) {
  if (!o) return '';
  if (o.kind === 't3') {
    const res = getResource(o.resource, lang);
    return <><ResIcon id={o.resource} boost /> {boosterName(o.resource, lang) || res?.name || o.resource}</>;
  }
  const kind = o.key === 'repair_all' ? 'repair_all' : String(o.key || '').replace(/_\d+h$/, '');
  const h = o.hours;
  switch (kind) {
    case 'auto_shift': return `🔁 ${(t('passRwAutoShift') || 'Auto-shift {h}h').replace('{h}', h)}`;
    case 'warehouse_guard': return `🛡️ ${(t('passRwGuard') || 'Warehouse guard {h}h').replace('{h}', h)}`;
    case 'xp_x2': return `✨ ×2 XP · ${(t('bs_hours') || '{n} h').replace('{n}', h)}`;
    case 'repair_all': return `🔧 ${t('passRwRepair') || 'Repair all'}`;
    default: return `🎁 ${o.key || ''}`;
  }
}
