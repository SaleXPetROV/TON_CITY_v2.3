/**
 * «Общение» → «Альянс». Without an alliance: invitations, own requests, the list / search, «Создать альянс».
 * In an alliance: header (emblem, [TAG], level, AXP to the next level, level-up), the pinned message, the alliance
 * chat button, and tabs Обзор / Участники / Казна / Заявки / Настройки. All texts: translationsAlliances.js (9 languages).
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { Users, Crown, Shield, Coins, Settings, MessageCircle, Plus, Search, X, ChevronUp, Inbox, LogOut, ChevronRight, TrendingUp } from 'lucide-react';
import { fill, fmtLeft } from '@/lib/translationsMore';
import { LeavePenaltyNotice, leaveWarning, useLivePenalty } from '@/components/alliances/LeavePenalty';
import SmartAvatar from '@/components/SmartAvatar';
import { getResource } from '@/lib/resourceConfig';
import { tBusiness } from '@/lib/translationsExtra';
import ResIcon from '@/components/ResIcon';

const API = `${process.env.REACT_APP_BACKEND_URL || ''}/api`;
const auth = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem('token') || localStorage.getItem('ton_city_token') || ''}` } });
const LANGS = { en: '🇬🇧 English', ru: '🇷🇺 Русский', es: '🇪🇸 Español', zh: '🇨🇳 中文', fr: '🇫🇷 Français', de: '🇩🇪 Deutsch', ja: '🇯🇵 日本語', ko: '🇰🇷 한국어', id: '🇮🇩 Indonesia' };
const FLAG = { en: '🇬🇧', ru: '🇷🇺', es: '🇪🇸', zh: '🇨🇳', fr: '🇫🇷', de: '🇩🇪', ja: '🇯🇵', ko: '🇰🇷', id: '🇮🇩' };
const ROLE_STYLE = { leader: 'text-amber-300 border-amber-400/50 bg-amber-400/10', deputy: 'text-fuchsia-300 border-fuchsia-400/40 bg-fuchsia-400/10',
  officer: 'text-cyan-300 border-cyan-400/40 bg-cyan-400/10', member: 'text-white/60 border-white/15 bg-white/5' };
const nf = (n, d = 0) => Number(n || 0).toLocaleString('ru-RU', { maximumFractionDigits: d });
const card = 'rounded-2xl border border-white/10 bg-white/[0.03] p-4';
const inp = 'w-full rounded-xl bg-black/40 border border-white/10 px-3 py-2 text-white text-sm outline-none focus:border-cyber-cyan/60';

function useErr(t) {
  return useCallback((e) => {
    const d = e?.response?.data?.detail;
    if (d && typeof d === 'object' && d.code) {
      const key = `al_err_${d.code}`, s = t(key);
      return s && s !== key ? fill(s, d.until ? { ...d, t: fmtLeft(d.until, t) } : d) : t('al_err_generic');
    }
    return typeof d === 'string' ? d : t('al_err_generic');
  }, [t]);
}

function Modal({ title, onClose, children, testid }) {
  return (
    // Mobile: the overlay's padding keeps the window between Telegram's top buttons (--tg-safe-top) and the bottom nav
    // (--bottom-nav-h, incl. the iOS home indicator); the title + close stay put, only the body scrolls.
    // lg+ (no bottom nav): the previous sizing.
    <div className="fixed inset-0 z-[90] bg-black/70 flex items-end sm:items-center justify-center px-4 pt-[calc(var(--tg-safe-top,0px)+0.75rem)] pb-[calc(var(--bottom-nav-h,0px)+0.75rem)] lg:p-4" onClick={onClose} data-testid={testid}>
      <div className="w-full max-w-md rounded-2xl border border-white/10 bg-[#0b1020] p-4 flex flex-col gap-3 max-h-full lg:max-h-[calc(100dvh-var(--bottom-nav-h,90px)-40px)] overflow-hidden"
        onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between gap-2 shrink-0">
          <div className="text-white font-bold">{title}</div>
          <button type="button" onClick={onClose} className="text-white/60" aria-label="close"><X className="w-5 h-5" /></button>
        </div>
        <div className="min-h-0 overflow-y-auto -mx-4 px-4 -mb-4 pb-4 space-y-3" data-testid={testid ? `${testid}-body` : undefined}>
          {children}
        </div>
      </div>
    </div>
  );
}

function Confirm({ text, lines = [], yes, onYes, onNo, t, danger }) {
  return (
    <Modal title={text} onClose={onNo} testid="al-confirm">
      {lines.length > 0 && (
        <div className="space-y-2 text-sm" data-testid="al-confirm-lines">
          {lines.map((x, i) => <p key={x} className={i === 0 ? 'text-red-200 font-semibold' : 'text-white/70'}>{x}</p>)}
        </div>
      )}
      <div className="grid grid-cols-2 gap-2">
        <button type="button" onClick={onNo} className="h-11 rounded-xl border border-white/15 text-white/80">{t('al_cancel')}</button>
        <button type="button" onClick={onYes} data-testid="al-confirm-yes"
          className={`h-11 rounded-xl font-bold ${danger ? 'bg-red-500/80 text-white' : 'bg-cyber-cyan text-black'}`}>{yes || t('al_ok')}</button>
      </div>
    </Modal>
  );
}

// emblem backgrounds (keys = alliances.EMBLEM_BGS); 'neon' is the original look
const EMBLEM_BG = {
  neon: ['#d946ef', '#06b6d4'], violet: ['#8b5cf6', '#4c1d95'], indigo: ['#6366f1', '#1e1b4b'], sky: ['#38bdf8', '#1e3a8a'],
  cyan: ['#22d3ee', '#0e7490'], teal: ['#2dd4bf', '#134e4a'], emerald: ['#34d399', '#065f46'], lime: ['#a3e635', '#3f6212'],
  gold: ['#fde047', '#b45309'], amber: ['#fbbf24', '#78350f'], orange: ['#fb923c', '#9a3412'], crimson: ['#f43f5e', '#7f1d1d'],
  rose: ['#fb7185', '#9f1239'], magenta: ['#f0abfc', '#86198f'], slate: ['#94a3b8', '#1e293b'], night: ['#334155', '#020617'],
};
const bgStyle = (k) => {
  const [c1, c2] = EMBLEM_BG[k] || EMBLEM_BG.neon;
  return { background: `linear-gradient(135deg, ${c1}, ${c2})`, borderColor: `${c1}aa`, boxShadow: `0 0 14px ${c1}40, inset 0 0 10px #ffffff22` };
};

function AllianceBadge({ a, size = 'md' }) {
  const cls = size === 'xl' ? 'w-20 h-20 text-5xl rounded-2xl' : size === 'lg' ? 'w-16 h-16 text-4xl rounded-xl' : 'w-11 h-11 text-2xl rounded-xl';
  return (
    <div className={`${cls} shrink-0 border flex items-center justify-center`} style={bgStyle(a.emblem_bg)} data-testid="al-badge">
      <span style={{ filter: 'drop-shadow(0 2px 3px rgba(0,0,0,.45))' }}>{a.emblem || '🛡️'}</span>
    </div>
  );
}

/** Emblem = picture + background colour, with a live preview of how the alliance will look. */
function EmblemPicker({ me, t, value, onChange, preview }) {
  const bgs = me.emblem_bgs?.length ? me.emblem_bgs : Object.keys(EMBLEM_BG);
  return (
    <div className="space-y-2 text-xs text-text-muted" data-testid="al-emblem-picker">
      <div className="flex items-center gap-3 rounded-xl border border-white/10 bg-black/30 p-3" data-testid="al-emblem-preview">
        <AllianceBadge a={value} size="xl" />
        <div className="min-w-0">
          <div className="text-[10px] uppercase tracking-wider text-text-muted">{t('al_preview')}</div>
          <div className="text-white font-bold truncate"><span className="text-fuchsia-300">[{preview.tag || 'TAG'}]</span> {preview.name || t('al_name')}</div>
          <div className="text-[11px] text-text-muted">{fill(t('al_level'), { n: preview.level || 1 })}</div>
        </div>
      </div>
      <span>{t('al_emblem_bg')}</span>
      <div className="grid grid-cols-8 gap-1.5">
        {bgs.map((k) => (
          <button key={k} type="button" onClick={() => onChange({ emblem_bg: k })} aria-label={k} data-testid={`al-bg-${k}`}
            className={`h-8 rounded-lg border-2 ${value.emblem_bg === k ? 'border-white' : 'border-transparent'}`}
            style={{ background: bgStyle(k).background }} />
        ))}
      </div>
      <span>{t('al_emblem')}</span>
      <div className="grid grid-cols-8 gap-1 max-h-[9.5rem] overflow-y-auto pr-0.5">
        {me.emblems.map((e) => (
          <button key={e} type="button" onClick={() => onChange({ emblem: e })}
            className={`h-9 rounded-lg text-xl ${value.emblem === e ? 'bg-fuchsia-500/30 border border-fuchsia-400/60' : 'bg-white/5 border border-transparent'}`}>{e}</button>
        ))}
      </div>
    </div>
  );
}

// ───────────────────────────── create ─────────────────────────────
function CreateModal({ me, t, onClose, onDone }) {
  const err = useErr(t);
  const [f, setF] = useState({ name: '', tag: '', emblem: me.emblems[0], emblem_bg: (me.emblem_bgs || [])[0] || 'neon', lang: 'ru', join_mode: 'request', description: '' });
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const cfg = me.config;
  const submit = async () => {
    setBusy(true);
    try { await axios.post(`${API}/alliances`, f, auth()); toast.success(t('al_ok')); onDone(); }
    catch (e) { toast.error(err(e)); }
    finally { setBusy(false); }
  };
  return (
    <Modal title={t('al_create')} onClose={onClose} testid="al-create-modal">
      <div className="text-[11px] text-amber-200/90" data-testid="al-create-reqs">
        {fill(t('al_create_reqs'), { a: cfg.create_min_pass_level, b: cfg.create_requires_business ? t('al_create_biz') : '' })}
      </div>
      <label className="block space-y-1 text-xs text-text-muted"><span>{t('al_name')} · {t('al_name_hint')}</span>
        <input className={inp} maxLength={24} value={f.name} onChange={(e) => set('name', e.target.value)} data-testid="al-create-name" /></label>
      <label className="block space-y-1 text-xs text-text-muted"><span>{t('al_tag')} · {t('al_tag_hint')}</span>
        <input className={`${inp} uppercase font-mono`} maxLength={4} value={f.tag} onChange={(e) => set('tag', e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ''))} data-testid="al-create-tag" /></label>
      <EmblemPicker me={me} t={t} value={f} onChange={(v) => setF((x) => ({ ...x, ...v }))} preview={{ name: f.name, tag: f.tag, level: 1 }} />
      <div className="grid grid-cols-2 gap-2">
        <label className="block space-y-1 text-xs text-text-muted"><span>{t('al_lang')}</span>
          <select className={inp} value={f.lang} onChange={(e) => set('lang', e.target.value)}>
            {Object.entries(LANGS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select></label>
        <label className="block space-y-1 text-xs text-text-muted"><span>{t('al_join_mode')}</span>
          <select className={inp} value={f.join_mode} onChange={(e) => set('join_mode', e.target.value)} data-testid="al-create-mode">
            {['open', 'request', 'invite'].map((m) => <option key={m} value={m}>{t(`al_mode_${m}`)}</option>)}
          </select></label>
      </div>
      <label className="block space-y-1 text-xs text-text-muted"><span>{t('al_desc')}</span>
        <textarea className={inp} rows={2} maxLength={200} value={f.description} onChange={(e) => set('description', e.target.value)} /></label>
      <button type="button" disabled={busy || f.name.trim().length < 3 || f.tag.length < 3} onClick={submit} data-testid="al-create-submit"
        className="w-full h-11 rounded-xl bg-gradient-to-r from-fuchsia-500 to-cyan-500 text-white font-bold disabled:opacity-40">
        {t('al_create')} · {nf(cfg.create_cost_city)} $CITY</button>
    </Modal>
  );
}

// ───────────────────────────── any alliance: public card ─────────────────────────────
/** Any player opens any alliance: who is in it and how much XP each member brought, the level bonuses,
 *  and the button that fits — join (open), apply / cancel (by request), accept an invitation, or nothing. */
function AllianceCard({ id, t, onClose, onChanged }) {
  const err = useErr(t);
  const [v, setV] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    try { const r = await axios.get(`${API}/alliances/${id}`, auth()); setV(r.data); }
    catch (e) { toast.error(err(e)); onClose(); }
  }, [id, err, onClose]);
  useEffect(() => { load(); }, [load]);
  const act = async (fn, okMsg) => {
    setBusy(true);
    try { const r = await fn(); if (okMsg) toast.success(okMsg(r?.data)); await load(); if (onChanged) await onChanged(); }
    catch (e) { toast.error(err(e)); }
    finally { setBusy(false); }
  };
  if (!v) return <Modal title="…" onClose={onClose} testid="al-card"><div className="text-center text-text-muted py-6">…</div></Modal>;
  const vw = v.viewer || {};
  const total = v.members.reduce((acc, m) => acc + (m.axp_total || 0), 0);
  const bonuses = (v.bonuses || []).filter((u) => !['chat', 'treasury', 'tag'].includes(u));
  const btn = 'w-full h-11 rounded-xl font-bold disabled:opacity-40';
  const note = (text) => <div className="text-center text-xs text-white/50 py-2" data-testid="al-card-note">{text}</div>;
  let action = null;
  if (vw.member_here) action = note(t('al_your_alliance'));
  else if (vw.in_alliance) action = note(t('al_already_in'));
  else if (vw.leave_penalty?.blocked) action = <LeavePenaltyNotice penalty={vw.leave_penalty} t={t} />;
  else if (vw.action === 'join' || vw.action === 'apply') {
    action = (
      <button type="button" disabled={busy} data-testid="al-card-join" className={`${btn} bg-cyber-cyan text-black`}
        onClick={() => act(() => axios.post(`${API}/alliances/${v.id}/join`, {}, auth()), (d) => (d?.status === 'joined' ? t('al_joined') : t('al_request_sent')))}>
        {vw.action === 'join' ? t('al_join') : t('al_apply')}</button>
    );
  } else if (vw.action === 'cancel_request') {
    action = (
      <div className="space-y-1.5">
        {note(t('al_requested'))}
        <button type="button" disabled={busy} data-testid="al-card-cancel" className={`${btn} border border-white/15 text-white/80`}
          onClick={() => act(() => axios.post(`${API}/alliances/${v.id}/cancel-request`, {}, auth()))}>{t('al_cancel_request')}</button>
      </div>
    );
  } else if (vw.action === 'accept_invite') {
    action = (
      <button type="button" disabled={busy} data-testid="al-card-accept" className={`${btn} bg-emerald-500 text-black`}
        onClick={() => act(() => axios.post(`${API}/alliances/invites/${vw.invite_id}/accept`, {}, auth()), () => t('al_joined'))}>{t('al_accept_invite')}</button>
    );
  } else if (vw.full) action = note(t('al_full'));
  else if (v.join_mode === 'invite') action = note(t('al_invite_only'));
  return (
    <Modal title={<span><span className="text-fuchsia-300">[{v.tag}]</span> {v.name}</span>} onClose={onClose} testid="al-card">
      <div className="flex items-center gap-3">
        <AllianceBadge a={v} size="lg" />
        <div className="min-w-0 text-xs text-text-muted space-y-0.5">
          <div>{FLAG[v.lang] || ''} {fill(t('al_level'), { n: v.level })} · {fill(t('al_members_n'), { a: v.members_count, b: v.slots })}</div>
          <div>{t('al_join_mode')}: {t(`al_mode_${v.join_mode}`)}</div>
          <div>{t('al_axp')}: <span className="text-cyan-200 font-bold">{nf(v.axp)}</span> · {t('al_tax')}: {v.tax_pct}%</div>
        </div>
      </div>
      {v.description && <div className="text-sm text-white/80 whitespace-pre-wrap break-words">{v.description}</div>}
      <div className="space-y-1" data-testid="al-card-bonuses">
        <div className="text-[11px] text-text-muted">{t('al_bonuses')}</div>
        <div className="flex flex-wrap gap-1">
          {bonuses.length ? bonuses.map((u) => <span key={u} className="px-1.5 py-0.5 rounded border border-emerald-400/40 text-emerald-200 text-[10px]">{t(`al_u_${u}`)}</span>)
            : <span className="text-[11px] text-white/40">{t('al_bonuses_none')}</span>}
        </div>
      </div>
      <div className="rounded-xl border border-white/10 divide-y divide-white/5" data-testid="al-card-members">
        <div className="flex justify-between px-2.5 py-1.5 text-[10px] uppercase tracking-wide text-text-muted"><span>{t('al_tab_members')}</span><span>{t('al_brought')}</span></div>
        {v.members.map((m, i) => (
          <div key={`${m.username}-${i}`} className="flex items-center gap-2 px-2.5 py-1.5">
            <SmartAvatar avatar={m.avatar} name={m.username} className="w-7 h-7 rounded-full shrink-0 overflow-hidden" textClassName="text-xs" />
            <div className="flex-1 min-w-0">
              <div className="text-xs text-white truncate">{m.role === 'leader' && <Crown className="w-3 h-3 inline text-amber-300 mr-1" />}{m.username}</div>
              <div className="text-[10px] text-text-muted">{t(`al_role_${m.role}`)}</div>
            </div>
            <div className="text-right shrink-0">
              <div className="text-xs text-cyan-200 font-bold">{nf(m.axp_total)}</div>
              {total > 0 && <div className="text-[10px] text-text-muted">{fill(t('al_share'), { n: Math.round((m.axp_total / total) * 100) })}</div>}
            </div>
          </div>
        ))}
      </div>
      {action}
    </Modal>
  );
}

/** List / search of alliances; a row opens the alliance card. `actions` — the quick join buttons (no alliance yet);
 *  `block` — the penalty that forbids joining: the button shows the time left. */
function AllianceList({ t, lang, onChanged, actions, block }) {
  const err = useErr(t);
  const [q, setQ] = useState('');
  const [list, setList] = useState(null);
  const [open, setOpen] = useState(null);
  const loadList = useCallback(async () => {
    try { const r = await axios.get(`${API}/alliances`, { ...auth(), params: { q, lang } }); setList(r.data.alliances || []); }
    catch (_) { setList([]); }
  }, [q, lang]);
  useEffect(() => { const id = setTimeout(loadList, q ? 300 : 0); return () => clearTimeout(id); }, [loadList, q]);
  const act = async (fn, okMsg) => {
    try { const r = await fn(); if (okMsg) toast.success(okMsg(r?.data)); if (onChanged) await onChanged(); await loadList(); }
    catch (e) { toast.error(err(e)); }
  };
  const join = (a) => act(() => axios.post(`${API}/alliances/${a.id}/join`, {}, auth()),
    (d) => (d?.status === 'joined' ? t('al_joined') : t('al_request_sent')));
  const cancel = (a) => act(() => axios.post(`${API}/alliances/${a.id}/cancel-request`, {}, auth()));
  const changed = useCallback(async () => { if (onChanged) await onChanged(); await loadList(); }, [onChanged, loadList]);
  const close = useCallback(() => setOpen(null), []);

  return (
    <div className={`${card} space-y-3`} data-testid="al-list-card">
      <div>
        <div className="text-white font-bold">{t('al_list_title')}</div>
        <div className="text-[11px] text-text-muted">{t('al_tap_to_open')}</div>
      </div>
      <div className="relative">
        <Search className="w-4 h-4 text-white/40 absolute left-3 top-1/2 -translate-y-1/2" />
        <input className={`${inp} pl-9`} placeholder={t('al_search')} value={q} onChange={(e) => setQ(e.target.value)} data-testid="al-search" />
      </div>
      {list === null ? <div className="text-center text-text-muted py-4">…</div> : list.length === 0 ? (
        <div className="text-center text-text-muted py-4 text-sm">{t('al_list_empty')}</div>
      ) : (
        <div className="divide-y divide-white/5" data-testid="al-list">
          {list.map((a) => {
            const full = a.members_count >= a.slots;
            return (
              <div key={a.id} className="py-2.5 flex items-center gap-3" data-testid={`al-row-${a.tag}`}>
                <button type="button" onClick={() => setOpen(a.id)} className="flex-1 min-w-0 flex items-center gap-3 text-left" data-testid={`al-open-${a.tag}`}>
                  <AllianceBadge a={a} />
                  <div className="flex-1 min-w-0">
                    <div className="text-white text-sm font-bold truncate"><span className="text-fuchsia-300">[{a.tag}]</span> {a.name}</div>
                    <div className="text-[11px] text-text-muted truncate">
                      {FLAG[a.lang] || ''} {fill(t('al_level'), { n: a.level })} · {fill(t('al_members_n'), { a: a.members_count, b: a.slots })}
                    </div>
                    {a.description && <div className="text-[11px] text-white/60 truncate">{a.description}</div>}
                  </div>
                  {!actions && <ChevronRight className="w-4 h-4 text-white/30 shrink-0" />}
                </button>
                {actions && (a.requested ? (
                  <button type="button" onClick={() => cancel(a)} className="h-9 px-2.5 rounded-lg border border-white/15 text-white/60 text-[11px] max-w-[7.5rem] leading-tight">{t('al_requested')}</button>
                ) : block ? (
                  <span className="text-[11px] text-red-200/80 whitespace-nowrap" data-testid={`al-blocked-${a.tag}`}>🔒 {fmtLeft(block.until, t)}</span>
                ) : full ? (
                  <span className="text-[11px] text-white/40">{t('al_full')}</span>
                ) : a.join_mode === 'invite' ? (
                  <span className="text-[11px] text-white/40 max-w-[6rem] text-right leading-tight">{t('al_invite_only')}</span>
                ) : (
                  <button type="button" onClick={() => join(a)} data-testid={`al-join-${a.tag}`}
                    className="h-9 px-3 rounded-lg bg-cyber-cyan/90 text-black text-xs font-bold shrink-0">{a.join_mode === 'open' ? t('al_join') : t('al_apply')}</button>
                ))}
              </div>
            );
          })}
        </div>
      )}
      {open && <AllianceCard id={open} t={t} onClose={close} onChanged={changed} />}
    </div>
  );
}

// ───────────────────────────── no alliance ─────────────────────────────
function NoAlliance({ me, t, lang, reload }) {
  const err = useErr(t);
  const [create, setCreate] = useState(false);
  const penalty = useLivePenalty(me.leave_penalty);
  const block = penalty?.blocked ? penalty : null;
  const act = async (fn, okMsg) => {
    try { const r = await fn(); if (okMsg) toast.success(okMsg(r?.data)); await reload(); }
    catch (e) { toast.error(err(e)); }
  };
  const answer = (inv, ok) => act(() => axios.post(`${API}/alliances/invites/${inv.id}/${ok ? 'accept' : 'decline'}`, {}, auth()),
    () => (ok ? t('al_joined') : t('al_ok')));

  return (
    <div className="space-y-3" data-testid="al-none">
      <LeavePenaltyNotice penalty={penalty} t={t} />
      <div className={`${card} space-y-2`}>
        <div className="flex items-center gap-2 text-white font-bold"><Shield className="w-5 h-5 text-fuchsia-300" />{t('al_none_title')}</div>
        <p className="text-sm text-white/70">{t('al_none_text')}</p>
        <button type="button" onClick={() => setCreate(true)} disabled={!!block} data-testid="al-create-btn"
          className="disabled:opacity-40 w-full h-11 rounded-xl bg-gradient-to-r from-fuchsia-500 to-cyan-500 text-white font-bold flex items-center justify-center gap-2">
          <Plus className="w-4 h-4" />{t('al_create')} · {nf(me.config.create_cost_city)} $CITY
        </button>
        <div className="text-[11px] text-text-muted">
          {fill(t('al_create_reqs'), { a: me.config.create_min_pass_level, b: me.config.create_requires_business ? t('al_create_biz') : '' })}
        </div>
      </div>

      {(me.invites || []).length > 0 && (
        <div className={`${card} space-y-2 border-fuchsia-400/40`} data-testid="al-invites">
          <div className="text-sm font-bold text-fuchsia-200">{t('al_invites')}</div>
          {me.invites.map((inv) => (
            <div key={inv.id} className="flex items-center gap-3">
              <AllianceBadge a={inv.alliance} />
              <div className="flex-1 min-w-0">
                <div className="text-white text-sm font-bold truncate"><span className="text-fuchsia-300">[{inv.alliance.tag}]</span> {inv.alliance.name}</div>
                <div className="text-[11px] text-text-muted">{fill(t('al_level'), { n: inv.alliance.level })} · {fill(t('al_members_n'), { a: inv.alliance.members_count, b: inv.alliance.slots })}</div>
              </div>
              <button type="button" onClick={() => answer(inv, true)} disabled={!!block} className="disabled:opacity-40 h-9 px-3 rounded-lg bg-emerald-500/80 text-white text-xs font-bold" data-testid="al-invite-accept">{t('al_accept')}</button>
              <button type="button" onClick={() => answer(inv, false)} className="h-9 px-3 rounded-lg border border-white/15 text-white/70 text-xs">{t('al_decline')}</button>
            </div>
          ))}
        </div>
      )}

      <AllianceList t={t} lang={lang} onChanged={reload} actions block={block} />
      {create && <CreateModal me={me} t={t} onClose={() => setCreate(false)} onDone={async () => { setCreate(false); await reload(); }} />}
    </div>
  );
}

// ───────────────────────────── in an alliance ─────────────────────────────
function LogLine({ x, t }) {
  const who = x.username || '';
  const amt = x.amount_city ? ` · ${nf(x.amount_city, 2)} $CITY` : '';
  const text = {
    create: `${who} ${t('al_log_create')}`, join: `${who} ${t('al_log_join')}`, leave: `${who} ${t('al_log_leave')}`,
    kick: `${who} ${t('al_log_kick')}`, deposit: `${who} ${t('al_log_deposit')}`, tax: `${t('al_log_tax')} · ${who}`,
    payout: `${t('al_log_payout')} ${who}`, level_up: fill(t('al_log_level_up'), { n: x.meta?.level }),
    role: `${who} · ${t('al_log_role')}: ${t(`al_role_${x.meta?.role || 'member'}`)}`, leader: `${who} ${t('al_log_leader')}`,
    tax_set: fill(t('al_log_tax_set'), { n: x.meta?.pct }),
  }[x.kind] || x.kind;
  const plus = x.kind === 'deposit' || x.kind === 'tax';
  const minus = x.kind === 'payout' || x.kind === 'level_up';
  return (
    <div className="flex items-center justify-between gap-2 py-1.5 text-xs">
      <span className="text-white/80 truncate min-w-0">{text}</span>
      <span className={`shrink-0 ${plus ? 'text-emerald-300' : minus ? 'text-red-300' : 'text-white/40'}`}>
        {amt ? `${plus ? '+' : minus ? '−' : ''}${nf(x.amount_city, 2)}` : ''}
        <span className="text-white/30 ml-2">{new Date(x.created_at).toLocaleDateString()}</span>
      </span>
    </div>
  );
}

function MyAlliance({ me, t, user, reload, lang }) {
  const navigate = useNavigate();
  const err = useErr(t);
  const a = me.alliance, my = me.me, can = my.can;
  const [tab, setTab] = useState('overview');
  const [confirm, setConfirm] = useState(null);
  const [openMember, setOpenMember] = useState(null);
  const [payTo, setPayTo] = useState(null);
  const [payAmt, setPayAmt] = useState('');
  const [dep, setDep] = useState('');
  const [inviteName, setInviteName] = useState('');
  const [pinned, setPinned] = useState(a.pinned || '');
  const [s, setS] = useState({ description: a.description, emblem: a.emblem, emblem_bg: a.emblem_bg, join_mode: a.join_mode, lang: a.lang, tax_pct: a.tax_pct });
  useEffect(() => { setPinned(a.pinned || ''); setS({ description: a.description, emblem: a.emblem, emblem_bg: a.emblem_bg, join_mode: a.join_mode, lang: a.lang, tax_pct: a.tax_pct }); }, [a]);

  const call = async (fn, okMsg) => {
    try { await fn(); if (okMsg) toast.success(okMsg); await reload(); return true; }
    catch (e) { toast.error(err(e)); return false; }
  };
  const nxt = a.next_level;
  const prevAxp = (me.levels[a.level - 1] || {}).axp || 0;
  const pct = nxt ? Math.max(0, Math.min(100, ((a.axp - prevAxp) / Math.max(1, nxt.axp - prevAxp)) * 100)) : 100;
  const ready = nxt && a.axp >= nxt.axp && a.treasury_city >= nxt.fee_city;
  const tabs = [['overview', Shield, t('al_tab_overview')], ['members', Users, t('al_tab_members')], ['treasury', Coins, t('al_tab_treasury')],
    ...(can.requests ? [['requests', Inbox, `${t('al_tab_requests')}${me.requests.length ? ` · ${me.requests.length}` : ''}`]] : []),
    ['settings', Settings, t('al_tab_settings')], ['all', Search, t('al_tab_all')]];
  const fc = a.forecast;
  const membersAxp = me.members.reduce((acc, m) => acc + (m.axp_total || 0), 0);
  const byContribution = [...me.members].sort((x, y) => (y.axp_total || 0) - (x.axp_total || 0));
  const bonuses = (a.bonuses || []).filter((u) => !['chat', 'treasury', 'tag'].includes(u));

  return (
    <div className="space-y-3" data-testid="al-mine">
      <LeavePenaltyNotice penalty={me.leave_penalty} t={t} />
      <div className={`${card} space-y-3 border-fuchsia-400/30 bg-gradient-to-br from-fuchsia-500/[0.07] to-cyan-500/[0.04]`}>
        <div className="flex items-center gap-3">
          <AllianceBadge a={a} size="lg" />
          <div className="flex-1 min-w-0">
            <div className="text-white text-lg font-bold truncate" data-testid="al-name"><span className="text-fuchsia-300">[{a.tag}]</span> {a.name}</div>
            <div className="text-xs text-text-muted">{FLAG[a.lang] || ''} {fill(t('al_level'), { n: a.level })} · {fill(t('al_members_n'), { a: a.members_count, b: a.slots })}</div>
            <div className={`inline-block mt-1 text-[10px] px-2 py-0.5 rounded-full border ${ROLE_STYLE[my.role]}`}>{t(`al_role_${my.role}`)}</div>
          </div>
        </div>
        <div className="space-y-1">
          <div className="flex justify-between text-[11px] text-white/70"><span>{t('al_axp')}</span><span>{nf(a.axp)}{nxt ? ` / ${nf(nxt.axp)}` : ''}</span></div>
          <div className="h-2 rounded-full bg-white/10 overflow-hidden"><div className="h-full bg-gradient-to-r from-fuchsia-500 to-cyan-400" style={{ width: `${pct}%` }} /></div>
          <div className="text-[11px] text-text-muted">{nxt ? fill(t('al_next_level'), { a: nf(nxt.axp), b: nf(nxt.fee_city) }) : t('al_max_level')}</div>
          {nxt && fc && (
            <div className="text-[11px] text-cyan-100/90 flex items-start gap-1" data-testid="al-forecast">
              <TrendingUp className="w-3.5 h-3.5 shrink-0 mt-px" />
              <span>
                {fc.days === 0 ? fill(t('al_forecast_ready'), { n: a.level + 1 })
                  : fc.days ? fill(t('al_forecast'), { p: nf(fc.pace_7d), n: a.level + 1, d: fc.days })
                    : fill(t('al_forecast_idle'), { a: nf(fc.axp_needed), n: a.level + 1 })}
                {fc.fee_missing > 0 ? ` · ${fill(t('al_fee_missing'), { a: nf(fc.fee_missing) })}` : ''}
              </span>
            </div>
          )}
        </div>
        <div className="grid grid-cols-2 gap-2">
          <button type="button" onClick={() => navigate('/chat?channel=alliance')} data-testid="al-chat-btn"
            className="h-10 rounded-xl border border-cyan-400/40 bg-cyan-500/10 text-cyan-200 text-sm font-bold flex items-center justify-center gap-2"><MessageCircle className="w-4 h-4" />{t('al_chat')}</button>
          {can.level_up && nxt ? (
            <button type="button" disabled={!ready} onClick={() => call(() => axios.post(`${API}/alliances/me/level-up`, {}, auth()), t('al_ok'))} data-testid="al-level-up"
              className="h-10 rounded-xl bg-gradient-to-r from-amber-400 to-orange-500 text-black text-sm font-bold flex items-center justify-center gap-1 disabled:opacity-40"><ChevronUp className="w-4 h-4" />{t('al_level_up')}</button>
          ) : (
            <div className="h-10 rounded-xl border border-white/10 text-white/60 text-xs flex flex-col items-center justify-center leading-tight">
              <span>{t('al_treasury_balance')}</span><span className="text-amber-200 font-bold">{nf(a.treasury_city, 2)} $CITY</span>
            </div>
          )}
        </div>
        {(a.pinned || can.pin) && (
          <div className="rounded-xl border border-amber-400/30 bg-amber-400/5 p-2.5 space-y-1.5" data-testid="al-pinned">
            <div className="text-[10px] uppercase tracking-wide text-amber-200/80">📌 {t('al_pinned')}</div>
            {can.pin ? (
              <div className="flex gap-2">
                <input className={inp} maxLength={300} value={pinned} onChange={(e) => setPinned(e.target.value)} />
                <button type="button" onClick={() => call(() => axios.put(`${API}/alliances/me/settings`, { pinned }, auth()), t('al_saved'))}
                  className="px-3 rounded-xl bg-amber-400/90 text-black text-xs font-bold shrink-0">{t('al_pin_save')}</button>
              </div>
            ) : <div className="text-sm text-white/90 whitespace-pre-wrap break-words">{a.pinned}</div>}
          </div>
        )}
      </div>

      <div className="flex flex-wrap gap-1.5" role="tablist">
        {tabs.map(([k, Icon, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)} data-testid={`al-tab-${k}`}
            className={`shrink-0 h-9 px-3 rounded-xl border text-xs font-bold flex items-center gap-1.5 ${tab === k ? 'border-fuchsia-400/60 bg-fuchsia-400/15 text-fuchsia-200' : 'border-white/10 text-white/60'}`}>
            <Icon className="w-3.5 h-3.5" />{label}
          </button>
        ))}
      </div>

      {tab === 'overview' && (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-2">
            <div className={card}><div className="text-[11px] text-text-muted">{t('al_treasury_balance')}</div><div className="text-amber-200 font-bold">{nf(a.treasury_city, 2)} $CITY</div></div>
            <div className={card} data-testid="al-my-axp"><div className="text-[11px] text-text-muted">{t('al_my_axp')}</div><div className="text-cyan-200 font-bold">{nf(my.axp_total)}</div></div>
            <div className={card}><div className="text-[11px] text-text-muted">{t('al_tax')}</div><div className="text-white font-bold">{a.tax_pct}%</div></div>
            <div className={card}><div className="text-[11px] text-text-muted">{t('al_my_contrib')}</div><div className="text-white font-bold">{nf(my.deposited_city, 2)} $CITY</div></div>
          </div>
          <div className={`${card} space-y-1.5`} data-testid="al-bonuses">
            <div className="text-sm font-bold text-white">{t('al_bonuses')}</div>
            <div className="flex flex-wrap gap-1">
              {bonuses.length ? bonuses.map((u) => <span key={u} className="px-2 py-0.5 rounded border border-emerald-400/40 text-emerald-200 text-[11px]">{t(`al_u_${u}`)}</span>)
                : <span className="text-[11px] text-white/40">{t('al_bonuses_none')}</span>}
            </div>
          </div>
          {a.description && <div className={`${card} text-sm text-white/80 whitespace-pre-wrap break-words`}>{a.description}</div>}
          <div className={`${card} space-y-1 text-[11px] text-text-muted`}>
            <div>{fill(t('al_axp_hint'), { n: me.config.axp_share_pct, a: nf(me.config.axp_daily_cap_per_player) })}</div>
            <div>{fill(t('al_tax_hint'), { n: a.tax_pct, a: me.config.tax_change_days })}</div>
          </div>
          <div className={`${card} space-y-2`} data-testid="al-levels">
            <div className="text-sm font-bold text-white">{t('al_levels')}</div>
            {me.levels.map((lv) => (
              <div key={lv.level} className={`flex items-start gap-2 text-xs ${lv.level === a.level ? 'text-white' : lv.level < a.level ? 'text-white/50' : 'text-white/70'}`}>
                <span className={`w-6 h-6 shrink-0 rounded-lg flex items-center justify-center font-bold ${lv.level <= a.level ? 'bg-fuchsia-500/30 text-fuchsia-100' : 'bg-white/5'}`}>{lv.level}</span>
                <div className="flex-1 min-w-0">
                  <div>{fill(t('al_slots_n'), { n: lv.slots })}{lv.level > 1 ? ` · ${nf(lv.axp)} ${t('al_xp_unit')} · ${nf(lv.fee_city)} $CITY` : ''}</div>
                  <div className="flex flex-wrap gap-1 mt-0.5">
                    {(lv.unlocks || []).map((u) => (
                      <span key={u} className={`px-1.5 py-0.5 rounded border text-[10px] ${(lv.live || []).includes(u) ? 'border-emerald-400/40 text-emerald-200' : 'border-white/10 text-white/50'}`}>
                        {t(`al_u_${u}`)}{(lv.live || []).includes(u) ? '' : ` · ${t('al_soon')}`}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === 'members' && (
        <div className={`${card} divide-y divide-white/5`} data-testid="al-members">
          <div className="flex justify-between pb-1.5 text-[10px] uppercase tracking-wide text-text-muted"><span>{t('al_tab_members')}</span><span>{t('al_brought')}</span></div>
          {byContribution.map((m) => {
            const mine = m.user_id === user?.id;
            const rankOf = { leader: 3, deputy: 2, officer: 1, member: 0 };
            const higher = rankOf[my.role] > rankOf[m.role];
            const canAct = !mine && (can.roles || can.kick || can.payout) && (higher || can.payout);
            return (
              <div key={m.user_id} className="py-2">
                <button type="button" disabled={!canAct} onClick={() => setOpenMember(openMember === m.user_id ? null : m.user_id)}
                  className="w-full flex items-center gap-2 text-left" data-testid={`al-member-${m.username}`}>
                  <SmartAvatar avatar={m.avatar} name={m.username} className="w-9 h-9 rounded-full shrink-0 overflow-hidden" textClassName="text-sm" />
                  <div className="flex-1 min-w-0">
                    <div className="text-sm text-white truncate">{m.role === 'leader' && <Crown className="w-3.5 h-3.5 inline text-amber-300 mr-1" />}{m.username}{mine ? ' ·' : ''}</div>
                    <div className="text-[10px] text-text-muted flex items-center gap-1.5 min-w-0">
                      <span className={`px-1.5 rounded-full border shrink-0 ${ROLE_STYLE[m.role]}`}>{t(`al_role_${m.role}`)}</span>
                      <span className="truncate">{fill(t('al_deposited'), { n: nf(m.deposited_city) })}</span>
                    </div>
                  </div>
                  <div className="text-right shrink-0" data-testid="al-member-axp">
                    <div className="text-sm text-cyan-200 font-bold">{nf(m.axp_total)}</div>
                    {membersAxp > 0 && <div className="text-[10px] text-text-muted">{fill(t('al_share'), { n: Math.round(((m.axp_total || 0) / membersAxp) * 100) })}</div>}
                  </div>
                </button>
                {openMember === m.user_id && canAct && (
                  <div className="mt-2 grid grid-cols-2 gap-1.5" data-testid="al-member-actions">
                    {can.roles && higher && ['deputy', 'officer', 'member'].filter((r) => r !== m.role && (my.role === 'leader' || r !== 'deputy')).map((r) => (
                      <button key={r} type="button" onClick={() => call(() => axios.post(`${API}/alliances/me/members/${m.user_id}/role`, { role: r }, auth()), t('al_ok'))}
                        className="h-8 rounded-lg border border-white/15 text-white/80 text-[11px]">{t(`al_make_${r}`)}</button>
                    ))}
                    {can.payout && (
                      <button type="button" onClick={() => { setPayTo(m); setPayAmt(''); }} className="h-8 rounded-lg border border-amber-400/40 text-amber-200 text-[11px]">{t('al_pay')}</button>
                    )}
                    {can.transfer && (
                      <button type="button" onClick={() => setConfirm({ text: fill(t('al_confirm_leader'), { name: m.username }), go: () => axios.post(`${API}/alliances/me/members/${m.user_id}/leader`, {}, auth()) })}
                        className="h-8 rounded-lg border border-amber-400/40 text-amber-200 text-[11px]">{t('al_make_leader')}</button>
                    )}
                    {can.kick && higher && (
                      <button type="button" onClick={() => setConfirm({ danger: true, text: fill(t('al_confirm_kick'), { name: m.username }), go: () => axios.post(`${API}/alliances/me/members/${m.user_id}/kick`, {}, auth()) })}
                        className="h-8 rounded-lg border border-red-400/40 text-red-300 text-[11px]">{t('al_kick')}</button>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {tab === 'treasury' && (
        <div className="space-y-3">
          <div className={`${card} space-y-2`}>
            <div className="flex items-baseline justify-between"><span className="text-sm text-white/80">{t('al_treasury_balance')}</span>
              <span className="text-xl text-amber-200 font-black" data-testid="al-treasury">{nf(a.treasury_city, 2)} $CITY</span></div>
            <div className="text-[11px] text-text-muted">{fill(t('al_deposit_hint'), { a: nf(me.config.deposit_min_city), b: nf(me.config.deposit_daily_cap_city) })}</div>
            <div className="flex gap-2">
              <input className={inp} inputMode="decimal" placeholder={t('al_amount')} value={dep} onChange={(e) => setDep(e.target.value.replace(/[^0-9.]/g, ''))} data-testid="al-deposit-input" />
              <button type="button" disabled={!Number(dep)} data-testid="al-deposit-btn"
                onClick={async () => { if (await call(() => axios.post(`${API}/alliances/me/deposit`, { amount_city: Number(dep) }, auth()), t('al_ok'))) setDep(''); }}
                className="px-4 rounded-xl bg-gradient-to-r from-green-500 to-emerald-600 text-white text-sm font-bold shrink-0 disabled:opacity-40">{t('al_deposit')}</button>
            </div>
          </div>
          <div className={`${card} divide-y divide-white/5`} data-testid="al-log">
            <div className="text-sm font-bold text-white pb-1">{t('al_log')}</div>
            {me.log.length === 0 ? <div className="text-xs text-text-muted py-2">{t('al_log_empty')}</div> : me.log.map((x, i) => <LogLine key={i} x={x} t={t} />)}
          </div>
        </div>
      )}

      {tab === 'requests' && can.requests && (
        <div className="space-y-3">
          <div className={`${card} space-y-2`}>
            <div className="text-sm font-bold text-white">{t('al_invite_user')}</div>
            <div className="flex gap-2">
              <input className={inp} placeholder={t('al_username')} value={inviteName} onChange={(e) => setInviteName(e.target.value)} data-testid="al-invite-input" />
              <button type="button" disabled={!inviteName.trim()} data-testid="al-invite-btn"
                onClick={async () => { if (await call(() => axios.post(`${API}/alliances/me/invite`, { username: inviteName }, auth()), t('al_invited'))) setInviteName(''); }}
                className="px-4 rounded-xl bg-cyber-cyan text-black text-sm font-bold shrink-0 disabled:opacity-40">{t('al_invite_btn')}</button>
            </div>
          </div>
          <div className={`${card} divide-y divide-white/5`} data-testid="al-requests">
            {me.requests.length === 0 ? <div className="text-xs text-text-muted">{t('al_requests_empty')}</div> : me.requests.map((r) => (
              <div key={r.id} className="py-2.5 space-y-2" data-testid={`al-request-${r.username}`}>
                <div className="flex items-center gap-2">
                  <div className="flex-1 min-w-0 text-sm text-white font-semibold truncate">{r.username}</div>
                  <button type="button" onClick={() => call(() => axios.post(`${API}/alliances/me/requests/${r.id}/accept`, {}, auth()), t('al_ok'))}
                    className="h-8 px-3 rounded-lg bg-emerald-500/80 text-white text-xs font-bold" data-testid="al-req-accept">{t('al_accept')}</button>
                  <button type="button" onClick={() => call(() => axios.post(`${API}/alliances/me/requests/${r.id}/decline`, {}, auth()))}
                    className="h-8 px-3 rounded-lg border border-white/15 text-white/70 text-xs">{t('al_decline')}</button>
                </div>
                {/* what the player has: businesses and what they produce per day */}
                {(r.businesses || []).length === 0 ? (
                  <div className="text-[11px] text-text-muted">{t('al_req_no_business')}</div>
                ) : (
                  <div className="space-y-1" data-testid="al-request-businesses">
                    {r.businesses.map((b, i) => {
                      const res = b.produces ? getResource(b.produces, lang) : null;
                      return (
                        <div key={i} className="flex items-center justify-between gap-2 rounded-lg bg-white/5 px-2 py-1 text-[11px]">
                          <span className="text-white/90 truncate min-w-0">{tBusiness(b.type, lang)} · {fill(t('al_level'), { n: b.level })}{b.active ? '' : ` · ${t('al_biz_idle')}`}</span>
                          {res && <span className="shrink-0 text-emerald-300"><ResIcon id={b.produces} /> {res.name} {nf(b.per_day, 2)}/{t('al_per_day')}</span>}
                        </div>
                      );
                    })}
                    {Object.keys(r.produces_per_day || {}).length > 1 && (
                      <div className="text-[10px] text-text-muted pt-0.5">{t('al_req_total')}: {Object.entries(r.produces_per_day).map(([rid, v], i) => <span key={rid}>{i > 0 ? ' · ' : ''}<ResIcon id={rid} /> {nf(v, 2)}</span>)}</div>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === 'settings' && (
        <div className="space-y-3">
          {can.settings && (
            <div className={`${card} space-y-3`} data-testid="al-settings">
              <label className="block space-y-1 text-xs text-text-muted"><span>{t('al_desc')}</span>
                <textarea className={inp} rows={2} maxLength={200} value={s.description} onChange={(e) => setS({ ...s, description: e.target.value })} /></label>
              <EmblemPicker me={me} t={t} value={s} onChange={(v) => setS((x) => ({ ...x, ...v }))} preview={{ name: a.name, tag: a.tag, level: a.level }} />
              <div className="grid grid-cols-2 gap-2">
                <label className="block space-y-1 text-xs text-text-muted"><span>{t('al_join_mode')}</span>
                  <select className={inp} value={s.join_mode} onChange={(e) => setS({ ...s, join_mode: e.target.value })}>
                    {['open', 'request', 'invite'].map((m) => <option key={m} value={m}>{t(`al_mode_${m}`)}</option>)}
                  </select></label>
                <label className="block space-y-1 text-xs text-text-muted"><span>{t('al_lang')}</span>
                  <select className={inp} value={s.lang} onChange={(e) => setS({ ...s, lang: e.target.value })}>
                    {Object.entries(LANGS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select></label>
                {can.tax && (
                  <label className="block space-y-1 text-xs text-text-muted"><span>{t('al_tax')}, % (0–{me.config.tax_max_pct})</span>
                    <input className={inp} type="number" min={0} max={me.config.tax_max_pct} value={s.tax_pct} onChange={(e) => setS({ ...s, tax_pct: e.target.value })} data-testid="al-tax-input" /></label>
                )}
              </div>
              <button type="button" data-testid="al-settings-save"
                onClick={() => call(() => axios.put(`${API}/alliances/me/settings`, { ...s, tax_pct: Number(s.tax_pct || 0) }, auth()), t('al_saved'))}
                className="w-full h-10 rounded-xl bg-cyber-cyan text-black text-sm font-bold">{t('al_save')}</button>
            </div>
          )}
          <div className={`${card} space-y-2`}>
            {my.role !== 'leader' || a.members_count <= 1 ? (
              <button type="button" data-testid="al-leave"
                onClick={() => setConfirm({ danger: true, ...(my.role === 'leader' ? { text: t('al_confirm_disband') }
                  : { text: t('al_leave_q'), yes: t('al_leave'), lines: leaveWarning({ next: me.leave_next, current: me.leave_penalty, config: me.config, t }) }),
                  go: () => axios.post(`${API}/alliances/me/leave`, {}, auth()) })}
                className="w-full h-10 rounded-xl border border-red-400/40 text-red-300 text-sm font-bold flex items-center justify-center gap-2"><LogOut className="w-4 h-4" />{my.role === 'leader' ? t('al_disband') : t('al_leave')}</button>
            ) : (
              <button type="button" data-testid="al-disband"
                onClick={() => setConfirm({ danger: true, text: t('al_confirm_disband'), go: () => axios.post(`${API}/alliances/me/disband`, {}, auth()) })}
                className="w-full h-10 rounded-xl border border-red-400/40 text-red-300 text-sm font-bold">{t('al_disband')}</button>
            )}
          </div>
        </div>
      )}

      {tab === 'all' && <AllianceList t={t} lang={lang} onChanged={reload} />}

      {payTo && (
        <Modal title={`${t('al_pay')} · ${payTo.username}`} onClose={() => setPayTo(null)} testid="al-pay-modal">
          <div className="text-[11px] text-text-muted">{t('al_treasury_balance')}: {nf(a.treasury_city, 2)} $CITY</div>
          <input className={inp} inputMode="decimal" placeholder={t('al_amount')} value={payAmt} onChange={(e) => setPayAmt(e.target.value.replace(/[^0-9.]/g, ''))} />
          <button type="button" disabled={!Number(payAmt)}
            onClick={async () => { if (await call(() => axios.post(`${API}/alliances/me/payout`, { user_id: payTo.user_id, amount_city: Number(payAmt) }, auth()), t('al_ok'))) setPayTo(null); }}
            className="w-full h-11 rounded-xl bg-gradient-to-r from-amber-400 to-orange-500 text-black font-bold disabled:opacity-40">{t('al_pay')}</button>
        </Modal>
      )}
      {confirm && (
        <Confirm t={t} text={confirm.text} lines={confirm.lines} yes={confirm.yes} danger={confirm.danger} onNo={() => setConfirm(null)}
          onYes={async () => { const c = confirm; setConfirm(null); setOpenMember(null); await call(c.go, t('al_ok')); }} />
      )}
    </div>
  );
}

export default function AllianceView({ user, lang, t, refreshUser }) {
  const [me, setMe] = useState(null);
  const load = useCallback(async () => {
    try { const r = await axios.get(`${API}/alliances/me`, auth()); setMe(r.data); }
    catch (_) { setMe((x) => x || { alliance: null, config: {}, levels: [], emblems: [] }); }
    if (refreshUser) refreshUser();
  }, [refreshUser]);
  useEffect(() => { load(); }, [load]);
  // the page's scroll area sizes itself by the widest line (Radix «display: table»): a definite width keeps
  // long names / logs truncated inside the screen instead of widening the whole page
  const box = 'w-[min(48rem,calc(100vw-2rem))] lg:w-[min(48rem,calc(100vw-7rem))] min-w-0';
  const view = useMemo(() => {
    if (!me) return <div className="text-center text-text-muted py-10">…</div>;
    if (me.config && me.config.enabled === false && !me.alliance) return <div className="text-center text-text-muted py-10">{t('al_err_disabled')}</div>;
    return me.alliance ? <MyAlliance me={me} t={t} user={user} reload={load} lang={lang} /> : <NoAlliance me={me} t={t} lang={lang} reload={load} />;
  }, [me, t, user, lang, load]);
  return <div className={box} data-testid="al-root">{view}</div>;
}
