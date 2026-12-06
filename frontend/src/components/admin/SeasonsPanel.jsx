/**
 * SeasonsPanel — admin «Сезоны» (backend/season.py): the New Year season and the next ones.
 * Settings: dates (MSK), the pool as a % of ALL the project's charges (+ a seed), the actions that give points and
 * how many points per 1000 $CITY spent / received, the friend conditions, the prizes by places (% of the pool each
 * + a skin group whose buff the winner gets). «Сезон включён» turns it on / off for players. At the end time the
 * server counts the results and gives the prizes by itself (auto_payout); «Выплатить» stays as the manual way.
 * The live pool, the standings (exclude a player, the prize each winner got).
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import { Plus, RefreshCw, Trash2, Snowflake } from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || '';
const API = `${BACKEND_URL}/api/admin/seasons`;
const PHASE_RU = { draft: 'Выключен', upcoming: 'Включён, ещё не начался', active: 'Идёт', ended: 'Закончился — итоги подводятся', paid: 'Итоги подведены, награды выданы', cancelled: 'Отменён', paying: 'Выдаются награды' };
const PHASE_CLS = { draft: 'bg-white/10 text-white/70', upcoming: 'bg-sky-500/15 text-sky-300', active: 'bg-emerald-500/15 text-emerald-300', ended: 'bg-amber-500/15 text-amber-300', paid: 'bg-violet-500/15 text-violet-300', cancelled: 'bg-red-500/15 text-red-300' };
const REF_RU = { active: 'засчитан', pending: 'ждёт условий', none: 'не засчитывается' };
// ISO (UTC) → the value of a datetime-local field in MSK; the backend reads a value without a zone as MSK
const toMsk = (iso, sec = false) => (iso ? new Date(new Date(iso).getTime() + 3 * 3600000).toISOString().slice(0, sec ? 19 : 16) : '');
const mskText = (iso) => (iso ? new Date(iso).toLocaleString('ru-RU', { timeZone: 'Europe/Moscow', day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '');
const fmt = (v, d = 4) => Number(v || 0).toLocaleString('ru-RU', { maximumFractionDigits: d });

function Num({ label, value, onChange, step = 'any', hint, tid, w = '' }) {
  return (
    <label className={`text-xs space-y-1 ${w}`}>
      <span className="text-text-muted">{label}</span>
      <Input type="number" min="0" step={step} value={value ?? ''} onChange={(e) => onChange(e.target.value)} className="bg-black/40 border-white/10 h-9" data-testid={tid} />
      {hint && <span className="block text-[10px] text-text-muted">{hint}</span>}
    </label>
  );
}

const CONFIG_KEYS = ['name', 'theme', 'starts_at', 'ends_at', 'pool_pct', 'seed_ton', 'sources', 'referral', 'rewards', 'min_points', 'cap_to_spend', 'pair_cap_ton', 'auto_payout'];
const toForm = (s) => ({ ...JSON.parse(JSON.stringify(Object.fromEntries(CONFIG_KEYS.map((k) => [k, s[k]])))), starts_at: toMsk(s.starts_at), ends_at: toMsk(s.ends_at, true) });

export default function SeasonsPanel({ token }) {
  const h = useMemo(() => ({ headers: { Authorization: `Bearer ${token}` } }), [token]);
  const [list, setList] = useState(null);
  const [catalog, setCatalog] = useState(null);
  const [sel, setSel] = useState(null);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [standings, setStandings] = useState(null);
  const [preview, setPreview] = useState(null);

  const load = useCallback(async (keep) => {
    try {
      const r = await axios.get(API, h);
      setList(r.data.seasons); setCatalog(r.data.catalog);
      const cur = r.data.seasons.find((x) => x.id === (keep || sel?.id)) || r.data.seasons[0] || null;
      setSel(cur);
      if (cur && (!form || keep || cur.id !== sel?.id)) setForm(toForm(cur));
      if (!cur) setForm(null);
    } catch (e) { toast.error(e?.response?.data?.detail || 'Не удалось загрузить сезоны'); }
  }, [h, sel?.id, form]);
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const loadStandings = useCallback(async () => {
    if (!sel) return;
    try { setStandings((await axios.get(`${API}/${sel.id}/standings`, h)).data); } catch (e) { setStandings(null); }
  }, [sel, h]);
  useEffect(() => { setPreview(null); if (sel) loadStandings(); else setStandings(null); }, [sel?.id, sel?.phase]); // eslint-disable-line react-hooks/exhaustive-deps

  const act = async (fn, ok) => {
    setBusy(true);
    try { const r = await fn(); if (ok) toast.success(ok); return r; }
    catch (e) { toast.error(e?.response?.data?.detail || 'Ошибка'); return null; }
    finally { setBusy(false); }
  };
  const create = async () => {
    const r = await act(() => axios.post(API, {}, h), 'Новогодний сезон создан (выключен)');
    if (r) await load(r.data.id);
  };
  const save = async () => {
    const r = await act(() => axios.put(`${API}/${sel.id}`, form, h), 'Сохранено');
    if (r) await load(sel.id);
  };
  const call = async (path, ok, confirmText) => {
    if (confirmText && !window.confirm(confirmText)) return;
    const r = await act(() => axios.post(`${API}/${sel.id}/${path}`, {}, h), ok);
    if (r) await load(sel.id);
    return r;
  };
  const toggle = async (on) => {
    if (on) {
      if (!window.confirm('Включить сезон? Игроки увидят кнопку «Сезон», действия начнут приносить очки.')) return;
      const saved = await act(() => axios.put(`${API}/${sel.id}`, form, h));     // the settings on screen go live as they are
      if (!saved) return;
    } else if (!window.confirm('Выключить сезон? Очки перестанут начисляться, страница сезона скроется. Набранные очки сохранятся.')) return;
    const r = await act(() => axios.post(`${API}/${sel.id}/toggle`, { on }, h), on ? 'Сезон включён' : 'Сезон выключен');
    if (r) await load(sel.id);
  };
  const del = async () => {
    if (!window.confirm('Удалить сезон?')) return;
    const r = await act(() => axios.delete(`${API}/${sel.id}`, h), 'Удалено');
    if (r) { setSel(null); setForm(null); load(); }
  };
  const disq = async (uid, v) => {
    const r = await act(() => axios.post(`${API}/${sel.id}/disqualify`, { user_id: uid, disq: v }, h), v ? 'Игрок исключён' : 'Игрок возвращён');
    if (r) loadStandings();
  };
  const loadPreview = async () => { const r = await act(() => axios.get(`${API}/${sel.id}/payout-preview`, h)); if (r) setPreview(r.data); };
  const pay = async () => {
    const r = await call('payout', 'Призы выданы', 'Выплатить призы? Это делается один раз: деньги уйдут на бонусные балансы, скины — победителям.');
    if (r) { setPreview(null); loadStandings(); }
  };

  const set = (path, v) => setForm((f) => {
    const n = JSON.parse(JSON.stringify(f)); let o = n;
    path.slice(0, -1).forEach((k) => { o = o[k]; }); o[path[path.length - 1]] = v; return n;
  });
  const rewardsTotal = (form?.rewards || []).reduce((a, w) => a + (Number(w.pct_each) || 0) * Math.max(0, (Number(w.to) || 0) - (Number(w.from) || 0) + 1), 0);
  const locked = sel && ['paid', 'cancelled', 'paying'].includes(sel.phase || sel.status);
  const groupName = (k) => catalog?.skin_groups?.find((g) => g.group_key === k);
  const perkRu = (p) => { const t = catalog?.perk_types?.find((x) => x.key === p?.effect_type); return p && t ? `${t.ru.replace(', +%', '').replace(', −%', '')} ${t.ru.includes('−') ? '−' : '+'}${p.pct}%` : ''; };

  if (!list) return <div className="text-text-muted text-sm p-4">Загрузка…</div>;
  return (
    <div className="space-y-4" data-testid="admin-seasons">
      <Card className="glass-panel border-white/10">
        <CardHeader className="flex flex-row items-center justify-between gap-2">
          <CardTitle className="text-white flex items-center gap-2"><Snowflake className="w-5 h-5 text-sky-300" />Сезоны</CardTitle>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" onClick={() => load(sel?.id)}><RefreshCw className="w-4 h-4" /></Button>
            <Button size="sm" onClick={create} disabled={busy} data-testid="season-create"><Plus className="w-4 h-4 mr-1" />Новогодний сезон</Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-2">
          {list.length === 0 && <p className="text-sm text-text-muted">Сезонов пока нет. «Новогодний сезон» создаёт выключенный сезон с готовыми настройками — проверьте их и включите.</p>}
          <div className="flex flex-wrap gap-2">
            {list.map((x) => (
              <button key={x.id} type="button" onClick={() => { setSel(x); setForm(toForm(x)); }}
                className={`text-left rounded-lg border px-3 py-2 text-sm ${sel?.id === x.id ? 'border-sky-400 bg-sky-500/10' : 'border-white/10 bg-white/5'}`}>
                <div className="text-white">{x.name}</div>
                <div className="text-[11px] text-text-muted">{toMsk(x.starts_at).replace('T', ' ')} — {toMsk(x.ends_at, true).replace('T', ' ')} МСК</div>
                <span className={`inline-block mt-1 rounded px-1.5 py-0.5 text-[10px] ${PHASE_CLS[x.phase] || ''}`}>{PHASE_RU[x.phase] || x.phase}</span>
              </button>
            ))}
          </div>
        </CardContent>
      </Card>

      {sel && form && (
        <>
          <Card className="glass-panel border-white/10">
            <CardContent className="pt-5 grid grid-cols-2 sm:grid-cols-4 gap-3 text-sm">
              <label className="col-span-2 sm:col-span-4 flex items-center gap-3 rounded-lg border border-white/10 bg-white/5 px-3 py-2.5">
                <Switch checked={!['draft', 'cancelled'].includes(sel.phase)} disabled={busy || !['draft', 'upcoming', 'active'].includes(sel.phase)}
                  onCheckedChange={toggle} data-testid="season-switch" />
                <span className="flex-1">
                  <span className="block text-white font-semibold">Сезон включён</span>
                  <span className="block text-[11px] text-text-muted">Включён — игроки видят кнопку «Сезон», засчитанные действия приносят очки. Выключен — ничего не считается, страница скрыта, набранные очки остаются.</span>
                </span>
              </label>
              <div><div className="text-[11px] text-text-muted">Статус</div><div className="text-white">{PHASE_RU[sel.phase]}</div></div>
              <div><div className="text-[11px] text-text-muted">Призовой фонд</div><div className="text-white text-lg font-bold">{fmt(sel.pool_ton)} GRAM</div></div>
              <div><div className="text-[11px] text-text-muted">Сборы проекта за сезон (реальные)</div><div className="text-white">{fmt(sel.revenue_real_ton)} GRAM</div></div>
              <div className="flex items-end"><Button size="sm" variant="outline" disabled={busy || sel.phase === 'draft'} onClick={() => call('recount-pool', 'Фонд пересчитан по журналу доходов')}>Пересчитать фонд</Button></div>
            </CardContent>
          </Card>

          <Card className="glass-panel border-white/10">
            <CardHeader><CardTitle className="text-white text-base">Настройки</CardTitle></CardHeader>
            <CardContent className="space-y-5">
              <div className="grid sm:grid-cols-3 gap-3">
                <label className="text-xs space-y-1 sm:col-span-1"><span className="text-text-muted">Название (для админки)</span>
                  <Input value={form.name} onChange={(e) => set(['name'], e.target.value)} className="bg-black/40 border-white/10 h-9" /></label>
                <label className="text-xs space-y-1"><span className="text-text-muted">Начало, МСК</span>
                  <Input type="datetime-local" value={form.starts_at} onChange={(e) => set(['starts_at'], e.target.value)} className="bg-black/40 border-white/10 h-9" data-testid="season-start" /></label>
                <label className="text-xs space-y-1"><span className="text-text-muted">Конец, МСК</span>
                  <Input type="datetime-local" step="1" value={form.ends_at} onChange={(e) => set(['ends_at'], e.target.value)} className="bg-black/40 border-white/10 h-9" data-testid="season-end" /></label>
              </div>
              <label className="flex items-start gap-2 text-sm text-white rounded-lg border border-sky-400/25 bg-sky-500/5 px-3 py-2.5">
                <Switch className="mt-0.5" checked={form.auto_payout !== false} onCheckedChange={(v) => set(['auto_payout'], v)} data-testid="season-auto" />
                <span>
                  Подвести итоги и выдать награды автоматически в момент окончания
                  <span className="block text-[11px] text-text-muted">
                    {form.auto_payout !== false
                      ? `Ровно ${mskText(sel.ends_at)} МСК сервер посчитает места, начислит выбранные награды (бонусный баланс и скины) и пришлёт победителям уведомление.`
                      : 'Выключено: после окончания нужно открыть «Выплата призов» и нажать «Выплатить».'}
                  </span>
                </span>
              </label>

              <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3">
                <Num label="Доля фонда от всех сборов проекта, %" value={form.pool_pct} onChange={(v) => set(['pool_pct'], v)} tid="season-pool-pct"
                  hint="Все поступления реальными деньгами за время сезона (налоги, ремонт, постройки, участки…), кроме Founder Pass" />
                <Num label="Стартовый фонд от проекта, GRAM" value={form.seed_ton} onChange={(v) => set(['seed_ton'], v)} />
                <Num label="Минимум очков для приза" value={form.min_points} onChange={(v) => set(['min_points'], v)} />
                <Num label="Сделки с одним игроком засчитываются до, GRAM за сезон" value={form.pair_cap_ton} onChange={(v) => set(['pair_cap_ton'], v)} tid="season-pair-cap"
                  hint="Защита от накрутки: двое не смогут гонять один товар туда-обратно ради очков. 0 — без лимита" />
              </div>
              <label className="flex items-center gap-2 text-sm text-white"><Switch checked={!!form.cap_to_spend} onCheckedChange={(v) => set(['cap_to_spend'], v)} />
                Денежный приз не больше реальных денег, которые игрок потратил за сезон</label>

              <div>
                <div className="text-white font-semibold text-sm mb-1">За что начисляются очки</div>
                <div className="text-[11px] text-text-muted mb-2">Только действия, на которых проект зарабатывает. Считается реальная часть суммы (оплата бонусами не считается). Продажа Городу и сделки между аккаунтами одного устройства не дают очков.</div>
                <div className="rounded-lg border border-white/10 divide-y divide-white/5">
                  {catalog.sources.map((src) => {
                    const v = form.sources[src.key] || { on: false, rate: 0 };
                    return (
                      <div key={src.key} className="flex flex-wrap items-center gap-3 px-3 py-2">
                        <Switch checked={!!v.on} onCheckedChange={(on) => set(['sources', src.key], { ...v, on })} data-testid={`season-src-${src.key}`} />
                        <span className={`flex-1 min-w-[180px] text-sm ${v.on ? 'text-white' : 'text-text-muted'}`}>{src.ru}<span className="ml-2 text-[10px] text-text-muted">{src.dir === 'receive' ? 'за получено' : 'за потрачено'}</span></span>
                        <div className="flex items-center gap-1.5 text-xs text-text-muted">
                          <Input type="number" min="0" step="any" value={v.rate} disabled={!v.on} onChange={(e) => set(['sources', src.key], { ...v, rate: e.target.value })}
                            className="w-24 bg-black/40 border-white/10 h-8" data-testid={`season-rate-${src.key}`} />
                          очков за 1000 $CITY
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              <div>
                <div className="flex items-center gap-2 text-white font-semibold text-sm mb-2"><Switch checked={!!form.referral.on} onCheckedChange={(v) => set(['referral', 'on'], v)} />Очки за приглашённых друзей</div>
                {form.referral.on && (
                  <div className="space-y-3 rounded-lg border border-white/10 p-3">
                    <div className="grid sm:grid-cols-2 gap-3">
                      <Num label="Очков сразу, когда друг выполнил условия" value={form.referral.points_activation} onChange={(v) => set(['referral', 'points_activation'], v)} />
                      <Num label="Доля очков друга пригласившему, %" value={form.referral.share_pct} onChange={(v) => set(['referral', 'share_pct'], v)} hint="Очки друга при этом не уменьшаются" />
                    </div>
                    <div className="text-xs text-text-muted">Условия (друг с другого устройства — всегда):</div>
                    <label className="flex items-center gap-2 text-sm text-white"><Switch checked={!!form.referral.joined_in_season} onCheckedChange={(v) => set(['referral', 'joined_in_season'], v)} />Зарегистрировался во время сезона</label>
                    <div className="grid sm:grid-cols-2 gap-3">
                      <Num label="Пополнил баланс за сезон минимум, GRAM" value={form.referral.min_deposit_ton} onChange={(v) => set(['referral', 'min_deposit_ton'], v)} />
                      <Num label="Потратил реальных денег на засчитываемые действия минимум, GRAM" value={form.referral.min_spend_ton} onChange={(v) => set(['referral', 'min_spend_ton'], v)} />
                    </div>
                  </div>
                )}
              </div>

              <div>
                <div className="text-white font-semibold text-sm mb-1">Награды</div>
                <div className="text-[11px] text-text-muted mb-2">% фонда — каждому месту диапазона, деньги идут на бонусный баланс. Скин привязывается к игроку, его бафф (задаётся в «Скины») действует на все бизнесы игрока.</div>
                <div className="space-y-2">
                  {form.rewards.map((w, i) => (
                    <div key={i} className="flex flex-wrap items-end gap-2 rounded-lg border border-white/10 p-2">
                      <Num w="w-20" label="Место с" step="1" value={w.from} onChange={(v) => set(['rewards', i, 'from'], v)} />
                      <Num w="w-20" label="по" step="1" value={w.to} onChange={(v) => set(['rewards', i, 'to'], v)} />
                      <Num w="w-28" label="% фонда каждому" value={w.pct_each} onChange={(v) => set(['rewards', i, 'pct_each'], v)} />
                      <label className="text-xs space-y-1 flex-1 min-w-[180px]"><span className="text-text-muted">Скин</span>
                        <select value={w.skin_group || ''} onChange={(e) => set(['rewards', i, 'skin_group'], e.target.value)} className="w-full h-9 rounded bg-black/40 border border-white/10 px-2 text-sm text-white" data-testid={`season-skin-${i}`}>
                          <option value="">— без скина —</option>
                          {catalog.skin_groups.map((g) => <option key={g.group_key} value={g.group_key}>{g.group_name}{g.perk ? ` · ${perkRu(g.perk)}` : ' · без баффа'}</option>)}
                        </select>
                      </label>
                      <Button size="sm" variant="outline" className="h-9 text-red-300" onClick={() => set(['rewards'], form.rewards.filter((_, j) => j !== i))}><Trash2 className="w-4 h-4" /></Button>
                    </div>
                  ))}
                </div>
                <div className="flex items-center justify-between mt-2">
                  <Button size="sm" variant="outline" onClick={() => { const last = form.rewards[form.rewards.length - 1]; const f = last ? Number(last.to) + 1 : 1; set(['rewards'], [...form.rewards, { from: f, to: f, pct_each: 0, skin_group: '' }]); }}><Plus className="w-4 h-4 mr-1" />Добавить места</Button>
                  <span className={`text-sm ${rewardsTotal > 100 ? 'text-red-400' : 'text-text-muted'}`}>Всего на призы: {fmt(rewardsTotal, 2)}% фонда{rewardsTotal < 100 && `, остаётся проекту ${fmt(100 - rewardsTotal, 2)}%`}</span>
                </div>
                {form.rewards.some((w) => w.skin_group && !groupName(w.skin_group)?.perk) && <p className="text-[11px] text-amber-300 mt-1">У выбранного скина нет баффа — задайте его в разделе «Скины».</p>}
              </div>

              <div className="flex flex-wrap gap-2 pt-2 border-t border-white/10">
                <Button onClick={save} disabled={busy || locked} data-testid="season-save">Сохранить</Button>
                {['upcoming', 'active', 'ended'].includes(sel.phase) && <Button variant="outline" className="text-red-300" onClick={() => call('cancel', 'Сезон отменён', 'Отменить сезон? Призы не будут выданы.')} disabled={busy}>Отменить сезон</Button>}
                {sel.phase === 'draft' && !(standings?.players > 0) && <Button variant="outline" className="text-red-300" onClick={del} disabled={busy}>Удалить</Button>}
              </div>
            </CardContent>
          </Card>

          {standings && (
            <Card className="glass-panel border-white/10">
              <CardHeader className="flex flex-row items-center justify-between">
                <CardTitle className="text-white text-base">Таблица · игроков с очками: {standings.players}</CardTitle>
                <Button size="sm" variant="outline" onClick={loadStandings}><RefreshCw className="w-4 h-4" /></Button>
              </CardHeader>
              <CardContent className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="text-text-muted"><tr><th className="text-left p-1.5">#</th><th className="text-left p-1.5">Игрок</th><th className="text-right p-1.5">Очки</th><th className="text-right p-1.5">Потрачено реальных, GRAM</th><th className="text-left p-1.5">За что</th><th className="text-left p-1.5">Друг</th><th className="text-left p-1.5">Награда</th><th className="p-1.5" /></tr></thead>
                  <tbody>
                    {standings.rows.map((r) => (
                      <tr key={r.user_id} className={`border-t border-white/5 ${r.disq ? 'opacity-50' : ''}`}>
                        <td className="p-1.5 text-white">{r.place || '—'}</td>
                        <td className="p-1.5 text-white">{r.name}<span className="block text-[10px] text-text-muted">{r.user_id}</span></td>
                        <td className="p-1.5 text-right text-white">{fmt(r.points, 2)}</td>
                        <td className="p-1.5 text-right">{fmt(r.spent_real_ton)}</td>
                        <td className="p-1.5 text-text-muted">{Object.entries(r.by_source || {}).map(([k, v]) => `${catalog.sources.find((x) => x.key === k)?.ru || (k === 'referral' ? 'Друзья' : k)}: ${fmt(v, 0)}`).join('; ')}</td>
                        <td className="p-1.5 text-text-muted">{r.ref?.referrer ? REF_RU[r.ref.state] || r.ref.state : ''}{r.ref_friends ? ` · привёл: ${r.ref_friends}` : ''}</td>
                        <td className="p-1.5 text-emerald-300 whitespace-nowrap" data-testid={r.prize ? 'season-prize-row' : undefined}>{r.prize ? <>{r.prize.bonus_ton > 0 && `+${fmt(r.prize.bonus_ton)} GRAM`}{r.prize.skin_group && <span className="block text-[#FFD166]">скин «{groupName(r.prize.skin_group)?.group_name || r.prize.skin_group}»</span>}</> : ''}</td>
                        <td className="p-1.5">{!locked && <Button size="sm" variant="outline" className="h-7 text-[11px]" onClick={() => disq(r.user_id, !r.disq)}>{r.disq ? 'Вернуть' : 'Исключить'}</Button>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          )}

          {sel.phase === 'ended' && (
            <Card className="glass-panel border-amber-400/30">
              <CardHeader><CardTitle className="text-white text-base">Выплата призов</CardTitle></CardHeader>
              <CardContent className="space-y-3">
                <p className="text-sm text-text-muted">{sel.auto_payout !== false
                  ? 'Итоги подводятся автоматически в момент окончания — обычно в течение нескольких секунд. Если этого не произошло, нажмите «Выплатить» вручную.'
                  : 'Автовыдача выключена. Проверьте таблицу, исключите накрутку и нажмите «Выплатить».'} Предпросмотр пересчитывает фонд по журналу доходов — ровно та сумма, с которой пойдёт выплата.</p>
                <div className="flex gap-2">
                  <Button variant="outline" onClick={loadPreview} disabled={busy}>Предпросмотр</Button>
                  <Button onClick={pay} disabled={busy || !preview} data-testid="season-pay">Выплатить</Button>
                </div>
                {preview && (
                  <div className="text-sm">
                    <div className="text-white">Фонд {fmt(preview.pool_ton)} GRAM · на бонусные балансы {fmt(preview.total_bonus_ton)} GRAM · остаётся проекту {fmt(preview.kept_ton)} GRAM</div>
                    <table className="w-full text-xs mt-2">
                      <thead className="text-text-muted"><tr><th className="text-left p-1">#</th><th className="text-left p-1">Игрок</th><th className="text-right p-1">Очки</th><th className="text-right p-1">Приз, GRAM</th><th className="text-left p-1">Скин</th></tr></thead>
                      <tbody>{preview.rows.map((r) => (
                        <tr key={r.user_id} className={`border-t border-white/5 ${r.eligible ? '' : 'opacity-50'}`}>
                          <td className="p-1">{r.place}</td><td className="p-1 text-white">{r.name}</td><td className="p-1 text-right">{fmt(r.points, 2)}</td>
                          <td className="p-1 text-right">{r.eligible ? fmt(r.bonus_ton) : 'мало очков'}{r.eligible && r.bonus_ton < r.share_ton && <span className="text-text-muted"> (огр. тратами)</span>}</td>
                          <td className="p-1">{r.eligible && r.skin_group ? groupName(r.skin_group)?.group_name || r.skin_group : ''}</td>
                        </tr>))}</tbody>
                    </table>
                  </div>
                )}
              </CardContent>
            </Card>
          )}
          {sel.payout && (
            <Card className="glass-panel border-violet-400/30" data-testid="season-payout-report">
              <CardContent className="pt-5 text-sm text-violet-200 space-y-1">
                <div className="text-white font-semibold">Итоги подведены {sel.payout.by === 'auto' ? 'автоматически' : 'вручную'} — {mskText(sel.payout.at)} МСК</div>
                <div>Фонд {fmt(sel.payout.pool_ton)} GRAM · на бонусные балансы {fmt(sel.payout.paid_bonus_ton)} GRAM · скинов выдано: {sel.payout.skins_given} · победителей: {sel.payout.winners}</div>
                <div className="text-[11px] text-text-muted">Награда каждого — в таблице, колонка «Награда». Победители получили уведомление.</div>
              </CardContent>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
