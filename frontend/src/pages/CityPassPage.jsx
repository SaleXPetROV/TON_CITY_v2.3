/**
 * CityPassPage — seasonal pass (backend/city_pass.py).
 * Season header + level/XP, premium purchase (real balance), the 30 levels with
 * a free reward on every level and premium extras on 1/5/10/15/20/25/30.
 * A reward is taken only by pressing «Забрать» once its level is reached.
 * Rewards are items (boosters) shown later on Resources → «Усилители».
 */
import { onProgress } from '@/lib/progressBus';
import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { Ticket, Crown, Lock, Check, Gift, Clock, Sparkles, X } from 'lucide-react';
import Sidebar from '@/components/Sidebar';
import PageHeader from '@/components/PageHeader';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { useLanguage } from '@/context/LanguageContext';
import { useTranslation } from '@/lib/translations';
import { getResource, boosterName } from '@/lib/resourceConfig';
import { fill, fmtLeft } from '@/lib/translationsMore';
import ResIcon, { BoosterIcon } from '@/components/ResIcon';
import { getT3BonusDescription } from '@/lib/t3RewardInfo';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || '';
const API = `${BACKEND_URL}/api/pass`;
const auth = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem('token') || localStorage.getItem('ton_city_token')}` } });

const LOCALE = { ru: 'ru-RU', en: 'en-US', es: 'es-ES', zh: 'zh-CN', fr: 'fr-FR', de: 'de-DE', ja: 'ja-JP', ko: 'ko-KR', id: 'id-ID' };
const fmtCity = (v) => Number(v || 0).toLocaleString('ru-RU', { maximumFractionDigits: 2 });

const XP_LABEL = {
  daily_goal: 'leagueActDailyGoal', weekly_goal: 'leagueActWeeklyGoal', shift_start: 'leagueActShift',
  repair: 'leagueActRepair', sale_per_0_01_ton: 'leagueActSale', streak_day: 'leagueActStreak', league_top: 'passXpLeagueTop',
};

// short units for the duration chip on a reward («12 ч», «3 дн»)
const H_UNIT = { ru: 'ч', en: 'h', es: 'h', zh: '小时', fr: 'h', de: 'Std', ja: '時間', ko: '시간', id: 'jam' };
const D_UNIT = { ru: 'дн', en: 'd', es: 'd', zh: '天', fr: 'j', de: 'T', ja: '日', ko: '일', id: 'hari' };
const durText = (h, lang) => (!h ? '' : h >= 48 && h % 24 === 0 ? `${h / 24} ${D_UNIT[lang] || 'd'}` : `${h} ${H_UNIT[lang] || 'h'}`);
const noHours = (s) => String(s || '').replace(/\s*\{h\}\s*\S*/, '').trim();          // «Автозапуск смен {h} ч» → «Автозапуск смен»

/** A pass reward → its picture, name, duration chip, count and one line of what it does. */
export function rewardLabel(r, t, lang) {
  const n = r.count > 1 ? r.count : 0;
  const base = { count: n, dur: durText(r.hours, lang) };
  const item = (kind, nameKey, descKey, emoji) => ({ ...base, art: (size) => <BoosterIcon kind={kind} size={size} fallback={emoji} />,
    name: noHours(t(nameKey)), desc: t(descKey) });
  switch (r.type) {
    case 'auto_shift': return item('auto_shift', 'passRwAutoShift', 'boostAutoShiftDesc', '🔁');
    case 'warehouse_guard': return item('warehouse_guard', 'passRwGuard', 'boostGuardDesc', '🛡️');
    case 'repair_all': return item('repair_all', 'passRwRepair', 'boostRepairDesc', '🔧');
    case 'streak_shield': return item('streak_shield', 'passRwShield', 'passRwShieldDesc', '🔰');
    case 't3': {
      const res = getResource(r.resource, lang);
      return { ...base, art: (size) => <ResIcon id={r.resource} boost size={size} />,
        name: boosterName(r.resource, lang) || res?.name || r.resource, desc: getT3BonusDescription(r.resource, lang) || t('passRwT3Note') };
    }
    case 'resource': {
      const res = getResource(r.resource, lang);
      return { ...base, art: (size) => <ResIcon id={r.resource} size={size} />, name: res?.name || r.resource, desc: t('passRwResourceDesc') };
    }
    default: return { ...base, art: () => <span className="text-3xl">🎁</span>, name: r.type, desc: '' };
  }
}

/** One reward as a game tile: picture, ×count in the corner, the duration chip; the state is drawn on the tile
 *  (lock / crown = not yet, a check = taken, a green glow = ready to take) — no repeated «Закрыто» text. */
function RewardTile({ r, t, lang, state, premium, big, label = true }) {
  const l = rewardLabel(r, t, lang);
  const waiting = state === 'locked' || state === 'need_premium';
  return (
    <div className={`flex flex-col items-center ${big ? 'w-[76px]' : 'w-[68px]'}`} data-testid={`pass-tile-${r.type}`}>
      <div className={`relative ${big ? 'w-[68px] h-[68px]' : 'w-[60px] h-[60px]'} rounded-2xl flex items-center justify-center border transition-shadow ${premium
        ? 'border-yellow-300/50 bg-[radial-gradient(circle_at_50%_35%,rgba(253,224,71,0.28),rgba(120,53,15,0.25)_70%)]'
        : 'border-indigo-300/25 bg-[radial-gradient(circle_at_50%_35%,rgba(129,140,248,0.28),rgba(15,23,42,0.6)_70%)]'} ${state === 'claimable'
        ? (premium ? 'ring-2 ring-yellow-300 shadow-[0_0_20px_rgba(250,204,21,0.6)]' : 'ring-2 ring-emerald-300 shadow-[0_0_20px_rgba(52,211,153,0.55)]') : ''}`}>
        <div className={waiting ? 'opacity-60 saturate-[.6]' : state === 'claimed' ? 'opacity-40' : ''}>{l.art(big ? '3.4rem' : '3rem')}</div>
        {l.dur && <span className="absolute -bottom-2 left-1/2 -translate-x-1/2 px-1.5 py-px rounded-full bg-[#0b0b14] border border-white/20 text-[9px] font-extrabold text-white whitespace-nowrap">{l.dur}</span>}
        {l.count > 0 && <span className="absolute -top-2 -right-2 min-w-[22px] h-[22px] px-1 rounded-full bg-gradient-to-b from-fuchsia-500 to-purple-700 border border-white/40 text-[10px] font-black text-white flex items-center justify-center">×{l.count}</span>}
        {state === 'claimed' && <span className="absolute inset-0 flex items-center justify-center"><span className="w-7 h-7 rounded-full bg-emerald-500 border-2 border-emerald-200 flex items-center justify-center shadow-lg"><Check className="w-4 h-4 text-white" strokeWidth={3} /></span></span>}
        {waiting && <span className="absolute -top-2 -left-2 w-[22px] h-[22px] rounded-full bg-[#0b0b14] border border-white/20 flex items-center justify-center">{state === 'need_premium' ? <Crown className="w-3 h-3 text-yellow-300" /> : <Lock className="w-3 h-3 text-white/60" />}</span>}
      </div>
      {label && <div className={`mt-2.5 text-[10px] leading-tight text-center line-clamp-3 break-words ${waiting ? 'text-white/55' : 'text-white/90'}`}>{l.name}</div>}
    </div>
  );
}

function ClaimButton({ premium, busy, onClaim, t, className = '' }) {
  return (
    <Button size="sm" className={`h-8 px-3 text-[11px] font-extrabold rounded-xl ${premium ? 'bg-gradient-to-b from-yellow-300 to-amber-500 hover:brightness-110' : 'bg-gradient-to-b from-emerald-300 to-emerald-500 hover:brightness-110'} text-black shadow-lg ${className}`}
      disabled={busy} onClick={onClaim} data-testid={premium ? 'pass-claim-premium' : 'pass-claim-free'}>
      <Gift className="w-3.5 h-3.5 mr-1" />{t('passClaim')}
    </Button>
  );
}

/** One level on the road. A regular level: the reward tile + its name and what it does + «Забрать».
 *  A premium level (1/5/10/…): two tracks side by side — «Бесплатно» | gold «Премиум». */
function LevelCard({ row, reached, current, isLast, t, lang, busy, onClaim }) {
  const prem = row.premium;
  const milestone = !!prem;
  const free = row.free;
  // dimmed when everything is taken — but not when the gold premium column still invites to buy premium
  const done = free && free.state === 'claimed' && (!prem || prem.state === 'claimed');
  const ready = (free && free.state === 'claimable') || (prem && prem.state === 'claimable');
  return (
    <div className="flex gap-3" data-testid={`pass-level-${row.level}`}>
      {/* rail */}
      <div className="relative w-10 flex-shrink-0 flex flex-col items-center">
        <div className={`absolute top-0 bottom-0 w-1 ${reached ? 'bg-gradient-to-b from-indigo-400 to-indigo-500' : 'bg-white/10'} ${isLast ? 'h-1/2' : ''}`} />
        <div className={`relative z-10 mt-3 w-10 h-10 rounded-full flex flex-col items-center justify-center text-xs font-extrabold border-2 ${
          current ? 'bg-yellow-400 text-black border-yellow-200 shadow-[0_0_18px_rgba(250,204,21,0.8)] animate-pulse'
            : reached ? 'bg-indigo-500 text-white border-indigo-300 shadow-[0_0_12px_rgba(129,140,248,0.6)]'
              : 'bg-[#0b0b12] text-white/50 border-white/15'}`}>
          {row.level}
        </div>
        <span className="relative z-10 mt-0.5 text-[8px] text-white/45">{row.xp_cost} XP</span>
      </div>
      {/* card */}
      <div className={`flex-1 min-w-0 my-1.5 rounded-2xl border overflow-hidden ${milestone
        ? 'border-yellow-400/40 bg-gradient-to-br from-indigo-500/10 via-white/[0.03] to-yellow-400/10 shadow-[0_0_24px_rgba(250,204,21,0.08)]'
        : ready ? 'border-emerald-400/40 bg-emerald-400/[0.06]' : 'border-white/10 bg-white/[0.04]'} ${done ? 'opacity-60' : ''}`}>
        {!milestone && free && (() => {
          const l = rewardLabel(free.rewards[0], t, lang);
          return (
            <div className="flex items-center gap-3 p-2.5">
              {free.rewards.map((r, i) => <RewardTile key={i} r={r} t={t} lang={lang} state={free.state} label={false} />)}
              <div className="flex-1 min-w-0">
                <div className={`text-[13px] font-bold leading-tight ${free.state === 'locked' ? 'text-white/70' : 'text-white'}`}>
                  {free.rewards.map((r) => { const x = rewardLabel(r, t, lang); return `${x.name}${x.count ? ` ×${x.count}` : ''}`; }).join(' + ')}
                </div>
                {l.desc && <div className="text-[10.5px] text-white/50 leading-snug mt-0.5 line-clamp-2">{l.desc}</div>}
              </div>
              {free.state === 'claimable' && <ClaimButton busy={busy} t={t} onClaim={() => onClaim(row.level, 'free')} />}
            </div>
          );
        })()}
        {milestone && (
          <div className="flex">
            {free && (
              <div className="flex-1 min-w-0 p-2.5 flex flex-col">
                <div className="text-[9px] font-extrabold tracking-widest text-indigo-200/80 uppercase mb-2">{t('passTrackFree')}</div>
                <div className="flex flex-wrap gap-1.5">
                  {free.rewards.map((r, i) => <RewardTile key={i} r={r} t={t} lang={lang} state={free.state} big />)}
                </div>
                {free.state === 'claimable' && <ClaimButton className="mt-2 self-start" busy={busy} t={t} onClaim={() => onClaim(row.level, 'free')} />}
              </div>
            )}
            <div className="min-w-0 max-w-[64%] flex-shrink-0 p-2.5 flex flex-col border-l border-yellow-400/25 bg-gradient-to-b from-yellow-400/[0.14] to-amber-700/[0.06]">
              <div className="text-[9px] font-extrabold tracking-widest text-yellow-300 uppercase mb-2 flex items-center gap-1"><Crown className="w-3 h-3" />{t('passTrackPremium')}</div>
              <div className="flex flex-wrap gap-1.5">
                {prem.rewards.map((r, i) => <RewardTile key={i} r={r} t={t} lang={lang} state={prem.state} premium />)}
              </div>
              {prem.state === 'claimable' && <ClaimButton premium className="mt-2 self-start" busy={busy} t={t} onClaim={() => onClaim(row.level, 'premium')} />}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default function CityPassPage({ user, refreshBalance }) {
  const navigate = useNavigate();
  const { language: lang } = useLanguage();
  const { t } = useTranslation(lang);
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try { const r = await axios.get(`${API}/me`, { ...auth(), params: { lang } }); setD(r.data); }
    catch (e) { toast.error(e?.response?.data?.detail || 'Error'); }
  }, [lang]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, [load]);
  useEffect(() => onProgress(() => load()), [load]);

  const call = async (fn, ok) => {
    setBusy(true);
    try {
      const r = await fn();
      // «Забрать всё» answers 200 with claimed: 0 when nothing could be taken — don't say «Награда получена» then
      if (r?.data && r.data.claimed === 0) toast.info(t('passNothingToClaim'));
      else toast.success(ok);
      // boosters that did not fit (inventory holds 10) → the global prompt offers $CITY instead (BoosterOfferPrompt)
      if ((r?.data?.offers || []).length) window.dispatchEvent(new CustomEvent('boosters:offers'));
      await load(); refreshBalance && refreshBalance();
    }
    catch (e) { toast.error(e?.response?.data?.detail || 'Error'); }
    finally { setBusy(false); }
  };
  const claim = (level, track) => call(() => axios.post(`${API}/claim`, { level, track }, auth()), t('passGotIt'));
  const claimAll = () => call(() => axios.post(`${API}/claim-all`, {}, auth()), t('passGotIt'));
  // rewards of the season that just ended (claimable for a few days after it)
  const claimPrev = () => call(() => axios.post(`${API}/claim-all`, {}, { ...auth(), params: { season: d.previous.season_id } }), t('passGotIt'));
  const buy = () => {
    if (!window.confirm((t('passBuyConfirm') || 'Buy premium for {p} $CITY?').replace('{p}', fmtCity(d.premium_price_city)))) return;
    (async () => {
      setBusy(true);
      try {
        const r = await axios.post(`${API}/premium`, {}, auth());
        const n = (r.data.unlocked_levels || []).length;
        toast.success(n > 0
          ? (t('passPremiumOnN') || 'Premium is on: {n} rewards are ready — press «Claim all»').replace('{n}', n)
          : t('passPremiumOn'), { duration: 6000 });
        toast.info(t('pass_paid_real'));                     // paid from the REAL balance (bonus can't be used)
        await load();
        refreshBalance && refreshBalance();
        window.scrollTo && window.scrollTo({ top: 0, behavior: 'smooth' });
      } catch (e) {
        const det = e?.response?.data?.detail;
        // not enough REAL balance: say it in the player's language
        if (e?.response?.status === 400 && /баланс|balance/i.test(String(det || ''))) toast.error(t('pass_needs_real'));
        else toast.error(det || 'Error');
      }
      finally { setBusy(false); }
    })();
  };

  const [, setTick] = useState(0);                     // the minutes left keep moving (re-render every 30 s)
  useEffect(() => { const id = setInterval(() => setTick((x) => x + 1), 30000); return () => clearInterval(id); }, []);
  // the season ended while the page is open: read it again (the server starts the next one and shows the previous)
  const endsAt = d?.ends_at ? Date.parse(d.ends_at) : 0;
  useEffect(() => {
    if (!endsAt) return undefined;
    const ms = endsAt - Date.now();
    if (ms > 2147483000) return undefined;                 // setTimeout limit (~24 days) — the next visit reloads anyway
    const id = setTimeout(() => load(), Math.max(1000, ms + 2000));
    return () => clearTimeout(id);
  }, [endsAt, load]);
  const notStarted = d?.starts_at && Date.parse(d.starts_at) > Date.now();
  const timeLeft = d?.ends_at ? fmtLeft(d.ends_at, t) : '';                       // «12д 5ч 40мин»

  return (
    <div className="flex h-screen bg-void">
      <Sidebar user={user} refreshBalance={refreshBalance} />
      <div className="flex-1 overflow-hidden lg:ml-16">
        <ScrollArea className="h-full">
          <div className="p-4 lg:px-6 lg:pt-2 lg:pb-24 pt-0 pb-28 space-y-4 max-w-3xl mx-auto w-full min-w-0">
            <PageHeader help="city-pass" icon={<Ticket className="w-6 h-6 text-indigo-300" />} title="City Pass" subtitle={d?.season_name || ''}
              closeButton={<Button variant="outline" size="icon" className="border-white/10 h-8 w-8 sm:h-10 sm:w-10" title={t('page_close')} aria-label={t('page_close')}
                  data-testid="page-close-btn" onClick={() => (window.history.length > 1 ? navigate(-1) : navigate('/my-businesses'))}>
                  <X className="w-4 h-4" />
                </Button>} />
            {!d ? <div className="text-center text-text-muted py-10">…</div> : !d.enabled ? (
              <div className="text-center text-text-muted py-10">{t('passDisabled')}</div>
            ) : (
              <>
                {d.previous && (
                  <Card className="glass-panel border-amber-400/40 bg-amber-400/10" data-testid="pass-previous">
                    <CardContent className="p-4 space-y-2">
                      <div className="text-sm font-bold text-amber-100 flex items-center gap-1.5"><Gift className="w-4 h-4" />{fill(t('passPrevTitle'), { name: d.previous.season_name })}</div>
                      <div className="text-xs text-white/80">{fill(t('passPrevText'), { n: d.previous.claimable, date: new Date(d.previous.claim_until).toLocaleString(LOCALE[lang] || 'en-US', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' }) })}</div>
                      <Button className="w-full bg-amber-400 hover:bg-amber-300 text-black font-bold" disabled={busy} onClick={claimPrev} data-testid="pass-claim-previous">
                        <Gift className="w-4 h-4 mr-1.5" />{(t('passClaimAll') || 'Claim all ({n})').replace('{n}', d.previous.claimable)}
                      </Button>
                    </CardContent>
                  </Card>
                )}
                <Card className="glass-panel border-indigo-400/30 bg-gradient-to-br from-indigo-500/15 to-purple-500/10" data-testid="pass-header">
                  <CardContent className="p-4 space-y-3">
                    <div className="flex items-center gap-3">
                      <div className="w-14 h-14 rounded-2xl bg-indigo-500/30 border border-indigo-300/40 flex flex-col items-center justify-center">
                        <span className="text-[9px] text-white/70">LV</span>
                        <span className="text-xl font-extrabold text-white leading-none">{d.level}</span>
                      </div>
                      <div className="flex-1 min-w-0">
                        <div className="flex justify-between text-xs text-white/80">
                          <span>{d.level < d.levels ? `${d.xp_in_level} / ${d.xp_per_level} XP` : t('passMaxLevel')}</span>
                          <span className="flex items-center gap-1"><Clock className="w-3 h-3" />{d.active ? fill(t('passTimeLeft'), { t: timeLeft }) : notStarted ? fill(t('passStartsIn'), { t: fmtLeft(d.starts_at, t) }) : t('passSeasonEnded')}</span>
                        </div>
                        <div className="h-2 mt-1 rounded-full bg-black/30 overflow-hidden">
                          <div className="h-full bg-gradient-to-r from-yellow-300 to-amber-400" style={{ width: `${Math.min(100, (d.xp_in_level / d.xp_per_level) * 100)}%` }} />
                        </div>
                      </div>
                    </div>
                    {d.claimable > 0 && (
                      <Button className="w-full bg-emerald-500 hover:bg-emerald-400 text-black font-bold" disabled={busy} onClick={claimAll} data-testid="pass-claim-all">
                        <Gift className="w-4 h-4 mr-1.5" />{(t('passClaimAll') || 'Claim all ({n})').replace('{n}', d.claimable)}
                      </Button>
                    )}
                  </CardContent>
                </Card>

                <Card className="glass-panel border-white/10" data-testid="pass-how-xp">
                  <CardContent className="p-4 space-y-2">
                    <div className="text-sm font-bold text-white flex items-center gap-1.5"><Sparkles className="w-4 h-4 text-yellow-300" />{t('passHowXp')}</div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 text-xs">
                      {Object.entries(d.xp_table).filter(([k]) => k !== 'daily_goal' && k !== 'weekly_goal').map(([k, v]) => v > 0 && (
                        <div key={k} className="flex justify-between rounded-lg bg-white/5 px-2.5 py-1.5">
                          <span className="text-white/80">{t(XP_LABEL[k])}</span><span className="text-yellow-300 font-semibold">+{v} XP</span>
                        </div>
                      ))}
                    </div>
                    <div className="flex justify-between rounded-lg bg-white/5 px-2.5 py-1.5 text-xs" data-testid="pass-xp-quests">
                      <span className="text-white/80">{t('passXpQuests')}</span><span className="text-yellow-300 font-semibold">{t('passXpAsOnCard')}</span>
                    </div>
                    <p className="text-[11px] text-text-muted">{t('passXpNoteNoCap')}</p>
                  </CardContent>
                </Card>

                <Card className={`glass-panel ${d.premium ? 'border-yellow-400/40' : 'border-yellow-400/25'}`} data-testid="pass-premium">
                  <CardContent className="p-4 flex items-center gap-3">
                    <Crown className="w-8 h-8 text-yellow-300 flex-shrink-0" />
                    <div className="flex-1 min-w-0">
                      <div className="text-sm font-bold text-white">{d.premium ? t('passPremiumActive') : t('passPremiumTitle')}</div>
                      <div className="text-[11px] text-text-muted">{t('passPremiumDesc')}</div>
                      {d.premium_storage_mult > 1 && (
                        <div className="text-[11px] font-semibold text-yellow-200 mt-0.5" data-testid="pass-premium-storage">
                          📦 {fill(t('passPremiumStorage'), { m: d.premium_storage_mult % 1 ? d.premium_storage_mult : d.premium_storage_mult.toFixed(0) })}
                        </div>
                      )}
                    </div>
                    {!d.premium && d.premium_price_ton && (
                      <Button className="bg-yellow-400 hover:bg-yellow-300 text-black font-bold" disabled={busy} onClick={buy} data-testid="pass-buy-premium">
                        {fmtCity(d.premium_price_city)} $CITY
                      </Button>
                    )}
                    {!d.premium && !d.premium_price_ton && (
                      <span className="text-[11px] text-yellow-300/80 font-semibold" data-testid="pass-premium-soon">{t('passPremiumSoon')}</span>
                    )}
                  </CardContent>
                </Card>

                <div className="space-y-1" data-testid="pass-levels">
                  {[0, 1, 2].map((tier) => {
                    const per = Math.ceil(d.levels / 3);
                    const rows = d.rows.slice(tier * per, (tier + 1) * per);
                    if (!rows.length) return null;
                    return (
                      <div key={tier}>
                        <div className="flex items-center gap-2 mt-3 mb-1 px-1">
                          <span className="text-[11px] font-extrabold tracking-wider text-indigo-200 uppercase">
                            {(t('passTier') || 'Levels {a}–{b}').replace('{a}', rows[0].level).replace('{b}', rows[rows.length - 1].level)}
                          </span>
                          <span className="text-[10px] text-white/45">· {rows[0].xp_cost} XP</span>
                          <span className="flex-1 h-px bg-white/10" />
                        </div>
                        {rows.map((row) => (
                          <LevelCard key={row.level} row={row} reached={row.level <= d.level} current={row.level === d.level + 1}
                            isLast={row.level === d.levels} t={t} lang={lang} busy={busy} onClaim={claim} />
                        ))}
                      </div>
                    );
                  })}
                </div>

              </>
            )}
          </div>
        </ScrollArea>
      </div>
    </div>
  );
}
