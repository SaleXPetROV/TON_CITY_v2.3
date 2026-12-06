/**
 * One place for every building picture of the game.
 *  • «Стандарт» = the buildings of the city map (base skin of every player) — CitySpritesPanel.
 *  • Other groups (Crazy, Неон, …): the same editor (CitySpritesPanel group mode) — a picture per business and
 *    growth stage, processed like the buildings, with the same sliders and «На карте» preview.
 *  • «+ Новая группа»: name + key (+ an optional buff), then the first picture creates the group.
 *  • «Бафф группы»: one of the tier-3 effects with the admin's percent (backend skin_perks.py) — works for every player
 *    who owns the group, on the ONE business the skin stands on (sale tax / withdrawal: the whole account meanwhile).
 *  • «Скачать»: every picture of the groups (or of the open one) in a .zip, built in the browser from the same URLs
 *    the game uses (uploaded files, /sprites, data: URLs).
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import CitySpritesPanel from '@/components/admin/CitySpritesPanel';
import { makeZip, saveBlob } from '@/lib/zipStore';

const BACKEND = process.env.REACT_APP_BACKEND_URL || '';
const API = `${BACKEND}/api`;
const STAGES = [['1', 'ур. 0–3', 0], ['2', 'ур. 4–6', 4], ['3', 'ур. 7–10', 7]];
const abs = (u) => (u && u.startsWith('/api/') ? `${BACKEND}${u}` : u);
const safe = (x) => String(x || '').replace(/[\\/:*?"<>|]+/g, '_').trim() || '_';
const ext = (u, type) => (/png/.test(type) || /\.png(\?|$)/.test(u) ? 'png' : 'webp');

/** The pictures of the given skin docs as zip entries: «Группа (key)/business/ур0-3.webp» (+ «_2x1» for the other view).
 *  A picture shared by several levels (one per growth stage) is stored once, named by its level range. */
async function skinZipFiles(docs, names) {
  const byUrl = new Map();
  docs.forEach((d) => [['image', ''], ['image_alt', '_2x1']].forEach(([f, suffix]) => {
    if (!d[f]) return;
    const k = `${d.group_key}|${d.business_type}|${suffix}|${d[f]}`;
    const e = byUrl.get(k) || { d, url: d[f], suffix, levels: [] };
    e.levels.push(Number(d.level) || 0);
    byUrl.set(k, e);
  }));
  const out = [];
  const failed = [];
  await Promise.all([...byUrl.values()].map(async ({ d, url, suffix, levels }) => {
    try {
      const r = await fetch(abs(url));
      if (!r.ok) throw new Error(String(r.status));
      const lo = Math.min(...levels); const hi = Math.max(...levels);
      const dir = `${safe(names[d.group_key] || d.group_key)} (${safe(d.group_key)})/${safe(d.business_type)}`;
      out.push({ name: `${dir}/ур${lo === hi ? lo : `${lo}-${hi}`}${suffix}.${ext(url, r.headers.get('content-type') || '')}`,
                 data: new Uint8Array(await r.arrayBuffer()) });
    } catch (e) { failed.push(`${d.group_key}/${d.business_type}`); }
  }));
  out.sort((a, b) => a.name.localeCompare(b.name));
  return { out, failed };
}

/** The buff of a skin group: the type (the effects tier-3 resources give) and the percent. */
function PerkEditor({ value, types, onChange }) {
  const t = types.find((x) => x.key === value?.effect_type);
  return (
    <div className="flex flex-wrap items-end gap-2">
      <label className="text-xs space-y-1">
        <span className="block text-text-muted">Бафф</span>
        <select value={value?.effect_type || ''} onChange={(e) => onChange({ ...(value || {}), effect_type: e.target.value })}
          className="rounded bg-black/40 border border-white/10 px-2 py-2 text-white text-sm" data-testid="skin-perk-type">
          <option value="">— без баффа —</option>
          {types.map((x) => <option key={x.key} value={x.key}>{x.ru} (как у Т3 «{x.like}»)</option>)}
        </select>
      </label>
      {value?.effect_type && (
        <label className="text-xs space-y-1">
          <span className="block text-text-muted">Процент (до {t?.max_pct ?? 50})</span>
          <input type="number" min="0.01" max={t?.max_pct ?? 50} step="0.5" value={value?.pct ?? ''} onChange={(e) => onChange({ ...value, pct: e.target.value })}
            className="w-24 rounded bg-black/40 border border-white/10 px-2 py-2 text-white text-sm" data-testid="skin-perk-pct" />
        </label>
      )}
    </div>
  );
}

export default function SkinsStudio({ token }) {
  const h = { headers: { Authorization: `Bearer ${token}` } };
  const [manifest, setManifest] = useState(null);
  const [groups, setGroups] = useState([]);
  const [group, setGroup] = useState('standard');
  const [skins, setSkins] = useState([]);
  const [busy, setBusy] = useState(false);
  const [newKey, setNewKey] = useState(''); const [newName, setNewName] = useState('');
  const [perkTypes, setPerkTypes] = useState([]);
  const [perk, setPerk] = useState(null);           // the buff being edited (the open group or the new one)
  const fileRef = useRef(null); const target = useRef(null);

  const load = useCallback(async () => {
    try {
      const [m, g] = await Promise.all([fetch('/sprites/city/manifest.json').then((r) => r.json()), axios.get(`${API}/admin/skins/groups`, h)]);
      setManifest(m); setGroups((g.data.groups || []).filter((x) => x.group_key !== 'standard'));
      const p = await axios.get(`${API}/admin/skins/perks`, h);
      setPerkTypes(p.data.types || []);
    } catch (e) { toast.error('Не удалось загрузить скины'); }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const loadSkins = useCallback(async (gk) => {
    if (!gk || gk === 'standard') return;
    try { const r = await axios.get(`${API}/admin/skins`, { ...h, params: { group_key: gk } }); setSkins(r.data.skins || []); }
    catch (e) { setSkins([]); }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, [load]);
  useEffect(() => { loadSkins(group); }, [group, loadSkins]);
  useEffect(() => { setPerk(group === '__new' ? null : (groups.find((g) => g.group_key === group)?.perk || null)); }, [group, groups]);

  const savePerk = async (gk, p) => {
    try {
      if (p?.effect_type) {
        const r = await axios.put(`${API}/admin/skins/perk/${gk}`, { effect_type: p.effect_type, pct: Number(p.pct) }, h);
        toast.success(`Бафф сохранён: у ${r.data.owners_updated} владельцев обновлён`);
      } else {
        await axios.delete(`${API}/admin/skins/perk/${gk}`, h);
        toast.success('Бафф снят');
      }
      await load();
    } catch (e) { toast.error(e?.response?.data?.detail || 'Не удалось сохранить бафф'); }
  };

  const [zipping, setZipping] = useState(false);
  const download = async (gk) => {
    setZipping(true);
    try {
      // the open group's docs are loaded already; all groups: one request
      const all = gk === group ? skins : (await axios.get(`${API}/admin/skins`, { ...h, params: gk ? { group_key: gk } : {} })).data.skins || [];
      const keep = new Set(groups.map((g) => g.group_key));              // the groups of the studio (not «Стандарт»)
      const docs = all.filter((d) => keep.has(d.group_key));
      const names = Object.fromEntries(groups.map((g) => [g.group_key, g.group_name]));
      const { out, failed } = await skinZipFiles(docs, names);
      if (!out.length) { toast.error('Нет картинок для скачивания'); return; }
      saveBlob(makeZip(out), `skins_${gk || 'all'}.zip`);
      toast.success(`Скачано картинок: ${out.length}${failed.length ? ` · не удалось: ${failed.length}` : ''}`);
    } catch (e) { toast.error('Не удалось собрать архив'); } finally { setZipping(false); }
  };

  const pick = (type, stage) => { target.current = { type, stage }; fileRef.current.value = ''; fileRef.current.click(); };
  const upload = async (file) => {
    if (!file || !target.current) return;
    const gk = group === '__new' ? newKey.trim().toLowerCase() : group;
    const gname = group === '__new' ? newName.trim() : (groups.find((g) => g.group_key === group)?.group_name || '');
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append('group_key', gk); fd.append('group_name', gname); fd.append('business_type', target.current.type);
      fd.append('stage', target.current.stage); fd.append('file', file);
      await axios.post(`${API}/admin/skins/upload`, fd, h);
      toast.success('Скин загружен');
      if (group === '__new') {
        if (perk?.effect_type) await savePerk(gk, perk);         // the buff chosen with the new group
        await load(); setGroup(gk);
      } else { loadSkins(gk); }
    } catch (e) { toast.error(e?.response?.data?.detail || 'Не удалось загрузить'); } finally { setBusy(false); }
  };
  const remove = async (type, stage) => {
    if (!window.confirm('Удалить картинку этой стадии?')) return;
    try { await axios.delete(`${API}/admin/skins/stage/${group}/${type}/${stage}`, h); loadSkins(group); }
    catch (e) { toast.error('Ошибка'); }
  };

  const types = manifest ? Object.entries(manifest.types).sort((a, b) => a[1].tier - b[1].tier || a[1].footprint.localeCompare(b[1].footprint)) : [];
  const imgOf = (type, lvl) => abs((skins.find((s) => s.business_type === type && Number(s.level) === lvl) || {}).image);
  const chip = (key, label) => (
    <button key={key} type="button" onClick={() => setGroup(key)} data-testid={`skins-group-${key}`}
      className={`rounded-lg border px-3 py-2 text-sm ${group === key ? 'border-cyan-400 bg-cyan-500/15 text-white' : 'border-white/10 bg-white/5 text-text-muted hover:text-white'}`}>{label}</button>
  );

  return (
    <div className="space-y-4" data-testid="skins-studio">
      <div className="text-xs text-text-muted">Все картинки зданий в одном месте. «Стандарт» — здания карты (базовый скин каждого игрока). Другие группы — скины, которые выдаются игрокам; у каждого бизнеса по картинке на стадию. Картинка обрабатывается автоматически: тёмный фон вырезается, фундамент встаёт на участок.</div>
      <div className="flex flex-wrap gap-2">
        {chip('standard', '⭐ Стандарт (здания карты)')}
        {groups.map((g) => chip(g.group_key, `${g.group_name || g.group_key} · ${g.count ?? ''}`))}
        {chip('__new', '+ Новая группа')}
        <div className="ml-auto flex gap-2">
          {group !== 'standard' && group !== '__new' && (
            <Button size="sm" variant="outline" disabled={zipping} onClick={() => download(group)} data-testid="skins-download-group">Скачать группу (.zip)</Button>
          )}
          <Button size="sm" variant="outline" disabled={zipping || !groups.length} onClick={() => download(null)} data-testid="skins-download-all">
            {zipping ? 'Собираю архив…' : 'Скачать все скины (.zip)'}</Button>
        </div>
      </div>

      {group === 'standard' && <CitySpritesPanel token={token} />}

      {group !== 'standard' && group !== '__new' && (
        <div className="rounded-xl border border-amber-400/30 bg-amber-500/5 p-3 space-y-2" data-testid="skin-perk-block">
          <div className="text-sm text-white font-semibold">Бафф группы</div>
          <div className="text-[11px] text-text-muted">Скин ставится на любой бизнес игрока; бафф действует только на тот бизнес, на котором стоит скин (налог с продаж и комиссия вывода — на весь счёт, пока скин стоит). Скин с баффом стоит на одном бизнесе за раз: при установке на другой он снимается с прежнего. Не занимает слот усилителя и складывается с Т3.</div>
          <PerkEditor value={perk} types={perkTypes} onChange={setPerk} />
          <Button size="sm" onClick={() => savePerk(group, perk)} data-testid="skin-perk-save">Сохранить бафф</Button>
        </div>
      )}

      {/* a skin group: the same editor as the city buildings (list on the left, preview on the lot and on the map, sliders) */}
      {group !== 'standard' && group !== '__new' && (
        <CitySpritesPanel key={group} token={token} group={group} groupName={groups.find((g) => g.group_key === group)?.group_name || group} />
      )}

      {group === '__new' && (
        <div className="space-y-3">
          {group === '__new' && (
            <div className="grid sm:grid-cols-2 gap-3">
              <input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="Название группы (например, Киберпанк)" className="rounded bg-black/40 border border-white/10 px-3 py-2 text-white text-sm" />
              <input value={newKey} onChange={(e) => setNewKey(e.target.value.replace(/[^a-z0-9_]/gi, '').toLowerCase())} placeholder="Ключ (латиница): cyberpunk" className="rounded bg-black/40 border border-white/10 px-3 py-2 text-white text-sm" data-testid="skins-new-key" />
              <div className="sm:col-span-2"><PerkEditor value={perk} types={perkTypes} onChange={setPerk} /></div>
              <div className="sm:col-span-2 text-[11px] text-text-muted">Загрузите первую картинку ниже — группа создастся (с выбранным баффом).</div>
            </div>
          )}
          <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" onChange={(e) => upload(e.target.files?.[0])} data-testid="skins-file" />
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="text-text-muted"><tr><th className="text-left p-2">Бизнес</th>{STAGES.map(([st, label]) => <th key={st} className="p-2">{label}</th>)}<th className="p-2">Все стадии</th></tr></thead>
              <tbody>
                {types.map(([type, m]) => (
                  <tr key={type} className="border-t border-white/5">
                    <td className="p-2 text-white whitespace-nowrap">{m.name_ru}<span className="block text-[10px] text-text-muted">тир {m.tier} · {m.footprint}</span></td>
                    {STAGES.map(([st, , lvl]) => {
                      const img = group === '__new' ? null : imgOf(type, lvl);
                      return (
                        <td key={st} className="p-1.5 text-center">
                          <div className="mx-auto w-20 h-24 rounded-lg bg-black/30 border border-white/10 flex items-center justify-center overflow-hidden">
                            {img ? <img src={img} alt="" className="w-full h-full object-contain" /> : <span className="text-text-muted">—</span>}
                          </div>
                          <div className="mt-1 flex justify-center gap-1">
                            <Button size="sm" variant="outline" className="h-6 px-2 text-[10px]" disabled={busy || (group === '__new' && !newKey)} onClick={() => pick(type, st)} data-testid={`skins-up-${type}-${st}`}>Загрузить</Button>
                            {img && <Button size="sm" variant="outline" className="h-6 px-2 text-[10px] text-red-300" onClick={() => remove(type, st)}>✕</Button>}
                          </div>
                        </td>
                      );
                    })}
                    <td className="p-1.5 text-center"><Button size="sm" variant="outline" className="h-6 px-2 text-[10px]" disabled={busy || (group === '__new' && !newKey)} onClick={() => pick(type, 'all')}>Загрузить</Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
