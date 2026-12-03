/**
 * BoostersPanel — Resources → «Усилители» (backend/boosters.py).
 * Active effects (auto-shift, warehouse guard, tier-3 buffs) with time left,
 * and the player's non-tradable items with an «Активировать» button.
 * Tier-3 items (`<res>_tutorial`) are activated through the existing
 * /api/resource-buffs/activate endpoint (max 2 tier-3 buffs at once).
 */
import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Zap } from 'lucide-react';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { getResource, boosterName } from '@/lib/resourceConfig';
import { buffTexts } from '@/lib/buffText';
import { fill, fmtLeft } from '@/lib/translationsMore';
import { offerLabel, offerActivation, offerError } from '@/lib/boosterOffers';
import ResIcon, { BoosterIcon } from '@/components/ResIcon';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || '';
const auth = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem('token') || localStorage.getItem('ton_city_token')}` } });

const left = (iso, t) => fmtLeft(iso, t);          // «2д 5ч 13мин»: days, hours AND minutes

export default function BoostersPanel({ t, lang, onChanged }) {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try { const r = await axios.get(`${BACKEND_URL}/api/boosters`, auth()); setD(r.data); }
    catch { setD({ items: [], t3_items: [], active: [], streak_shields: 0 }); }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {                                    // the global offer prompt changed something → reload
    const on = () => load();
    window.addEventListener('boosters:changed', on);
    return () => window.removeEventListener('boosters:changed', on);
  }, [load]);
  const decide = async (url, okMsg) => {               // an offer: take $CITY instead, or the booster (if room)
    setBusy(true);
    try {
      const r = await axios.post(url, {}, auth());
      toast.success(okMsg(r.data || {}));
      await load(); onChanged && onChanged();
    } catch (e) {
      toast.error(offerError(e, t));
      await load();
    } finally { setBusy(false); }
  };
  const [, setTick] = useState(0);                     // re-render every 30 s: the minutes left keep moving
  useEffect(() => { const id = setInterval(() => setTick((x) => x + 1), 30000); return () => clearInterval(id); }, []);

  const activate = async (url) => {
    setBusy(true);
    try { await axios.post(url, {}, auth()); toast.success(t('boostActivated')); await load(); onChanged && onChanged(); }
    catch (e) {
      const det = e?.response?.data?.detail;
      toast.error(det === 'tutorial_buff_needs_business' ? t('boostNeedsBusiness') : det === 'boosters_limit' ? t('boostMaxTwo') : (det || 'Error'));
    } finally { setBusy(false); }
  };

  if (!d) return <div className="text-center text-text-muted py-8">…</div>;
  const label = (kind, hours) => ({
    auto_shift: { icon: '🔁', title: (t('passRwAutoShift') || '').replace('{h}', hours), desc: t('boostAutoShiftDesc') },
    warehouse_guard: { icon: '🛡️', title: (t('passRwGuard') || '').replace('{h}', hours), desc: t('boostGuardDesc') },
    repair_all: { icon: '🔧', title: t('passRwRepair'), desc: t('boostRepairDesc') },
    xp_x2: { icon: '✨', title: `×2 XP · ${(t('bs_hours') || '{n} h').replace('{n}', hours)}`, desc: t('bs_eff_xp_x2') },
  }[kind] || { icon: '🎁', title: kind, desc: '' });
  const activeName = (a) => a.kind === 'auto_shift' ? `🔁 ${t('boostAutoShiftOn')}`
    : a.kind === 'warehouse_guard' ? `🛡️ ${t('boostGuardOn')}`
    : a.kind === 'xp_x2' ? `✨ ${t('bs_eff_xp_x2')}`
      : (() => { const x = buffTexts(a, t); return `${a.icon || '💎'} ${x.name}${x.effect ? ` · ${x.effect}` : ''}`; })();
  const empty = !d.items.length && !d.t3_items.length;
  // not more than 2 effects at once: boosters and tier-3 buffs together (backend core/effects.py)
  const full = d.active.length >= 2;
  const running = (kind) => d.active.some((a) => a.kind === kind);

  return (
    <div className="space-y-4" data-testid="boosters-panel">
      <Card className="glass-panel border-white/10">
        <CardContent className="p-3 sm:p-4 space-y-2">
          <div className="text-sm font-bold text-white flex items-center gap-1.5"><Zap className="w-4 h-4 text-yellow-300" />{t('boostActiveTitle')}</div>
          {d.active.length === 0 && d.streak_shields === 0 && <div className="text-xs text-text-muted">{t('boostNoneActive')}</div>}
          {d.active.map((a, i) => (
            <div key={i} className="flex justify-between items-center rounded-lg bg-emerald-500/10 border border-emerald-400/20 px-3 py-2 text-xs" data-testid={`boost-active-${a.kind}`}>
              <span className="text-white">{activeName(a)}</span>
              <span className="text-emerald-300 font-mono">{left(a.until, t)}</span>
            </div>
          ))}
          {d.streak_shields > 0 && (
            <div className="flex justify-between items-center rounded-lg bg-cyan-500/10 border border-cyan-400/20 px-3 py-2 text-xs">
              <span className="text-white">🔰 {t('passRwShield')}</span><span className="text-cyan-300 font-bold">×{d.streak_shields}</span>
            </div>
          )}
        </CardContent>
      </Card>

      {/* capacity: up to N boosters (items + gifted tier-3 units); own tier-3 resources stay on the warehouse, not here */}
      {d.capacity && (() => {
        const { used, max } = d.capacity;
        const pct = Math.min(100, (used / Math.max(1, max)) * 100);
        return (
          <div className="rounded-xl border border-white/10 bg-white/5 p-3 space-y-1.5" data-testid="boosters-capacity">
            <div className="flex justify-between text-xs">
              <span className="text-white font-semibold">{fill(t('bo_cap'), { used, max })}</span>
              {used >= max && <span className="text-amber-300">{t('bo_prompt_title')}</span>}
            </div>
            <div className="h-1.5 rounded-full bg-white/10 overflow-hidden"><div className={`h-full ${used >= max ? 'bg-amber-400' : 'bg-cyan-400'}`} style={{ width: `${pct}%` }} /></div>
            <div className="text-[11px] text-text-muted">{fill(t('bo_cap_hint'), { max })}</div>
          </div>
        );
      })()}

      {/* boosters that did not fit: take $CITY on the bonus balance, or the booster when there is room */}
      {(d.offers || []).length > 0 && (() => {
        const room = d.capacity ? d.capacity.used < d.capacity.max : false;
        const total = d.offers.reduce((sum, o) => sum + Number(o.city || 0), 0);
        return (
          <div className="rounded-xl border border-amber-400/30 bg-amber-500/5 p-3 space-y-2" data-testid="boosters-offers">
            <div className="text-sm font-bold text-amber-200">🎁 {t('bo_offers_title')}</div>
            {d.offers.map((o) => (
              <div key={o.id} className="rounded-lg bg-black/20 p-2.5 space-y-2" data-testid={`boosters-offer-${o.id}`}>
                <div className="flex justify-between gap-2 text-xs">
                  <span className="text-white font-semibold">{offerLabel(o, t, lang)}</span>
                  <span className="text-amber-200/80 whitespace-nowrap">{fill(t('bo_offer_left'), { left: left(o.expires_at, t) })}</span>
                </div>
                <div className="flex gap-2">
                  <Button size="sm" className="flex-1 bg-amber-400 text-black hover:bg-amber-300" disabled={busy}
                    data-testid={`boosters-offer-swap-${o.id}`}
                    onClick={() => decide(`${BACKEND_URL}/api/boosters/offers/${o.id}/swap`, (r) => fill(t('bo_swapped'), { city: r.city ?? o.city }))}>
                    {fill(t('bo_offer_swap'), { city: o.city })}
                  </Button>
                  <Button size="sm" variant="outline" className="flex-1" disabled={busy || !room} title={room ? '' : t('bo_full_err')}
                    data-testid={`boosters-offer-claim-${o.id}`}
                    onClick={() => decide(`${BACKEND_URL}/api/boosters/offers/${o.id}/claim`, () => t('bo_claimed'))}>
                    {t('bo_offer_claim')}
                  </Button>
                </div>
                {(() => {                               // switch it on right away: needs no free slot
                  const can = offerActivation(o, d.active);
                  return (<>
                    <Button size="sm" className="w-full bg-emerald-500 text-black hover:bg-emerald-400" disabled={busy || !can.ok}
                      title={can.ok ? '' : t(can.reason)} data-testid={`boosters-offer-activate-${o.id}`}
                      onClick={() => decide(`${BACKEND_URL}/api/boosters/offers/${o.id}/activate`, () => t('boostActivated'))}>
                      ⚡ {t('boostActivate')}
                    </Button>
                    {!can.ok && <div className="mt-1 text-[10px] text-amber-200/80" data-testid={`offer-activate-why-${o.id}`}>{t(can.reason)}</div>}
                  </>);
                })()}
              </div>
            ))}
            {!room && <div className="text-[11px] text-amber-200/80">{t('bo_offer_full')}</div>}
            <div className={`text-[11px] ${d.vip ? 'text-amber-300' : 'text-text-muted'}`} data-testid="boosters-vip-rate">
              {d.vip ? `👑 ${fill(t('bo_vip_on'), { vip: d.swap_city_vip ?? 100 })}`
                : fill(t('bo_vip_hint'), { vip: d.swap_city_vip ?? 100, base: d.swap_city_base ?? 50 })}
            </div>
            {d.offers.length > 1 && (
              <Button className="w-full bg-amber-400 text-black hover:bg-amber-300" disabled={busy} data-testid="boosters-offer-swap-all"
                onClick={() => decide(`${BACKEND_URL}/api/boosters/offers/swap-all`, (r) => fill(t('bo_swapped'), { city: r.city ?? total }))}>
                {fill(t('bo_swap_all'), { city: total })}
              </Button>
            )}
          </div>
        );
      })()}

      <div className="space-y-2" data-testid="boosters-items">
        {empty && <div className="text-center text-text-muted text-sm py-6">{t('boostEmpty')}</div>}
        {d.items.map((it) => {
          const l = label(it.kind, it.hours);
          return (
            <div key={it.key} className="flex items-center gap-3 rounded-xl border border-white/10 bg-white/5 p-3" data-testid={`boost-item-${it.key}`}>
              <div className="text-2xl"><BoosterIcon kind={it.kind} size="2.6rem" fallback={l.icon} /></div>
              <div className="flex-1 min-w-0">
                <div className="text-sm font-semibold text-white">{l.title} <span className="text-text-muted font-normal">×{it.count}</span></div>
                <div className="text-[11px] text-text-muted">{l.desc}</div>
              </div>
              <Button size="sm" disabled={busy || (full && it.kind !== 'repair_all' && !running(it.kind))} title={full ? t('boostMaxTwo') : ''}
                onClick={() => activate(`${BACKEND_URL}/api/boosters/activate/${it.key}`)} data-testid={`boost-activate-${it.key}`}>{t('boostActivate')}</Button>
            </div>
          );
        })}
        {d.t3_items.map((it) => {
          const res = getResource(it.resource, lang);
          return (
            <div key={it.key} className="flex items-center gap-3 rounded-xl res-legendary p-3" data-testid={`boost-item-${it.key}`}>
              <div className="text-2xl"><ResIcon id={it.resource} boost size="2.6rem" fallback={res?.icon || it.icon || '💎'} /></div>
              <div className="flex-1 min-w-0">
                <div className="text-sm font-semibold text-white">{boosterName(it.resource, lang) || res?.name || it.resource} <span className="text-text-muted font-normal">×{it.count}</span></div>
                {(() => {                                   // the bonus it gives when activated (+ for how long)
                  const x = buffTexts(it, t);
                  return <div className="text-[11px] text-amber-100/90" data-testid={`boost-t3-effect-${it.key}`}>{x.name}{x.effect ? ` · ${x.effect}` : ''}{it.duration_days ? ` · ${fill(t('res_info_days'), { n: it.duration_days })}` : ''}</div>;
                })()}
              </div>
              {(() => {
                // never send a request the server is sure to refuse (no 400 in the console)
                const base = String(it.key).replace(/_tutorial$/, '');
                const act = d.active.find((a) => a.kind === 't3_buff' && String(a.resource || '').replace(/_tutorial$/, '') === base);
                if (act) return <span className="text-[11px] text-emerald-300 text-right" data-testid={`boost-active-${it.key}`}>{t('boostAlreadyActive')}</span>;
                return <Button size="sm" disabled={busy || full} title={full ? t('boostMaxTwo') : ''} onClick={() => activate(`${BACKEND_URL}/api/resource-buffs/activate/${it.key}`)} data-testid={`boost-activate-${it.key}`}>{t('boostActivate')}</Button>;
              })()}
            </div>
          );
        })}
      </div>
      {full && <div className="text-[11px] text-center text-amber-200/80" data-testid="boost-limit-note">{t('boostMaxTwo')}</div>}
    </div>
  );
}
