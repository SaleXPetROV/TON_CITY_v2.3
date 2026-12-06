/**
 * SeasonPage — the season (backend/season.py), first of all the New Year one.
 * The prize pool is the hero: it is pushed live over the shared socket ({type: "season_pool"}) and grows on screen
 * (a slow poll stays as a safety net). Below: the countdown, my place and prize, the prizes by places (money to the
 * bonus balance + a skin with its buff), the standings, invited friends. «!» opens the rules — built from what the
 * admin chose (which actions count and how many points per 1000 $CITY, the friend conditions, the prizes).
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { ArrowLeft, X } from 'lucide-react';
import Sidebar from '@/components/Sidebar';
import { ScrollArea } from '@/components/ui/scroll-area';
import { FirTree } from '@/components/SeasonButton';
import TrimmedImg from '@/components/TrimmedImg';
import { useLanguage } from '@/context/LanguageContext';
import { useTranslation } from '@/lib/translations';
import { fill } from '@/lib/translationsMore';
import { ACCOUNT_PERKS, perkText } from '@/lib/skins';
import { subscribeUserSocket } from '@/lib/userSocket';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || '';
const API = `${BACKEND_URL}/api`;
const auth = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem('token') || localStorage.getItem('ton_city_token')}` } });
const LOCALE = { ru: 'ru-RU', en: 'en-US', es: 'es-ES', zh: 'zh-CN', fr: 'fr-FR', de: 'de-DE', ja: 'ja-JP', ko: 'ko-KR', id: 'id-ID' };
const reduceMotion = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

// players see money in $CITY (1 GRAM = 1000 $CITY); the server sends GRAM
const fmtCity = (ton, lang) => Number((ton || 0) * 1000).toLocaleString(LOCALE[lang] || 'ru-RU', { maximumFractionDigits: 2 });
const city = (ton, lang) => `${fmtCity(ton, lang)} $CITY`;
// the pool: kopecks while it is small, so its growth is visible; whole $CITY once it is big (the line stays short)
const fmtPool = (ton, lang) => {
  const c = Number(ton || 0) * 1000, d = c < 10000 ? 2 : 0;
  return c.toLocaleString(LOCALE[lang] || 'ru-RU', { minimumFractionDigits: d, maximumFractionDigits: d });
};
const fmtPts = (v, lang) => Number(v || 0).toLocaleString(LOCALE[lang] || 'ru-RU', { maximumFractionDigits: 0 });
const imgUrl = (u) => (!u ? null : u.startsWith('/api/') ? `${BACKEND_URL}${u}` : u);

/** The pool number: counts up to a new value and flashes gold when it grew. */
function PoolNumber({ value, lang }) {
  const [shown, setShown] = useState(value);
  const [flash, setFlash] = useState(false);
  const from = useRef(value);
  useEffect(() => {
    const a = from.current, b = value;
    from.current = value;
    if (a == null || b == null || b === a || reduceMotion()) { setShown(b); return undefined; }
    if (b > a) { setFlash(true); setTimeout(() => setFlash(false), 900); }
    const t0 = performance.now();
    let raf = 0;
    const step = (now) => {
      const k = Math.min(1, (now - t0) / 900);
      setShown(a + (b - a) * (1 - (1 - k) ** 3));
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [value]);
  return (
    <span className={`sn-pool font-unbounded tabular-nums ${flash ? 'sn-pool-flash' : ''}`} data-testid="season-pool">
      {fmtPool(shown, lang)}<span className="sn-pool-unit"> $CITY</span>
    </span>
  );
}

function useNow(ms = 1000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const i = setInterval(() => setNow(Date.now()), ms); return () => clearInterval(i); }, [ms]);
  return now;
}

function Countdown({ to, t }) {
  const now = useNow();
  const left = Math.max(0, new Date(to).getTime() - now);
  const d = Math.floor(left / 86400000);
  const hms = new Date(left % 86400000).toISOString().slice(11, 19);
  return <span className="tabular-nums">{d > 0 && `${fill(t('sn_days'), { n: d })} `}{hms}</span>;
}

const endText = (iso, lang) => new Date(iso).toLocaleString(LOCALE[lang] || 'ru-RU',
  { timeZone: 'Europe/Moscow', day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' });
const placesText = (w, t) => (w.from === w.to ? fill(t('sn_place_one'), { a: w.from }) : fill(t('sn_place_range'), { a: w.from, b: w.to }));

function useEscape(onClose) {
  useEffect(() => {
    const k = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', k);
    return () => window.removeEventListener('keydown', k);
  }, [onClose]);
}

/** A prize skin up close: the picture, its name and the buff it gives (tap on the skin in «Награды»). */
function SkinModal({ w, t, onClose }) {
  useEscape(onClose);
  const { skin } = w;
  return (
    <div className="fixed inset-0 z-[80] bg-black/70 backdrop-blur-sm flex items-end sm:items-center justify-center p-3" onClick={onClose}
      role="dialog" aria-modal="true" aria-labelledby="sn-skin-title" data-testid="season-skin-modal">
      <div className="sn-sheet relative w-full max-w-sm rounded-2xl p-5 text-center text-[#D7F3FF]" onClick={(e) => e.stopPropagation()}>
        <button type="button" onClick={onClose} aria-label={t('sn_r_ok')} className="absolute right-4 top-4 text-[#D7F3FF]/70 hover:text-white"><X className="w-5 h-5" /></button>
        <div className="text-[12.5px] text-[#D7F3FF]/70">{placesText(w, t)}</div>
        <h3 id="sn-skin-title" className="mt-1 font-unbounded text-white text-[17px]">{fill(t('sn_skin'), { name: skin.name })}</h3>
        {skin.image && (
          <div className="sn-float mt-3">
            <TrimmedImg src={imgUrl(skin.image)} alt={skin.name} className="w-full h-52 drop-shadow-[0_0_28px_rgba(255,209,102,0.35)]" data-testid="season-skin-img" />
          </div>
        )}
        <div className="mt-3 rounded-xl border border-[#FFD166]/40 bg-[#FFD166]/[0.08] px-4 py-3" data-testid="season-skin-buff">
          <div className="text-[12px] text-[#FFD166]/80">{t('sn_skin_buff')}</div>
          <div className="mt-0.5 text-[15px] font-semibold text-[#FFD166]">{skin.perk ? perkText(skin.perk, t) : t('sn_skin_no_buff')}</div>
        </div>
        <ul className="mt-3 space-y-1 text-left text-[12.5px] text-[#D7F3FF]/80 list-disc pl-4" data-testid="season-skin-scope">
          <li>{t('sn_skin_any')}</li>
          {skin.perk && <li>{t(ACCOUNT_PERKS.has(skin.perk.effect_type) ? 'sn_skin_buff_acc' : 'sn_skin_buff_here')}</li>}
        </ul>
        <button type="button" onClick={onClose} className="mt-4 w-full rounded-xl py-3 font-bold text-[#0A1230] bg-[#D7F3FF] hover:bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#5CE1FF]">{t('sn_r_ok')}</button>
      </div>
    </div>
  );
}

/** When an invited friend counts for the season (the admin's conditions) — on the page and in the rules. */
function FriendConditions({ r, t, lang, className = '' }) {
  return (
    <div className={className} data-testid="season-friend-conditions">
      <p>{t('sn_r_friends')}</p>
      <ul className="mt-1 space-y-1 list-disc pl-4">
        <li>{t(r.joined_in_season ? 'sn_r_f_new' : 'sn_r_f_link')}</li>
        <li>{t('sn_r_f_device')}</li>
        {r.min_deposit_ton > 0 && <li>{fill(t('sn_r_f_dep'), { n: fmtCity(r.min_deposit_ton, lang) })}</li>}
        {r.min_spend_ton > 0 && <li>{fill(t('sn_r_f_spend'), { n: fmtCity(r.min_spend_ton, lang) })}</li>}
      </ul>
    </div>
  );
}

function RulesModal({ s, t, lang, onClose }) {
  const dt = (iso) => new Date(iso).toLocaleString(LOCALE[lang] || 'ru-RU', { timeZone: 'Europe/Moscow', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });
  const r = s.referral;
  useEscape(onClose);
  return (
    <div className="fixed inset-0 z-[80] bg-black/70 backdrop-blur-sm flex items-end sm:items-center justify-center p-3" onClick={onClose}
      role="dialog" aria-modal="true" aria-labelledby="sn-rules-title" data-testid="season-rules">
      <div className="sn-sheet w-full max-w-md max-h-[calc(100dvh-1.5rem-var(--tg-safe-top,0px))] overflow-y-auto rounded-2xl p-5 text-[13.5px] leading-relaxed text-[#D7F3FF]"
        onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-3 mb-3">
          <h2 id="sn-rules-title" className="font-unbounded text-lg text-white">{t('sn_rules')}</h2>
          <button type="button" onClick={onClose} aria-label={t('sn_r_ok')} className="text-[#D7F3FF]/70 hover:text-white"><X className="w-5 h-5" /></button>
        </div>
        <p className="font-semibold text-white">{t('sn_r_live')}</p>
        <p className="mt-2">{fill(t('sn_r_end'), { b: dt(s.ends_at) })}{s.auto_payout && ` ${t('sn_end_auto')}`}</p>

        <h3 className="font-unbounded text-[15px] text-white mt-5 mb-2">{t('sn_r_how')}</h3>
        <ul className="space-y-1.5">
          {s.sources.map((x) => (
            <li key={x.key} className="flex justify-between gap-3 border-b border-white/5 pb-1.5">
              <span>{t(`sn_src_${x.key}`)}</span>
              <span className="text-right text-[#5CE1FF] whitespace-nowrap">{fill(t('sn_r_rate'), { n: fmtPts(x.rate, lang) })} <span className="text-[#D7F3FF]/60">{t(x.dir === 'receive' ? 'sn_r_receive' : 'sn_r_spend')}</span></span>
            </li>
          ))}
        </ul>
        <ul className="mt-3 space-y-1 text-[#D7F3FF]/80 list-disc pl-4">
          <li>{t('sn_r_real')}</li>
          <li>{t('sn_r_city')}</li>
          <li>{t('sn_r_linked')}</li>
          {s.pair_cap_ton > 0 && <li>{fill(t('sn_r_pair'), { n: fmtCity(s.pair_cap_ton, lang) })}</li>}
        </ul>

        {r && (
          <>
            <h3 className="font-unbounded text-[15px] text-white mt-5 mb-2">{t('sn_friends')}</h3>
            <FriendConditions r={r} t={t} lang={lang} />
            <p className="mt-2">{fill(t('sn_r_f_reward'), { a: fmtPts(r.points_activation, lang), p: Number(r.share_pct) })}</p>
          </>
        )}

        <h3 className="font-unbounded text-[15px] text-white mt-5 mb-2">{t('sn_rewards')}</h3>
        <ul className="space-y-1.5">
          {s.rewards.map((w) => (
            <li key={w.from} className="border-b border-white/5 pb-1.5">
              <span className="text-white">{placesText(w, t)}</span>
              {' — '}{fill(t('sn_share_each'), { p: Number(w.pct_each), v: city(w.share_ton, lang) })}
              {w.skin && <span className="block text-[#FFD166]">{fill(t('sn_skin'), { name: w.skin.name })}{w.skin.perk && `: ${perkText(w.skin.perk, t)}`}</span>}
            </li>
          ))}
        </ul>
        <ul className="mt-3 space-y-1 text-[#D7F3FF]/80 list-disc pl-4">
          <li>{t('sn_bonus_note')}</li>
          {s.min_points > 0 && <li>{fill(t('sn_r_min'), { n: fmtPts(s.min_points, lang) })}</li>}
          {s.cap_to_spend && <li>{t('sn_r_cap')}</li>}
          {s.rewards.some((w) => w.skin) && <li>{t('sn_skin_any')}</li>}
          <li>{t(s.auto_payout ? 'sn_r_fair_auto' : 'sn_r_fair')}</li>
        </ul>
        <button type="button" onClick={onClose} className="mt-5 w-full rounded-xl py-3 font-bold text-[#0A1230] bg-[#D7F3FF] hover:bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#5CE1FF]">{t('sn_r_ok')}</button>
      </div>
    </div>
  );
}

export default function SeasonPage({ user }) {
  const navigate = useNavigate();
  const location = useLocation();
  const { language: lang } = useLanguage();
  const { t } = useTranslation(lang);
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [pool, setPool] = useState(null);
  const [rules, setRules] = useState(false);
  const [skinOf, setSkinOf] = useState(null);         // the reward whose skin is open up close
  const [refLink, setRefLink] = useState(null);

  const load = useCallback(async () => {
    try {
      const r = await axios.get(`${API}/season/current`, auth());
      setData(r.data); setFailed(false);
      if (r.data?.season) setPool(r.data.season.pool_ton);
    } catch (e) { setFailed(true); }
  }, []);
  useEffect(() => { load(); const i = setInterval(load, 60000); return () => clearInterval(i); }, [load]);

  const s = data?.season;
  const sid = s?.id;
  // live pool: the server pushes every change; a slow poll covers a dropped socket
  useEffect(() => {
    const userKey = user?.id || user?.email || user?.wallet_address || user?.username;
    if (!sid || !userKey) return undefined;
    return subscribeUserSocket(userKey, (m) => {
      if (m?.type === 'season_pool' && m.season_id === sid) setPool(m.pool_ton);
      if (m?.type === 'season_finished' && m.season_id === sid) load();     // the results are in
    });
  }, [sid, user, load]);
  // the end time: the page turns to «counting the results» by itself, then to the prizes (every 5 s until paid)
  useEffect(() => {
    if (!s) return undefined;
    if (s.phase === 'active' || s.phase === 'upcoming') {
      const ms = new Date(s.phase === 'active' ? s.ends_at : s.starts_at).getTime() - Date.now() + 1500;
      if (ms > 0 && ms < 2 ** 31 - 1) { const tm = setTimeout(load, ms); return () => clearTimeout(tm); }
    }
    if (s.phase === 'ended') { const i = setInterval(load, 5000); return () => clearInterval(i); }
    return undefined;
  }, [s?.phase, s?.ends_at, s?.starts_at, load]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!sid || s?.phase !== 'active') return undefined;
    const i = setInterval(async () => {
      try { const r = await axios.get(`${API}/season/pool`); if (r.data?.season_id === sid) setPool(r.data.pool_ton); } catch (_) { /* next tick */ }
    }, 20000);
    return () => clearInterval(i);
  }, [sid, s?.phase]);
  useEffect(() => {
    if (!s?.referral) return;
    fetch(`${API}/referrals/me`, auth()).then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (d?.referral_path) setRefLink(d.telegram_link || `${window.location.origin}${d.referral_path}`); }).catch(() => {});
  }, [s?.referral]);

  // the first visit to a season: its rules open by themselves (once per season and player, on this device)
  const userKey = user?.id || user?.email || user?.wallet_address || user?.username || 'anon';
  useEffect(() => {
    if (!sid || !s || (s.phase !== 'active' && s.phase !== 'upcoming')) return;
    const key = `season_rules_seen:${sid}:${userKey}`;
    try {
      if (localStorage.getItem(key)) return;
      localStorage.setItem(key, '1');
    } catch (_) { return; }
    setRules(true);
  }, [sid, s?.phase, userKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const goBack = () => (location.key && location.key !== 'default' ? navigate(-1) : navigate('/my-businesses'));
  const me = data?.me;
  const rewardsByPlace = useMemo(() => {
    const m = {};
    (s?.rewards || []).forEach((w) => { for (let p = w.from; p <= w.to; p += 1) m[p] = w; });
    return m;
  }, [s]);
  const copyLink = async () => {
    try { await navigator.clipboard.writeText(refLink); } catch (_) {
      const ta = document.createElement('textarea'); ta.value = refLink; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove();
    }
    toast.success(t('sn_copied'));
  };

  return (
    <div className="flex h-screen bg-void" data-testid="season-page">
      <div className="sn-snowfall" aria-hidden="true" data-testid="season-snow" />
      <Sidebar user={user} />
      <div className="flex-1 overflow-hidden lg:ml-16">
        <ScrollArea className="h-full">
          <div className="px-4 lg:px-6 pb-bottom-nav max-w-lg mx-auto w-full min-w-0" style={{ paddingTop: 'calc(var(--tg-safe-top, 0px) + var(--bo-strip, 0px) + 0.75rem)' }}>
            {/* header: back · title · rules */}
            <div className="flex items-center gap-3 mb-3">
              <button type="button" onClick={goBack} aria-label={t('sn_back')} data-testid="season-back"
                className="sn-round shrink-0"><ArrowLeft className="w-5 h-5" /></button>
              <h1 className="flex-1 min-w-0 truncate font-unbounded text-[17px] sm:text-xl text-white">{t('sn_title_new_year')}</h1>
              {s && (
                <button type="button" onClick={() => setRules(true)} aria-label={t('sn_rules')} data-testid="season-rules-btn"
                  className="sn-round shrink-0 font-unbounded text-lg font-black text-[#FFD166]">!</button>
              )}
            </div>

            {!data && !failed && <div className="h-56 rounded-3xl sn-hero animate-pulse" />}
            {failed && !data && (
              <div className="rounded-2xl border border-white/10 p-5 text-center text-[#D7F3FF]">
                <p>{t('sn_load_error')}</p>
                <button type="button" onClick={load} className="mt-3 rounded-lg px-4 py-2 bg-white/10 hover:bg-white/15">{t('sn_retry')}</button>
              </div>
            )}
            {data && !s && <div className="rounded-2xl border border-white/10 p-6 text-center text-[#D7F3FF]">{t('sn_none')}</div>}

            {s && (
              <>
                {/* the hero: the prize pool */}
                <section className="sn-hero relative overflow-hidden rounded-3xl px-5 pt-6 pb-5 text-center" aria-live="polite">
                  <FirTree className="relative mx-auto w-9 h-9 mb-1" />
                  <div className="relative text-[13px] text-[#D7F3FF]/80">{t('sn_pool')}</div>
                  <div className="relative mt-1"><PoolNumber value={pool ?? s.pool_ton} lang={lang} /></div>
                  {s.phase === 'active' && <div className="relative mt-2 text-[11.5px] leading-snug text-[#2BD98A]"><i className="sn-live inline-block align-middle mr-1.5 -mt-0.5" aria-hidden="true" />{t('sn_live')}</div>}
                  <div className="relative mt-4 rounded-2xl bg-[#0A1230]/55 border border-white/10 py-2.5 px-3 text-[13px] text-[#D7F3FF]">
                    {s.phase === 'upcoming' && <>{t('sn_starts_in')} <b className="text-white"><Countdown to={s.starts_at} t={t} /></b></>}
                    {s.phase === 'active' && <>{t('sn_ends_in')} <b className="text-white"><Countdown to={s.ends_at} t={t} /></b></>}
                    {s.phase === 'ended' && t(s.auto_payout ? 'sn_ended_auto' : 'sn_ended')}
                    {s.phase === 'paid' && t('sn_paid')}
                  </div>
                  {['upcoming', 'active'].includes(s.phase) && (
                    <p className="relative mt-2 text-[12px] leading-snug text-[#D7F3FF]/80" data-testid="season-end-at">
                      {fill(t('sn_end_at'), { d: endText(s.ends_at, lang) })}{s.auto_payout && <><br />{t('sn_end_auto')}</>}
                    </p>
                  )}
                </section>

                {/* me */}
                {me && (
                  <section className="mt-3 rounded-2xl border border-[#5CE1FF]/25 bg-[#0d1838] p-4" data-testid="season-me">
                    {me.disqualified ? <p className="text-[#FF4D6D] text-sm">{t('sn_disq')}</p> : (
                      <>
                        <div className="flex items-baseline justify-between gap-3">
                          <span className="text-[13px] text-[#D7F3FF]/75">{t('sn_my_place')}</span>
                          <span className="font-unbounded text-white text-lg tabular-nums">{me.place ? `#${me.place}` : '—'}</span>
                        </div>
                        <div className="mt-0.5 text-right text-[13px] text-[#5CE1FF] tabular-nums">{fmtPts(me.points, lang)} {t('sn_points')}</div>
                        {!me.points && <p className="mt-2 text-[13px] text-[#D7F3FF]/80">{t('sn_no_points')}</p>}
                        {me.paid_prize && (
                          <p className="mt-2 text-[13px] text-[#FFD166]" data-testid="season-my-paid-prize">{fill(t('sn_got_prize'), { n: me.paid_prize.place })}{me.paid_prize.bonus_ton > 0 && ` — +${city(me.paid_prize.bonus_ton, lang)}`}
                            {me.paid_prize.skin_group && rewardsByPlace[me.paid_prize.place]?.skin && ` + ${fill(t('sn_skin'), { name: rewardsByPlace[me.paid_prize.place].skin.name })}`}</p>
                        )}
                        {!me.paid_prize && me.prize?.eligible && (me.prize.bonus_ton > 0 || me.prize.skin_group) && (
                          <p className="mt-2 text-[13px] text-[#FFD166]">{t('sn_my_prize')}: {me.prize.bonus_ton > 0 && city(me.prize.bonus_ton, lang)}
                            {rewardsByPlace[me.place]?.skin && ` + ${fill(t('sn_skin'), { name: rewardsByPlace[me.place].skin.name })}`}</p>
                        )}
                        {me.place && me.prize && !me.prize.eligible && s.min_points > 0 && <p className="mt-2 text-[13px] text-[#D7F3FF]/80">{fill(t('sn_need_min'), { n: fmtPts(s.min_points, lang) })}</p>}
                        {me.to_prize_zone > 0 && s.phase === 'active' && <p className="mt-2 text-[13px] text-[#D7F3FF]">{fill(t('sn_to_zone'), { n: fmtPts(Math.ceil(me.to_prize_zone), lang) })}</p>}
                      </>
                    )}
                  </section>
                )}

                {/* prizes */}
                <h2 className="font-unbounded text-white text-[15px] mt-6 mb-2">{t('sn_rewards')}</h2>
                <ul className="space-y-2">
                  {s.rewards.map((w) => (
                    <li key={w.from} className={`rounded-2xl border p-3 flex gap-3 items-center ${w.skin ? 'border-[#FFD166]/40 bg-[#FFD166]/[0.06]' : 'border-white/10 bg-white/[0.03]'}`}>
                      {w.skin?.image
                        ? <button type="button" onClick={() => setSkinOf(w)} aria-label={fill(t('sn_skin'), { name: w.skin.name })} data-testid={`season-skin-${w.from}`}
                            className="shrink-0 rounded-xl p-1 bg-[#0A1230]/60 hover:bg-[#FFD166]/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#FFD166]">
                            <TrimmedImg src={imgUrl(w.skin.image)} alt="" className="w-24 h-20" loading="lazy" /></button>
                        : <span className="w-12 h-12 shrink-0 rounded-xl bg-[#0A1230] border border-white/10 flex items-center justify-center font-unbounded text-[#D7F3FF] text-sm">{w.from}</span>}
                      <div className="min-w-0 flex-1">
                        <div className="text-white text-[14px]">{placesText(w, t)}</div>
                        <div className="text-[12.5px] text-[#D7F3FF]/80">{fill(t('sn_share_each'), { p: Number(w.pct_each), v: city(w.share_ton, lang) })}</div>
                        {w.skin && <div className="text-[12.5px] text-[#FFD166]">{fill(t('sn_skin'), { name: w.skin.name })}{w.skin.perk && ` · ${perkText(w.skin.perk, t)}`}</div>}
                      </div>
                    </li>
                  ))}
                </ul>
                <p className="mt-2 text-[12px] text-[#D7F3FF]/60">{t('sn_bonus_note')}{s.rewards.some((w) => w.skin) && ` ${t('sn_skin_any')}`}</p>

                {/* standings */}
                <h2 className="font-unbounded text-white text-[15px] mt-6 mb-2">{t('sn_standings')}</h2>
                {data.top.length === 0 ? <p className="text-[13px] text-[#D7F3FF]/75">{t('sn_empty_table')}</p> : (
                  <ol className="rounded-2xl border border-white/10 divide-y divide-white/5 overflow-hidden" data-testid="season-top">
                    {data.top.map((r) => (
                      <li key={r.place} className={`flex items-center gap-3 px-3 py-2 text-[13.5px] ${r.me ? 'bg-[#5CE1FF]/10' : ''} ${r.place === s.last_place ? 'border-b-2 !border-b-[#FFD166]/40' : ''}`}>
                        <span className={`w-8 shrink-0 tabular-nums font-unbounded text-[12px] ${r.place <= 3 ? 'text-[#FFD166]' : 'text-[#D7F3FF]/60'}`}>{r.place}</span>
                        <span className="flex-1 min-w-0 truncate text-white">{r.name}{r.me && <span className="text-[#5CE1FF]"> · {t('sn_you')}</span>}</span>
                        <span className="tabular-nums text-[#D7F3FF]">{fmtPts(r.points, lang)}</span>
                      </li>
                    ))}
                    {me?.place && !data.top.some((r) => r.me) && (
                      <li className="flex items-center gap-3 px-3 py-2 text-[13.5px] bg-[#5CE1FF]/10">
                        <span className="w-8 shrink-0 tabular-nums font-unbounded text-[12px] text-[#D7F3FF]/60">{me.place}</span>
                        <span className="flex-1 text-[#5CE1FF]">{t('sn_you')}</span>
                        <span className="tabular-nums text-[#D7F3FF]">{fmtPts(me.points, lang)}</span>
                      </li>
                    )}
                  </ol>
                )}

                {/* friends */}
                {s.referral && s.phase !== 'paid' && (
                  <section className="mt-6 rounded-2xl border border-[#2BD98A]/30 bg-[#2BD98A]/[0.06] p-4">
                    <h2 className="font-unbounded text-white text-[15px]">{t('sn_friends')}</h2>
                    <p className="mt-1.5 text-[13px] text-[#D7F3FF]/85">{fill(t('sn_friends_text'), { a: fmtPts(s.referral.points_activation, lang), p: Number(s.referral.share_pct) })}</p>
                    <FriendConditions r={s.referral} t={t} lang={lang} className="mt-2 text-[12.5px] text-[#D7F3FF]/80" />
                    {me?.ref_friends > 0 && <p className="mt-1 text-[13px] text-[#2BD98A]">{fill(t('sn_friends_count'), { n: me.ref_friends })}</p>}
                    {refLink && <button type="button" onClick={copyLink} className="mt-3 w-full rounded-xl py-2.5 text-[14px] font-bold text-[#0A1230] bg-[#2BD98A] hover:brightness-110 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white">{t('sn_copy_link')}</button>}
                  </section>
                )}
                <div className="h-6" />
              </>
            )}
          </div>
        </ScrollArea>
      </div>
      {rules && s && <RulesModal s={s} t={t} lang={lang} onClose={() => setRules(false)} />}
      {skinOf && <SkinModal w={skinOf} t={t} onClose={() => setSkinOf(null)} />}
      <style>{`.sn-round{width:38px;height:38px;border-radius:9999px;display:flex;align-items:center;justify-content:center;color:#D7F3FF;background:#0d1838;border:1px solid rgba(215,243,255,.35)}
.sn-round:hover{background:#14306b}.sn-round:focus-visible{outline:none;box-shadow:0 0 0 2px #5CE1FF}
.sn-hero{background:radial-gradient(120% 90% at 50% 0%,#1d4a96 0%,#122a63 45%,#0A1230 100%);border:1px solid rgba(215,243,255,.35);box-shadow:inset 0 1px 0 rgba(255,255,255,.18),0 10px 40px rgba(10,18,48,.6)}
.sn-snowfall{position:fixed;inset:0;z-index:90;pointer-events:none;overflow:hidden}
.sn-snowfall::before,.sn-snowfall::after{content:"";position:absolute;left:0;right:0;bottom:0;will-change:transform}
.sn-snowfall::before{top:-220px;opacity:.6;background-image:radial-gradient(1.5px 1.5px at 15px 25px,#fff 50%,transparent 51%),radial-gradient(1px 1px at 70px 90px,#fff 50%,transparent 51%),radial-gradient(1.5px 1.5px at 120px 40px,#fff 50%,transparent 51%),radial-gradient(1px 1px at 180px 130px,#fff 50%,transparent 51%),radial-gradient(1.2px 1.2px at 40px 160px,#fff 50%,transparent 51%),radial-gradient(1.5px 1.5px at 150px 200px,#fff 50%,transparent 51%),radial-gradient(1px 1px at 100px 120px,#fff 50%,transparent 51%),radial-gradient(1.2px 1.2px at 205px 60px,#fff 50%,transparent 51%),radial-gradient(1px 1px at 60px 215px,#fff 50%,transparent 51%);background-size:220px 220px;animation:snDrop1 14s linear infinite}
.sn-snowfall::after{top:-340px;opacity:.75;background-image:radial-gradient(3px 3px at 30px 60px,rgba(255,255,255,.95) 45%,transparent 100%),radial-gradient(2.5px 2.5px at 150px 20px,rgba(255,255,255,.95) 45%,transparent 100%),radial-gradient(3px 3px at 260px 140px,rgba(255,255,255,.95) 45%,transparent 100%),radial-gradient(2.5px 2.5px at 90px 250px,rgba(255,255,255,.95) 45%,transparent 100%),radial-gradient(3px 3px at 300px 300px,rgba(255,255,255,.95) 45%,transparent 100%),radial-gradient(2px 2px at 200px 220px,rgba(255,255,255,.95) 45%,transparent 100%),radial-gradient(2px 2px at 330px 40px,rgba(255,255,255,.95) 45%,transparent 100%);background-size:340px 340px;animation:snDrop2 21s linear infinite}
@keyframes snDrop1{from{transform:translate3d(0,0,0)}to{transform:translate3d(0,220px,0)}}
@keyframes snDrop2{from{transform:translate3d(0,0,0)}to{transform:translate3d(0,340px,0)}}
.sn-float{animation:snFloat 3.2s ease-in-out infinite alternate;will-change:transform}
@keyframes snFloat{from{transform:translateY(4px)}to{transform:translateY(-8px)}}
.sn-pool{display:inline-block;font-size:clamp(30px,9.5vw,46px);line-height:1.05;color:#fff;letter-spacing:-.01em;text-shadow:0 0 22px rgba(92,225,255,.45);transition:color .4s}
.sn-pool-unit{font-size:.38em;color:#D7F3FF;letter-spacing:0;text-shadow:none}
.sn-pool-flash{color:#FFD166;text-shadow:0 0 26px rgba(255,209,102,.7)}
.sn-live{width:7px;height:7px;border-radius:9999px;background:#2BD98A;box-shadow:0 0 0 0 rgba(43,217,138,.6);animation:snPulse 2s ease-out infinite}
@keyframes snPulse{to{box-shadow:0 0 0 7px rgba(43,217,138,0)}}
.sn-sheet{background:linear-gradient(180deg,#14306b 0%,#0A1230 40%);border:1px solid rgba(215,243,255,.3)}
@media (prefers-reduced-motion: reduce){.sn-snowfall::before,.sn-snowfall::after,.sn-float,.sn-live{animation:none}.sn-pool{transition:none}}`}</style>
    </div>
  );
}
