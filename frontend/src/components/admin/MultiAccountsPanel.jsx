/**
 * Админка → Мульти-аккаунты: один раздел со всеми признаками (backend/multi_accounts.py).
 * Аккаунты собираются в группы по всем сигналам сразу — одно устройство, один кошелёк вывода, отпечаток, общий IP —
 * с уровнем риска. По группе админ решает целиком: «Мульти» / «Не мульти»; блокировка выбранных; «не мульти» для
 * отдельного IP или устройства. Здесь же: автовыплаты на паузе, ежедневный отчёт в Telegram, Turnstile и очистка
 * старых событий.
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { saveBlob } from '@/lib/zipStore';
import { getApiErrorMessage as errText } from '@/lib/apiErrors';
import {
  Ban, ShieldCheck, Search, RefreshCw, Download, Copy, EyeOff, Eye, Send, Clock, Settings2, PauseCircle, UserCheck, UserX, Undo2,
} from 'lucide-react';

const API = `${process.env.REACT_APP_BACKEND_URL || ''}/api`;
const TZS = ['Europe/Moscow', 'Europe/Minsk', 'Europe/Kyiv', 'Europe/Berlin', 'Europe/London', 'Asia/Almaty', 'Asia/Tashkent', 'Asia/Dubai', 'Asia/Jakarta', 'UTC'];
const inp = 'bg-black/40 border border-white/15 rounded-lg px-2.5 py-1.5 text-sm text-white focus:outline-none focus:border-cyan-400/60';
const btn = 'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold transition disabled:opacity-40';
const fmt = (iso) => (iso ? new Date(iso).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—');
const num = (v, d = 2) => Number(v || 0).toLocaleString('ru-RU', { maximumFractionDigits: d });
const copy = (text, what) => { navigator.clipboard.writeText(text).then(() => toast.success(`${what} скопирован`)).catch(() => {}); };
const SIGNAL_TONE = { device: 'bg-red-500/20 text-red-200', wallet: 'bg-red-500/20 text-red-200', fp: 'bg-amber-500/20 text-amber-200', visitor: 'bg-amber-500/20 text-amber-200', ip: 'bg-white/10 text-white/70' };
const IGNORABLE = { ip: 'multi-ip', device: 'multi-device', fp: 'multi-device' };

function Stat({ label, value, tone }) {
  return <span className={`px-2 py-1 rounded text-xs ${tone}`}>{label}: <b>{value ?? '…'}</b></span>;
}

const toCfg = (d) => ({ ...d, chat_ids_text: (d.chat_ids || []).join(', ') });

function ReportSettings({ initial, h }) {
  const [cfg, setCfg] = useState(() => toCfg(initial));
  const [busy, setBusy] = useState(false);
  const save = async () => {
    try {
      const r = await axios.put(`${API}/admin/multi-ip/settings`, {
        enabled: cfg.enabled, time: cfg.time, tz: cfg.tz, days: Number(cfg.days), min_users: Number(cfg.min_users),
        only_new: cfg.only_new, chat_ids: cfg.chat_ids_text,
      }, h);
      setCfg(toCfg(r.data));
      toast.success(r.data.enabled ? `Отчёт будет приходить каждый день в ${r.data.time}` : 'Сохранено');
    } catch (e) { toast.error(errText(e, 'Ошибка')); }
  };
  const sendNow = async () => {
    setBusy(true);
    try { const r = await axios.post(`${API}/admin/multi-ip/send-now`, {}, h); toast.success(`Отправлено: ${r.data.sent} получ.`); }
    catch (e) { toast.error(errText(e, 'Не удалось отправить')); }
    setBusy(false);
  };
  return (
    <div data-testid="ma-report-settings">
      <h4 className="text-sm font-bold text-white flex items-center gap-2 mb-1"><Clock className="w-4 h-4 text-cyan-300" /> Отчёт файлом в Telegram</h4>
      <p className="text-xs text-text-muted mb-3">Каждый день в указанное время бот присылает один CSV с теми же группами, что на этой странице (Excel, Google Таблицы).</p>
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex items-center gap-2 text-sm text-white/85"><input type="checkbox" checked={!!cfg.enabled} onChange={(e) => setCfg({ ...cfg, enabled: e.target.checked })} data-testid="ma-report-enabled" /> Присылать каждый день</label>
        <label className="text-xs text-white/60 flex flex-col gap-1">Время<input type="time" className={inp} value={cfg.time} onChange={(e) => setCfg({ ...cfg, time: e.target.value })} /></label>
        <label className="text-xs text-white/60 flex flex-col gap-1">Часовой пояс
          <select className={inp} value={cfg.tz} onChange={(e) => setCfg({ ...cfg, tz: e.target.value })}>{TZS.map((z) => <option key={z} value={z}>{z}</option>)}</select>
        </label>
        <label className="text-xs text-white/60 flex flex-col gap-1">Период
          <select className={inp} value={cfg.days} onChange={(e) => setCfg({ ...cfg, days: e.target.value })}>{[1, 3, 7, 14, 30, 60, 90].map((d) => <option key={d} value={d}>{d} дн.</option>)}</select>
        </label>
        <label className="text-xs text-white/60 flex flex-col gap-1">Аккаунтов от
          <select className={inp} value={cfg.min_users} onChange={(e) => setCfg({ ...cfg, min_users: e.target.value })}>{[2, 3, 4, 5, 10].map((d) => <option key={d} value={d}>{d}</option>)}</select>
        </label>
        <label className="flex items-center gap-2 text-xs text-white/70"><input type="checkbox" checked={!!cfg.only_new} onChange={(e) => setCfg({ ...cfg, only_new: e.target.checked })} /> Только новые</label>
      </div>
      <label className="text-xs text-white/60 flex flex-col gap-1 mt-3 max-w-xl">Кому (Telegram ID через запятую; пусто — всем админам с привязанным Telegram)
        <input className={inp} value={cfg.chat_ids_text || ''} onChange={(e) => setCfg({ ...cfg, chat_ids_text: e.target.value })} placeholder="123456789, 987654321" />
      </label>
      <div className="flex flex-wrap items-center gap-2 mt-3">
        <button type="button" className={`${btn} bg-cyan-500 hover:bg-cyan-400 text-white`} onClick={save} data-testid="ma-report-save">Сохранить</button>
        <button type="button" className={`${btn} bg-white/10 text-white/85`} onClick={sendNow} disabled={busy}><Send className="w-3.5 h-3.5" /> Отправить сейчас</button>
        {cfg.last_sent_date && <span className="text-[11px] text-white/45">последний отчёт: {cfg.last_sent_date}</span>}
      </div>
    </div>
  );
}

function Maintenance({ turnstile, h, reload }) {
  const failed = turnstile.failed_list;
  const [busy, setBusy] = useState(false);
  const cleanup = async (payload, ask) => {
    if (ask && !window.confirm(ask)) return;
    setBusy(true);
    try { const r = await axios.post(`${API}/admin/multi-accounts/cleanup`, payload, h); toast.success(`Удалено: ${r.data.deleted}`); await reload(); }
    catch (e) { toast.error(errText(e, 'Ошибка очистки')); }
    setBusy(false);
  };
  return (
    <div data-testid="ma-maintenance">
      <h4 className="text-sm font-bold text-white mb-1">Защита от ботов и старые события</h4>
      <div className="flex flex-wrap gap-2 mb-2">
        <Stat label="Turnstile" value={turnstile.enabled ? 'включён' : 'без ключа (проверка не идёт)'} tone={turnstile.enabled ? 'bg-emerald-500/20 text-emerald-200' : 'bg-amber-500/20 text-amber-200'} />
        <Stat label="Событий входа" value={num(turnstile.events, 0)} tone="bg-white/10 text-white/70" />
        <Stat label="Прошли" value={num(turnstile.passed, 0)} tone="bg-emerald-500/10 text-emerald-200" />
        <Stat label="Боты" value={num(turnstile.failed, 0)} tone="bg-red-500/10 text-red-200" />
      </div>
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <span className="text-xs text-white/50">Удалить события:</span>
        <button type="button" className={`${btn} bg-white/10 text-white/80`} disabled={busy} onClick={() => cleanup({ mode: 'older_than', older_than_days: 7 }, 'Удалить события старше 7 дней?')}>старше 7 дней</button>
        <button type="button" className={`${btn} bg-white/10 text-white/80`} disabled={busy} onClick={() => cleanup({ mode: 'older_than', older_than_days: 30 }, 'Удалить события старше 30 дней?')}>старше 30 дней</button>
        <button type="button" className={`${btn} bg-red-500/15 text-red-200`} disabled={busy} onClick={() => cleanup({ mode: 'failed_only' }, 'Удалить все провалы Turnstile?')}>только провалы</button>
        <button type="button" className={`${btn} bg-red-500/25 text-red-100`} disabled={busy} onClick={() => cleanup({ mode: 'all' }, 'Удалить ВСЕ события входа? Признак «один отпечаток при входе» начнётся заново.')}>все</button>
      </div>
      {failed && failed.length > 0 && (
        <div className="space-y-1 max-h-56 overflow-y-auto" data-testid="ma-failed-list">
          {failed.map((ev) => (
            <div key={ev._id} className="flex items-center justify-between gap-2 text-xs bg-white/[0.03] border border-white/10 rounded-lg px-2 py-1.5">
              <span className="text-white/85">{ev.username || ev.email || (ev.user_id || '').slice(0, 8) || '—'} <span className="text-white/40">{ev.event_type} · {fmt(ev.created_at)}</span></span>
              <button type="button" className="text-red-300 hover:underline" disabled={busy} onClick={() => cleanup({ mode: 'by_ids', event_ids: [ev._id] })}>удалить</button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function MultiAccountsPanel({ token }) {
  const h = useMemo(() => ({ headers: { Authorization: `Bearer ${token}` } }), [token]);
  const [days, setDays] = useState(30);
  const [level, setLevel] = useState('all');
  const [q, setQ] = useState('');
  const [showReviewed, setShowReviewed] = useState(false);
  const [data, setData] = useState(null);
  const [sel, setSel] = useState({});
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState('Мульти-аккаунт: несколько аккаунтов одного игрока');

  const load = useCallback(async (fresh = false) => {
    try {
      const r = await axios.get(`${API}/admin/multi`, { ...h, params: { days, level, q, show_reviewed: showReviewed, fresh } });
      setData(r.data);
    } catch (e) { toast.error(errText(e, 'Не удалось загрузить')); }
  }, [h, days, level, q, showReviewed]);
  useEffect(() => { const tm = setTimeout(() => load(), 300); return () => clearTimeout(tm); }, [load]);

  const selected = Object.keys(sel).filter((k) => sel[k]);
  const toggle = (id) => setSel((s) => ({ ...s, [id]: !s[id] }));
  const selectGroup = (g, keepFirst) => setSel((s) => {
    const n = { ...s };
    const users = g.accounts.filter((a) => !a.admin);
    const keep = keepFirst ? users[0]?.id : null;            // accounts come oldest first
    users.forEach((a) => { n[a.id] = a.id !== keep; });
    return n;
  });

  const block = async (ids, unblock = false) => {
    if (!ids.length) return;
    if (!window.confirm(unblock ? `Разблокировать ${ids.length} акк.?` : `Заблокировать ${ids.length} акк.?\nПричина: ${reason}`)) return;
    setBusy(true);
    try {
      const r = await axios.post(`${API}/admin/multi-ip/block`, { user_ids: ids, unblock, reason, source: 'group' }, h);
      toast.success(unblock ? `Разблокировано: ${r.data.changed}` : `Заблокировано: ${r.data.changed}`);
      setSel({}); await load(true);
    } catch (e) { toast.error(errText(e, 'Ошибка')); }
    setBusy(false);
  };
  const review = async (g, decision) => {
    let note = '';
    if (decision === 'not_multi') {
      note = window.prompt('Почему это не мульти? (семья, офис…)', '');
      if (note === null) return;
    }
    if (decision === 'multi' && !window.confirm('Отметить группу как мульти-аккаунт? (блокировка — отдельной кнопкой)')) return;
    try {
      const r = await axios.post(`${API}/admin/multi/review`, { key: g.key, user_ids: g.accounts.map((a) => a.id), decision, note }, h);
      toast.success(decision === 'not_multi' ? `Группа скрыта${r.data.lifted ? `, автовыплат снято с паузы: ${r.data.lifted}` : ''}` : 'Сохранено');
      await load(true);
    } catch (e) { toast.error(errText(e, 'Ошибка')); }
  };
  const ignoreMark = async (e) => {
    const note = window.prompt(`«${e.signal_ru}» ${e.label} — не признак мульти? (мобильный оператор, общий телефон семьи…)`, '');
    if (note === null) return;
    try {
      await axios.post(`${API}/admin/${IGNORABLE[e.signal]}/ignore`, { ip_bidx: e.key, dev: e.key, note }, h);
      toast.success('Скрыто: больше не связывает аккаунты'); await load(true);
    } catch (err) { toast.error(errText(err, 'Ошибка')); }
  };
  const unhide = async (m) => {
    try {
      await axios.post(`${API}/admin/${IGNORABLE[m.signal]}/ignore`, { ip_bidx: m.key, dev: m.key, undo: true }, h);
      toast.success('Снова учитывается'); await load(true);
    } catch (e) { toast.error(errText(e, 'Ошибка')); }
  };
  const setHold = async (on) => {
    try { await axios.put(`${API}/admin/multi/settings`, { hold_auto_payouts: on }, h); toast.success(on ? 'Автовыплаты будут ждать решения' : 'Пауза автовыплат выключена'); await load(true); }
    catch (e) { toast.error(errText(e, 'Ошибка')); }
  };
  const exportCsv = async () => {
    try {
      const r = await axios.get(`${API}/admin/multi/export.csv`, { ...h, params: { days }, responseType: 'blob' });
      saveBlob(r.data, `multi_groups_${new Date().toISOString().slice(0, 10)}.csv`);
    } catch (e) { toast.error('Не удалось выгрузить'); }
  };

  const tt = data?.totals || {};
  const names = useMemo(() => Object.fromEntries((data?.groups || []).flatMap((g) => g.accounts.map((a) => [a.id, a.username]))), [data]);
  return (
    <div className="space-y-4" data-testid="multi-accounts-panel">
      <div className="bg-void border border-red-500/30 rounded-xl p-5">
        <div className="flex items-start justify-between gap-3 flex-wrap mb-3">
          <div className="max-w-3xl">
            <h3 className="text-xl font-bold text-white">Мульти-аккаунты</h3>
            <p className="text-xs text-text-muted mt-1">
              Аккаунты объединены в группы по всем признакам сразу: одно устройство, один кошелёк вывода, одинаковый отпечаток устройства,
              общий IP. <b className="text-red-200">Высокий риск</b> — одно устройство или кошелёк плюс ещё признак. Один общий IP сам по себе
              аккаунты не связывает (семья, мобильный оператор). Решение принимается по группе целиком.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Stat label="Групп" value={tt.groups} tone="bg-orange-500/20 text-orange-100" />
            <Stat label="Высокий риск" value={tt.high} tone="bg-red-500/20 text-red-100" />
            <Stat label="Аккаунтов" value={tt.accounts} tone="bg-cyan-500/20 text-cyan-100" />
            <Stat label="Заблокировано" value={tt.blocked} tone="bg-red-500/10 text-red-200" />
            <Stat label="Пригласили сами себя" value={tt.self_referrals} tone="bg-amber-500/20 text-amber-100" />
            <Stat label="Выплат на паузе" value={tt.held} tone="bg-purple-500/20 text-purple-100" />
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 mb-3">
          <label className="text-xs text-white/60">Период
            <select className={`${inp} ml-1`} value={days} onChange={(e) => setDays(Number(e.target.value))} data-testid="ma-days">
              {[7, 14, 30, 60, 90].map((d) => <option key={d} value={d}>{d} дн.</option>)}
            </select>
          </label>
          <label className="text-xs text-white/60">Риск
            <select className={`${inp} ml-1`} value={level} onChange={(e) => setLevel(e.target.value)} data-testid="ma-level">
              <option value="all">любой</option><option value="high">высокий</option><option value="medium">средний</option>
            </select>
          </label>
          <div className="relative">
            <Search className="w-3.5 h-3.5 absolute left-2 top-2.5 text-white/40" />
            <input className={`${inp} pl-7 w-56`} placeholder="Ник, @telegram, ID, IP" value={q} onChange={(e) => setQ(e.target.value)} data-testid="ma-search" />
          </div>
          <label className="text-xs text-white/60 flex items-center gap-1"><input type="checkbox" checked={showReviewed} onChange={(e) => setShowReviewed(e.target.checked)} /> показать «не мульти»</label>
          <button type="button" className={`${btn} bg-white/10 text-white/80`} onClick={() => load(true)}><RefreshCw className="w-3.5 h-3.5" /> Обновить</button>
          <button type="button" className={`${btn} bg-cyan-500/20 text-cyan-100`} onClick={exportCsv} data-testid="ma-export"><Download className="w-3.5 h-3.5" /> CSV</button>
        </div>

        {(data?.held || []).length > 0 && (
          <div className="mb-3 p-3 rounded-lg border border-purple-500/30 bg-purple-500/[0.06]" data-testid="ma-held">
            <div className="text-sm text-purple-100 font-semibold flex items-center gap-2 mb-1"><PauseCircle className="w-4 h-4" /> Автовыплаты ждут решения</div>
            <p className="text-[11px] text-white/55 mb-2">Одобрите или отклоните их в «Выводах» (или кнопками в Telegram), либо отметьте группу «Не мульти» — тогда их выплатит следующая автовыплата.</p>
            <div className="flex flex-wrap gap-2">
              {data.held.map((tx) => (
                <span key={tx.id} className="text-xs px-2 py-1 rounded bg-black/30 text-white/85">
                  {tx.user_username || tx.user_id?.slice(0, 8)} · {num(tx.net_amount, 4)} GRAM · {fmt(tx.created_at)}
                </span>
              ))}
            </div>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2 mb-3 p-2 rounded-lg bg-red-500/5 border border-red-500/20">
          <span className="text-xs text-white/70">Выбрано: <b className="text-white">{selected.length}</b></span>
          <input className={`${inp} flex-1 min-w-[220px] text-xs`} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Причина блокировки (игрок её увидит)" />
          <button type="button" className={`${btn} bg-red-500/80 hover:bg-red-500 text-white`} disabled={!selected.length || busy} onClick={() => block(selected)} data-testid="ma-block-selected"><Ban className="w-3.5 h-3.5" /> Заблокировать</button>
          <button type="button" className={`${btn} bg-emerald-500/20 text-emerald-100`} disabled={!selected.length || busy} onClick={() => block(selected, true)}><ShieldCheck className="w-3.5 h-3.5" /> Разблокировать</button>
          {!!selected.length && <button type="button" className={`${btn} text-white/50`} onClick={() => setSel({})}>Снять выбор</button>}
        </div>

        <div className="space-y-3 max-h-[900px] overflow-y-auto pr-1">
          {(data?.groups || []).map((g) => (
            <div key={g.key} data-testid={`ma-group-${g.key}`}
              className={`rounded-xl border p-3 ${g.review === 'not_multi' ? 'border-white/10 opacity-60' : g.level === 'high' ? 'border-red-500/40 bg-red-500/[0.04]' : 'border-orange-500/25 bg-orange-500/[0.03]'}`}>
              <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <span className={`px-1.5 py-0.5 rounded font-semibold ${g.level === 'high' ? 'bg-red-500/30 text-red-100' : 'bg-orange-500/25 text-orange-100'}`}>{g.level === 'high' ? 'высокий риск' : 'средний риск'}</span>
                  <span className="px-1.5 py-0.5 rounded bg-white/10 text-white/80">{g.count} акк.</span>
                  {g.signals.map((s, i) => <span key={s} className={`px-1.5 py-0.5 rounded ${SIGNAL_TONE[s]}`}>{g.signals_ru[i]}</span>)}
                  {g.self_referrals > 0 && <span className="px-1.5 py-0.5 rounded bg-amber-500/25 text-amber-100">пригласили сами себя: {g.self_referrals}</span>}
                  {g.withdrawn_ton > 0 && <span className="px-1.5 py-0.5 rounded bg-white/10 text-white/70">выведено {num(g.withdrawn_ton, 4)} GRAM</span>}
                  {g.blocked > 0 && <span className="px-1.5 py-0.5 rounded bg-red-500/20 text-red-200">заблок. {g.blocked}</span>}
                  {g.review === 'multi' && <span className="px-1.5 py-0.5 rounded bg-red-500/30 text-red-100">отмечено: мульти</span>}
                  {g.review === 'not_multi' && <span className="text-white/55">не мульти{g.review_note ? `: ${g.review_note}` : ''}</span>}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <button type="button" className={`${btn} bg-white/10 text-white/80`} onClick={() => selectGroup(g, true)} title="Все, кроме самого старого аккаунта">Все, кроме первого</button>
                  <button type="button" className={`${btn} bg-white/10 text-white/80`} onClick={() => selectGroup(g, false)}>Выбрать всех</button>
                  {g.review !== 'multi' && <button type="button" className={`${btn} bg-red-500/20 text-red-100`} onClick={() => review(g, 'multi')} data-testid={`ma-multi-${g.key}`}><UserX className="w-3.5 h-3.5" /> Мульти</button>}
                  {g.review !== 'not_multi' && <button type="button" className={`${btn} bg-emerald-500/15 text-emerald-100`} onClick={() => review(g, 'not_multi')} data-testid={`ma-notmulti-${g.key}`}><UserCheck className="w-3.5 h-3.5" /> Не мульти</button>}
                  {g.review && <button type="button" className={`${btn} bg-white/10 text-white/70`} onClick={() => review(g, 'clear')}><Undo2 className="w-3.5 h-3.5" /> Сбросить решение</button>}
                </div>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-xs min-w-[640px]">
                  <thead className="text-white/40 text-left">
                    <tr><th className="w-6" /><th className="py-1">Ник</th><th>ID</th><th>Создан</th><th>Активность</th><th>Баланс $CITY</th><th>Выведено</th><th /></tr>
                  </thead>
                  <tbody>
                    {g.accounts.map((a) => (
                      <tr key={a.id} className={`border-t border-white/5 ${a.blocked ? 'text-red-300/80' : 'text-white/85'}`}>
                        <td><input type="checkbox" disabled={a.admin} checked={!!sel[a.id]} onChange={() => toggle(a.id)} aria-label={`Выбрать ${a.username}`} /></td>
                        <td className="py-1.5">
                          <span className="font-semibold">{a.username}</span>
                          {a.telegram_username && <span className="ml-1 text-white/45">@{a.telegram_username}</span>}
                          {a.admin && <span className="ml-1 text-[10px] text-cyan-300">админ</span>}
                          {a.blocked && <span className="ml-1 text-[10px] text-red-300" title={a.block_reason || ''}>заблокирован</span>}
                          {a.invited_by && <span className="ml-1 text-[10px] text-amber-300">приглашён {names[a.invited_by] || a.invited_by.slice(0, 8)}</span>}
                        </td>
                        <td className="font-mono text-white/50">{a.id.slice(0, 8)}… <button type="button" title="Скопировать ID" onClick={() => copy(a.id, 'ID')}><Copy className="w-3 h-3 inline" /></button></td>
                        <td>{fmt(a.created_at)}</td>
                        <td>{fmt(a.last_active)}</td>
                        <td>{num(a.balance_city)}</td>
                        <td>{a.withdrawn_ton ? `${num(a.withdrawn_ton, 4)} GRAM` : '—'}</td>
                        <td className="text-right whitespace-nowrap">
                          {!a.admin && (a.blocked
                            ? <button type="button" className="text-emerald-300 hover:underline" onClick={() => block([a.id], true)}>разблокировать</button>
                            : <button type="button" className="text-red-300 hover:underline" onClick={() => block([a.id])}>заблокировать</button>)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="mt-2 flex flex-wrap gap-1.5" data-testid={`ma-evidence-${g.key}`}>
                {g.evidence.map((e) => (
                  <span key={`${e.signal}-${e.key}`} className={`inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded ${SIGNAL_TONE[e.signal]}`}>
                    {e.signal_ru}: <span className="font-mono">{e.label}</span>
                    <span className="text-white/50">· {e.users.map((u) => names[u] || u.slice(0, 6)).join(', ')}{e.accounts_total > e.users.length ? ` (всего ${e.accounts_total} акк.)` : ''}</span>
                    {e.signal === 'ip' && <button type="button" title="Скопировать IP" onClick={() => copy(e.label, 'IP')}><Copy className="w-3 h-3" /></button>}
                    {IGNORABLE[e.signal] && <button type="button" title="Не признак мульти — скрыть" onClick={() => ignoreMark(e)}><EyeOff className="w-3 h-3" /></button>}
                  </span>
                ))}
              </div>
            </div>
          ))}
          {data && !data.groups.length && <div className="text-center text-white/40 text-sm py-8">Связанных аккаунтов за этот период нет</div>}
          {!data && <div className="text-center text-white/40 text-sm py-8">Загрузка…</div>}
        </div>
      </div>

      {data && (
        <details className="bg-void border border-white/10 rounded-xl p-5 group" data-testid="ma-settings">
          <summary className="cursor-pointer text-sm font-bold text-white flex items-center gap-2"><Settings2 className="w-4 h-4 text-cyan-300" /> Настройки, отчёт и обслуживание</summary>
          <div className="mt-4 space-y-6">
            <div>
              <label className="flex items-start gap-2 text-sm text-white/85">
                <input type="checkbox" className="mt-1" checked={!!data.settings?.hold_auto_payouts} onChange={(e) => setHold(e.target.checked)} data-testid="ma-hold" />
                <span>Автовыплаты ждут решения админа, если аккаунт в группе с высоким риском
                  <span className="block text-xs text-text-muted">Касается автоматических выводов (через 24 ч, приоритетных и мгновенных через банк). Заявка остаётся в ожидании,
                    в Telegram-карточке появляется пометка. Ручное одобрение работает как обычно.</span></span>
              </label>
            </div>
            <div className="text-xs text-text-muted" data-testid="ma-weights">
              <div className="text-white/80 font-semibold mb-1 flex items-center gap-1"><Eye className="w-3.5 h-3.5" /> Как считается связь</div>
              Каждый общий признак добавляет очки: {data.weights.signals.map((s) => `${s.ru} — ${s.weight}`).join(', ')} (общих IP учитывается до двух).
              Аккаунты связаны от {data.weights.link} очков, высокий риск — от {data.weights.high} при общем устройстве или кошельке.
              IP, отпечаток или кошелёк, общий для более чем {data.weights.big_group} аккаунтов (IP оператора, популярная модель телефона,
              адрес биржи), сам по себе никого не связывает, но учитывается между аккаунтами с общим устройством или кошельком.
              Устройство (случайный номер установки) учитывается всегда. Скрытые кнопкой <EyeOff className="w-3 h-3 inline" /> IP и устройства тоже не учитываются.
            </div>
            <div data-testid="ma-hidden">
              <h4 className="text-sm font-bold text-white mb-1 flex items-center gap-2"><EyeOff className="w-4 h-4 text-white/60" /> Скрытые IP и устройства</h4>
              <p className="text-xs text-text-muted mb-2">Не связывают аккаунты; скрытое устройство не учитывается и в лимитах Городского рынка.</p>
              {(data.hidden_marks || []).length ? (
                <div className="flex flex-wrap gap-1.5">
                  {data.hidden_marks.map((m) => (
                    <span key={`${m.signal}-${m.key}`} className="inline-flex items-center gap-1.5 text-[11px] px-2 py-1 rounded bg-white/[0.06] text-white/75">
                      {m.signal === 'ip' ? 'IP' : 'устройство'} <span className="font-mono text-white/50">{m.key.slice(0, 10)}</span>
                      {m.note && <span className="text-white/55">· {m.note}</span>}
                      <button type="button" className="text-cyan-300 hover:underline" onClick={() => unhide(m)}>вернуть</button>
                    </span>
                  ))}
                </div>
              ) : <div className="text-xs text-white/40">Ничего не скрыто</div>}
            </div>
            <ReportSettings initial={data.report} h={h} />
            <Maintenance turnstile={data.turnstile} h={h} reload={() => load(true)} />
          </div>
        </details>
      )}
    </div>
  );
}
