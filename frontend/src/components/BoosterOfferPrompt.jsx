/**
 * BoosterOfferPrompt — a booster that did not fit (the inventory holds 10, backend/boosters.py) waits as an
 * OFFER: take $CITY on the bonus balance instead (100 with VIP, 50 without), free a slot and take the booster (within 7 days; then it is
 * exchanged for $CITY automatically), or «Активировать» it right away (needs no slot). This dialog appears wherever the player is:
 *   • on load, if offers are pending (once per session unless new ones come),
 *   • when the server pushes a `booster_offer` notification (City Pass, minigames, chests, admin gifts…),
 *   • on the window event `boosters:offers` (CityPassPage fires it after a claim).
 * The same offers are listed in Resources → «Усилители» (BoostersPanel). Mounted inside the router (App.js).
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { useNavigate } from 'react-router-dom';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { useLanguage } from '@/context/LanguageContext';
import { useTranslation } from '@/lib/translations';
import { subscribeUserSocket } from '@/lib/userSocket';
import { fill } from '@/lib/translationsMore';
import { offerLabel, offerActivation, offerError } from '@/lib/boosterOffers';

const API = `${process.env.REACT_APP_BACKEND_URL || ''}/api`;
const auth = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem('token') || localStorage.getItem('ton_city_token')}` } });

export default function BoosterOfferPrompt({ user }) {
  const { language: lang } = useLanguage();
  const { t } = useTranslation(lang);
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const seen = useRef(new Set());               // offers already shown in this session

  const load = useCallback(async (force = false) => {
    try {
      const r = await axios.get(`${API}/boosters`, auth());
      const d = r.data || {};
      setData(d);
      const fresh = (d.offers || []).filter((o) => !seen.current.has(o.id));
      if ((d.offers || []).length && (force || fresh.length)) {
        (d.offers || []).forEach((o) => seen.current.add(o.id));
        setOpen(true);
      }
      if (!(d.offers || []).length) setOpen(false);
    } catch (_) { /* not logged in / offline */ }
  }, []);

  // keyed by the player, not the user object: App replaces it on every balance refresh
  const userKey = user?.id || user?.email || user?.wallet_address || user?.username || '';
  useEffect(() => { if (userKey) load(); }, [userKey, load]);
  useEffect(() => {
    const on = () => load(true);
    window.addEventListener('boosters:offers', on);
    return () => window.removeEventListener('boosters:offers', on);
  }, [load]);
  useEffect(() => {
    const key = userKey;
    if (!key) return undefined;
    return subscribeUserSocket(key, (m) => {
      const n = m?.type === 'notification_new' ? m.notification : null;
      if (n && (n.type === 'booster_offer' || n?.payload?.i18n_key === 'booster_offer')) load(true);
    });
  }, [userKey, load]);

  const act = async (url, okMsg) => {
    setBusy(true);
    try {
      const r = await axios.post(url, {}, auth());
      toast.success(okMsg(r.data || {}));
      window.dispatchEvent(new CustomEvent('boosters:changed'));
      await load();
    } catch (e) {
      toast.error(offerError(e, t));
      await load();
    } finally { setBusy(false); }
  };

  const offers = data?.offers || [];
  if (!open || !offers.length) return null;
  const cap = data?.capacity || { used: 0, max: 10 };
  const hasRoom = cap.used < cap.max;
  const total = offers.reduce((s, o) => s + Number(o.city || 0), 0);

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="bg-panel border-white/10 max-w-md" data-testid="booster-offer-prompt">
        <DialogHeader>
          <DialogTitle className="text-white font-unbounded">🎁 {t('bo_prompt_title')}</DialogTitle>
        </DialogHeader>
        <p className="text-sm text-text-muted">
          {fill(t('bo_prompt_text'), { max: cap.max, city: data?.swap_city ?? 100, days: data?.offer_days ?? 7 })}
        </p>
        <div className={`text-[11px] ${data?.vip ? 'text-amber-300' : 'text-text-muted'}`} data-testid="booster-offer-vip">
          {data?.vip ? `👑 ${fill(t('bo_vip_on'), { vip: data?.swap_city_vip ?? 100 })}`
            : fill(t('bo_vip_hint'), { vip: data?.swap_city_vip ?? 100, base: data?.swap_city_base ?? 50 })}
        </div>
        <div className="text-xs text-white/70" data-testid="booster-offer-capacity">{fill(t('bo_cap'), { used: cap.used, max: cap.max })}</div>
        <div className="space-y-2 max-h-72 overflow-y-auto">
          {offers.map((o) => (
            <div key={o.id} className="rounded-xl border border-amber-400/25 bg-amber-500/5 p-2.5" data-testid={`booster-offer-${o.id}`}>
              <div className="text-sm text-white font-semibold">{offerLabel(o, t, lang)}</div>
              <div className="mt-2 flex gap-2">
                <Button size="sm" className="flex-1 bg-amber-400 text-black hover:bg-amber-300" disabled={busy}
                  data-testid={`booster-offer-swap-${o.id}`}
                  onClick={() => act(`${API}/boosters/offers/${o.id}/swap`, (r) => fill(t('bo_swapped'), { city: r.city ?? o.city }))}>
                  {fill(t('bo_offer_swap'), { city: o.city })}
                </Button>
                <Button size="sm" variant="outline" className="flex-1" disabled={busy || !hasRoom} title={hasRoom ? '' : t('bo_full_err')}
                  data-testid={`booster-offer-claim-${o.id}`}
                  onClick={() => act(`${API}/boosters/offers/${o.id}/claim`, () => t('bo_claimed'))}>
                  {t('bo_offer_claim')}
                </Button>
              </div>
              {(() => {                                 // switch it on right away: needs no free slot
                const can = offerActivation(o, data?.active || []);
                return (<>
                  <Button size="sm" className="mt-2 w-full bg-emerald-500 text-black hover:bg-emerald-400" disabled={busy || !can.ok}
                    title={can.ok ? '' : t(can.reason)} data-testid={`booster-offer-activate-${o.id}`}
                    onClick={() => act(`${API}/boosters/offers/${o.id}/activate`, () => t('boostActivated'))}>
                    ⚡ {t('boostActivate')}
                  </Button>
                  {!can.ok && <div className="mt-1 text-[10px] text-amber-200/80" data-testid={`offer-activate-why-${o.id}`}>{t(can.reason)}</div>}
                </>);
              })()}
            </div>
          ))}
        </div>
        {!hasRoom && <div className="text-[11px] text-amber-200/80">{t('bo_offer_full')}</div>}
        <div className="flex flex-col sm:flex-row gap-2 pt-1">
          {offers.length > 1 && (
            <Button className="flex-1 bg-amber-400 text-black hover:bg-amber-300" disabled={busy} data-testid="booster-offer-swap-all"
              onClick={() => act(`${API}/boosters/offers/swap-all`, (r) => fill(t('bo_swapped'), { city: r.city ?? total }))}>
              {fill(t('bo_swap_all'), { city: total })}
            </Button>
          )}
          <Button variant="ghost" className="flex-1" data-testid="booster-offer-later"
            onClick={() => { setOpen(false); navigate('/resources?tab=boosters'); }}>
            {t('bo_later')}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

