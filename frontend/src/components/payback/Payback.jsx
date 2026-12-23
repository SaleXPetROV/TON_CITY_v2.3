/** «Окупаемость при идеальных условиях»: one line (button) with the number of days, a tap opens the breakdown.
 *  Server: backend/payback.py — /api/payback/business/{id} (my business) and /api/payback/type/{type}?level&price_ton
 *  (a lot on the map / for sale). The conditions are always written next to the number. */
import { useEffect, useState } from 'react';
import { TrendingUp } from 'lucide-react';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { getResource } from '@/lib/resourceConfig';
import { useUiText } from '@/lib/uiI18n';
import FitText from '@/components/ui/FitText';
// texts: src/i18n/payback.json; for every language but Russian the server's LibreTranslate text wins (backend/ui_i18n.py)
import L from '@/i18n/payback.json';
import ResIcon from '@/components/ResIcon';

const API = `${process.env.REACT_APP_BACKEND_URL || ''}/api`;

const f = (s, v) => Object.entries(v || {}).reduce((a, [k, x]) => a.split(`{${k}}`).join(String(x)), s);
const n0 = (v) => Math.round(Number(v) || 0).toLocaleString('ru-RU').replace(/ /g, ' ');
const dd = (v) => Math.ceil(Number(v) || 0);
/** the next step's line: the extra profit it adds pays it back; a level that adds no profit by itself (casino 1 → 2) —
 *  the whole business on that level; a free level-0 business — its buyout 0 → 1 (backend/payback.py, next.mode) */
const nextText = (T, nx) => (nx.days == null ? f(T.nextNever, { l: nx.level, c: n0(nx.cost_city) })
  : nx.mode === 'full' ? f(T.nextFull, { l: nx.level, c: n0(nx.cost_city), p: n0(nx.profit_city), d: dd(nx.days) })
    : f(T.next, { l: nx.level, c: n0(nx.cost_city), e: n0(nx.extra_city), d: dd(nx.days) }));

const inflight = {};                                  // url → request: two blocks of one window share one answer
const load = (url) => {
  if (!inflight[url]) {
    const tk = localStorage.getItem('token');
    inflight[url] = fetch(url, { headers: tk ? { Authorization: `Bearer ${tk}` } : {} })
      .then((r) => (r.ok ? r.json() : null)).catch(() => null).finally(() => { delete inflight[url]; });
  }
  return inflight[url];
};

/** undefined — loading, null — no answer */
function usePayback({ bizId, type, level = 1, priceTon }) {
  const [data, setData] = useState(undefined);
  useEffect(() => {
    let alive = true;
    const url = bizId ? `${API}/payback/business/${bizId}`
      : type ? `${API}/payback/type/${type}?level=${level || 1}${priceTon != null ? `&price_ton=${priceTon}` : ''}` : null;
    setData(url ? undefined : null);
    if (url) load(url).then((d) => { if (alive) setData(d); });
    return () => { alive = false; };
  }, [bizId, type, level, priceTon]);
  return data;
}

/** «Предполагаемая прибыль: n $CITY (n/1000 GRAM)/сутки» — the base market forecast, the one the payback days next to
 *  it are counted from. Too few trades to forecast → the ideal day, written as «до n» (all output sold). */
export function ProfitLine({ type, level = 1, priceTon, lang = 'ru' }) {
  const T = useUiText('payback', lang, L);
  const data = usePayback({ type, level, priceTon });
  const forecast = data?.scenarios?.base?.day?.profit_city;
  const profit = forecast ?? data?.day?.profit_city;
  if (data !== undefined && profit == null) return null;
  const city = Number(Number(profit).toFixed(Math.abs(profit) < 10 ? 1 : 0));
  const num = (v) => v.toLocaleString('en-US', { maximumFractionDigits: 4 });      // like the price in the same window
  return (
    <div className="flex flex-wrap items-center gap-x-1 text-green-400" data-testid="estimated-profit">
      <span>{T.est}:</span>
      <span className={`font-semibold tabular-nums ${city <= 0 ? 'text-amber-300' : ''}`}>
        {data === undefined ? '…' : f(forecast == null && city > 0 ? T.estMax : T.estDay, { c: num(city), g: num(city / 1000) })}
      </span>
    </div>
  );
}

/** bizId — my business; or type + level + priceTon — a lot on the map. variant 'chip' (business screen) | 'line'. */
export default function PaybackButton({ bizId, type, level = 1, priceTon, lang = 'ru', variant = 'line', className = '' }) {
  const T = useUiText('payback', lang, L);
  const data = usePayback({ bizId, type, level, priceTon });
  const [open, setOpen] = useState(false);
  if (!data || data.days === undefined) return null;
  const never = data.days === null && data.invest_city != null;
  if (data.invest_city == null && !data.day) return null;
  const observed = data.scenarios?.base;
  const projected = observed?.day?.profit_city;
  const label = observed ? (projected == null ? T.estimate : observed.days == null ? T.marketTitle
    : f(T.marketDays, {d: observed.days.toLocaleString(lang)})) : data.invest_city == null ? `${n0(data.day.profit_city)} $CITY ${T.perDay}`
    : never ? T.never : f(data.buyout ? T.buyout : T.btn, { d: dd(data.days) });
  const d = data.day || {};
  const r = getResource(d.resource, lang) || {};
  const row = (k, v, cls = 'text-white') => (
    <div className="flex justify-between gap-3 text-sm"><span className="text-white/60">{k}</span><span className={`font-semibold tabular-nums ${cls}`}>{v}</span></div>
  );
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} data-testid="payback-btn"
        className={variant === 'chip'
          ? `rounded-2xl bg-black/40 border border-emerald-400/30 px-2 py-2 flex items-center justify-center gap-1.5 text-emerald-300 font-bold text-[13px] whitespace-nowrap active:scale-95 transition-transform ${className}`
          : `w-full rounded-lg bg-emerald-500/10 border border-emerald-400/25 px-3 py-2 flex items-center gap-2 text-emerald-300 text-xs font-semibold text-left ${className}`}>
        <TrendingUp className="w-4 h-4 shrink-0" />
        {variant === 'chip'
          ? <FitText max={13} min={8} className={never ? 'text-amber-300' : ''}>{label}</FitText>
          : <span className={never ? 'text-amber-300' : ''}>{label}</span>}
      </button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="bg-void border-white/10 max-w-md max-h-[88dvh] overflow-y-auto p-4" data-testid="payback-dialog">
          <DialogHeader><DialogTitle className="text-white text-base leading-tight text-left flex items-center gap-2 pr-7"><TrendingUp className="w-5 h-5 text-emerald-400" />{T.marketTitle}</DialogTitle></DialogHeader>
          <div className="space-y-2">
            {observed && (
              <section data-testid="market-scenarios" className="rounded-xl border border-emerald-300/20 bg-emerald-400/5 p-3 text-xs">
                <div className="flex items-center justify-between gap-2 text-white/80">
                  <span>{T.reference}</span>
                  <span className="font-semibold tabular-nums text-emerald-300">{data.market?.price_city} $CITY</span>
                </div>
                {projected == null ? (
                  <p className="mt-2 leading-relaxed text-amber-200">{T.noHistory}</p>
                ) : (
                  <div className="mt-3 space-y-2 tabular-nums">
                    {['conservative', 'base', 'high'].map((key) => {
                      const value = data.scenarios[key];
                      return <div key={key} className="grid grid-cols-[1fr_auto_auto] gap-2">
                        <span className="text-white/75">{T[key]}</span>
                        <span>{value.day.profit_city?.toLocaleString(lang, {maximumFractionDigits: 2})} $CITY</span>
                        <span className="min-w-[48px] text-right text-emerald-200">{value.days == null ? '—' : value.days.toLocaleString(lang) + ' ' + T.dShort}</span>
                      </div>;
                    })}
                    <p className="text-white/70 leading-snug">{T.interpret}</p>
                  </div>
                )}
                <div className="mt-2 text-white/65">{T.tradeCount} {data.market?.trades || 0} · {data.market?.as_of || T.estimate}</div>
              </section>
            )}
            <h3 className="pt-2 text-sm font-semibold text-white">{T.title}</h3>
            {row(T.out, <><ResIcon id={d.resource} /> {n0(d.qty)} {r.name || d.resource || ''}</>)}
            {row(T.sale, `+${n0(d.gross_city)} $CITY`, 'text-green-400')}
            {row(f(T.tax, { p: Math.round((d.tax_rate || 0) * 100) }), `−${n0(d.tax_city)}`, 'text-red-300')}
            {(d.inputs || []).length > 0 && row(T.raw, `−${n0(d.inputs_city)}`, 'text-red-300')}
            {(d.inputs || []).map((x) => {
              const rr = getResource(x.resource, lang) || {};
              return <div key={x.resource} className="flex justify-between text-xs text-white/75 pl-3"><span><ResIcon id={x.resource} /> {rr.name || x.resource} · {n0(x.qty)} × {x.price_city}</span><span>−{n0(x.city)}</span></div>;
            })}
            {row(f(T.rep, { p: d.repair_pct }), `−${n0(d.repair_city)}`, 'text-red-300')}
            <div className="border-t border-white/10 pt-2">{row(T.profit, `${n0(d.profit_city)} $CITY`, d.profit_city > 0 ? 'text-emerald-300' : 'text-red-400')}</div>
            {data.invest_city != null && row(data.buyout ? T.costBuy : f(T.cost, { l: data.level }), `${n0(data.invest_city)} $CITY`)}
            {data.invest_city != null && row(T.days, never ? '—' : `~${dd(data.days)} ${T.dShort}`, never ? 'text-amber-300' : 'text-emerald-300')}
            {data.next && (
              <div className="rounded-lg bg-blue-500/10 border border-blue-400/20 p-2 text-xs text-blue-200" data-testid="payback-next">
                {nextText(T, data.next)}
              </div>
            )}
            <p className="text-[11px] text-white/70 leading-snug">{T.cond}</p>
            <p className="text-[11px] text-white/70 leading-snug">{T.note}</p>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

/** the upgrade window: one line «the upgrade pays back in ~N d» for my business */
export function UpgradePaybackLine({ bizId, lang = 'ru' }) {
  const T = useUiText('payback', lang, L);
  const [nx, setNx] = useState(null);
  useEffect(() => {
    let alive = true;
    const tk = localStorage.getItem('token');
    setNx(null);
    if (!bizId) return undefined;
    fetch(`${API}/payback/business/${bizId}`, { headers: tk ? { Authorization: `Bearer ${tk}` } : {} })
      .then((r) => (r.ok ? r.json() : null)).then((d) => { if (alive) setNx(d ? (d.scenarios ? d.scenarios.base?.next : d.next) : null); }).catch(() => {});
    return () => { alive = false; };
  }, [bizId]);
  if (!nx) return null;
  return (
    <div className="rounded-lg bg-emerald-500/10 border border-emerald-400/25 p-2 text-xs text-emerald-200 flex gap-2" data-testid="upgrade-payback">
      <TrendingUp className="w-4 h-4 shrink-0 mt-0.5" />
      <span>{nx.extra_city == null || nx.material_estimated ? T.noHistory : nx.mode === "buyout" ? T.costBuy : nextText(T, nx)}
        <MaterialLine T={T} nx={nx} lang={lang} />
        <span className="block text-emerald-200/60 mt-0.5">{T.marketTitle}</span></span>
    </div>
  );
}

/** H12: the upgrade material and the shortest time to collect it at the current market volume
 *  (backend/payback.py, next.material_days_lower_bound; null — too few trades to tell) */
function MaterialLine({ T, nx, lang }) {
  if (!nx.resource || !nx.qty) return null;
  const name = (getResource(nx.resource, lang) || {}).name || nx.resource;
  const days = nx.material_days_lower_bound;
  return (
    <span className="block mt-0.5" data-testid="upgrade-material">
      <ResIcon id={nx.resource} /> {f(T.material, { q: n0(nx.qty), r: name })}.{' '}
      {days == null ? T.materialUnknown : f(T.materialDays, { d: dd(days) })}
    </span>
  );
}
