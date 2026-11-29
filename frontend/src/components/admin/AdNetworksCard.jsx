/** Admin → «Реклама»: every ad network in ONE queue (backend/ads.py, frontend lib/monetag.js) — RichAds, GigaPub, TADS,
 *  a network by its cabinet code (OnClickA, …) next to Monetag and AdsGram; the order, the load timeout, the cool-down
 *  of a failing network, «авто-порядок», and the fill-rate statistics of every network. Russian only. */
import { useEffect, useState } from 'react';
import axios from 'axios';
import { Button } from '@/components/ui/button';

const API = `${process.env.REACT_APP_BACKEND_URL || ''}/api`;
const inp = 'rounded bg-black/40 border border-white/10 px-2 py-1.5 text-white text-sm w-full';
const ALL = ['adsgram', 'monetag', 'richads', 'gigapub', 'custom', 'tads'];
const NAME = { adsgram: 'AdsGram', monetag: 'Monetag', richads: 'RichAds', gigapub: 'GigaPub', tads: 'TADS', custom: 'Своя сеть' };
const ST = { shown: 'показано', no_fill: 'нет рекламы', timeout: 'долго', sdk: 'не загрузилась', failed: 'ошибка', skipped: 'закрыл игрок', cooldown: 'пропущена (пауза)' };

function Net({ title, on, onToggle, children, note, testid }) {
  return (
    <div className={`rounded-lg border p-3 space-y-2 ${on ? 'border-emerald-400/40 bg-emerald-500/[0.04]' : 'border-white/10 bg-white/[0.02]'}`} data-testid={testid}>
      <label className="flex items-center gap-2 text-sm font-bold text-white"><input type="checkbox" checked={!!on} onChange={(e) => onToggle(e.target.checked)} /> {title}</label>
      {note && <div className="text-[11px] text-text-muted leading-relaxed">{note}</div>}
      <div className="grid md:grid-cols-2 gap-2 text-xs text-text-muted">{children}</div>
    </div>
  );
}

export default function AdNetworksCard({ c, set, h }) {
  const [stats, setStats] = useState(null);
  const [days, setDays] = useState(7);
  useEffect(() => {
    axios.get(`${API}/admin/ads/network-stats?days=${days}`, h).then((r) => setStats(r.data)).catch(() => setStats(null));
  }, [days]); // eslint-disable-line react-hooks/exhaustive-deps

  const order = (() => {
    const o = (c.network_order || []).filter((n) => ALL.includes(n));
    if (!o.length) (c.ads_order === 'adsgram_first' || c.ads_order === 'adsgram' ? ['adsgram', 'monetag'] : ['monetag', 'adsgram']).forEach((n) => o.push(n));
    ALL.forEach((n) => { if (!o.includes(n)) o.push(n); });
    return o;
  })();
  const move = (i, d) => { const o = [...order]; const j = i + d; if (j < 0 || j >= o.length) return; [o[i], o[j]] = [o[j], o[i]]; set('network_order', o); };
  const isOn = (n) => (n === 'monetag' ? !!c.monetag_zone_id && c.ads_order !== 'adsgram'
    : n === 'adsgram' ? !!c.adsgram_enabled && !!c.adsgram_block_id && c.ads_order !== 'monetag'
      : n === 'richads' ? !!c.richads_enabled && !!c.richads_pub_id && !!c.richads_app_id
        : n === 'gigapub' ? !!c.gigapub_enabled && !!c.gigapub_project_id
          : n === 'tads' ? !!c.tads_enabled && !!c.tads_widget_id : !!c.custom_enabled && !!c.custom_sdk_src && !!c.custom_show_fn);

  return (
    <div className="rounded-xl border border-fuchsia-400/30 bg-fuchsia-500/5 p-4 space-y-3" data-testid="ads-networks">
      <div className="font-bold text-white">🌐 Рекламные сети — одна очередь показа</div>
      <div className="text-[11px] text-text-muted leading-relaxed">
        Все включённые сети участвуют в каждом показе (ежедневный бонус, игры, «Посмотри рекламу»): приложение пробует их по очереди, и если у сети
        нет рекламы, её скрипт не загрузился за отведённое время или она выдала ошибку — сразу берётся следующая. Скрипты сетей загружаются заранее в фоне
        (через секунду после открытия приложения), поэтому по нажатию реклама стартует без ожидания. Если игрок сам закрыл рекламу — следующую не показываем.
      </div>

      <Net title="RichAds" on={c.richads_enabled} onToggle={(v) => set('richads_enabled', v)} testid="ads-net-richads"
        note={<>Кабинет RichAds → Telegram Mini Apps: из выданного кода возьмите <b>pubId</b> и <b>appId</b>. Показ — видео (triggerInterstitialVideo). <span className="text-amber-200">Важно: в боевом режиме скрипт RichAds сам показывает рекламу при нажатиях в приложении — попросите менеджера RichAds выключить авто-показ, чтобы реклама шла только по кнопке.</span> Подтверждения от сервера RichAds нет — просмотр засчитывается по отчёту приложения.</>}>
        <label className="space-y-1"><span>pubId</span><input className={inp} value={c.richads_pub_id || ''} onChange={(e) => set('richads_pub_id', e.target.value)} placeholder="например 792361" /></label>
        <label className="space-y-1"><span>appId</span><input className={inp} value={c.richads_app_id || ''} onChange={(e) => set('richads_app_id', e.target.value)} placeholder="например 1396" /></label>
      </Net>

      <Net title="GigaPub" on={c.gigapub_enabled} onToggle={(v) => set('gigapub_enabled', v)} testid="ads-net-gigapub"
        note={<>Кабинет GigaPub: <b>ID проекта</b> из кода <code>ad.gigapub.tech/script?id=…</code>. Показ — rewarded-видео (window.showGiga). Если основной адрес не отвечает, берётся резервный ru-ad.gigapub.tech. Просмотр засчитывается по отчёту приложения.</>}>
        <label className="space-y-1"><span>ID проекта</span><input className={inp} value={c.gigapub_project_id || ''} onChange={(e) => set('gigapub_project_id', e.target.value)} /></label>
      </Net>

      <Net title="TADS" on={c.tads_enabled} onToggle={(v) => set('tads_enabled', v)} testid="ads-net-tads"
        note={<>Кабинет TADS → Publisher → Widgets: создайте виджет типа <b>Fullscreen</b> с наградой (rewarded) и вставьте его ID. Награда засчитывается, когда TADS сообщает о просмотре (onShowReward); «нет рекламы» — onAdsNotFound.</>}>
        <label className="space-y-1"><span>ID виджета</span><input className={inp} value={c.tads_widget_id || ''} onChange={(e) => set('tads_widget_id', e.target.value)} /></label>
      </Net>

      <Net title={`Своя сеть по коду из кабинета — ${c.custom_name || 'OnClickA'}`} on={c.custom_enabled} onToggle={(v) => set('custom_enabled', v)} testid="ads-net-custom"
        note={<>Для сетей, которые выдают код только в кабинете (например <b>OnClickA</b>: partners.onclicka.com → ad spot → код). Из кода нужны: адрес скрипта (https://…) и имя функции показа, которая возвращает promise (как show_123 у Monetag). Если функция принимает параметры — впишите их JSON. Просмотр засчитывается по отчёту приложения.</>}>
        <label className="space-y-1"><span>Название (для админки)</span><input className={inp} value={c.custom_name || ''} onChange={(e) => set('custom_name', e.target.value)} placeholder="OnClickA" /></label>
        <label className="space-y-1"><span>Адрес скрипта</span><input className={inp} value={c.custom_sdk_src || ''} onChange={(e) => set('custom_sdk_src', e.target.value)} placeholder="https://…/sdk.js" /></label>
        <label className="space-y-1"><span>Функция показа</span><input className={inp} value={c.custom_show_fn || ''} onChange={(e) => set('custom_show_fn', e.target.value)} placeholder="show_123 или window.sdk.show" /></label>
        <label className="space-y-1"><span>Параметры вызова (JSON, необязательно)</span><input className={inp} value={c.custom_args || ''} onChange={(e) => set('custom_args', e.target.value)} placeholder='{"spotId": 123}' /></label>
      </Net>

      <div className="rounded-lg border border-white/10 p-3 space-y-2" data-testid="ads-net-order">
        <div className="text-sm font-bold text-white">Очередь сетей</div>
        <div className="space-y-1">
          {order.map((n, i) => (
            <div key={n} className="flex items-center gap-2 text-sm">
              <span className="w-6 text-text-muted">{i + 1}.</span>
              <span className={`flex-1 ${isOn(n) ? 'text-white' : 'text-white/35'}`}>{NAME[n]}{n === 'custom' && c.custom_name ? ` (${c.custom_name})` : ''}{isOn(n) ? '' : ' — выключена'}</span>
              <button type="button" className="px-2 rounded border border-white/15 text-white/80" onClick={() => move(i, -1)}>↑</button>
              <button type="button" className="px-2 rounded border border-white/15 text-white/80" onClick={() => move(i, 1)}>↓</button>
            </div>
          ))}
        </div>
        <label className="flex items-center gap-2 text-sm text-white"><input type="checkbox" checked={!!c.auto_order} onChange={(e) => set('auto_order', e.target.checked)} data-testid="ads-auto-order" />
          Авто-порядок: сети с лучшим заполнением за 3 дня — первыми (сеть с менее чем 30 попытками остаётся на своём месте)</label>
        {stats?.order_now?.length > 0 && <div className="text-[11px] text-text-muted">Сейчас у игроков: {stats.order_now.map((n) => NAME[n]).join(' → ')}</div>}
        <div className="grid md:grid-cols-4 gap-2 text-xs text-text-muted">
          <label className="space-y-1"><span>Скрипт сети должен загрузиться за, мс</span><input type="number" min={1000} max={15000} className={inp} value={c.load_timeout_ms ?? 3000} onChange={(e) => set('load_timeout_ms', e.target.value)} /></label>
          <label className="space-y-1"><span>Сбоев подряд до паузы сети</span><input type="number" min={1} max={10} className={inp} value={c.cooldown_fails ?? 2} onChange={(e) => set('cooldown_fails', e.target.value)} /></label>
          <label className="space-y-1"><span>Пауза сети, мин</span><input type="number" min={0} max={60} className={inp} value={c.cooldown_min ?? 4} onChange={(e) => set('cooldown_min', e.target.value)} /></label>
          <label className="space-y-1"><span>Фоновая загрузка скриптов через, мс</span><input type="number" min={0} max={10000} className={inp} value={c.warm_delay_ms ?? 1000} onChange={(e) => set('warm_delay_ms', e.target.value)} /></label>
        </div>
      </div>

      <div className="rounded-lg border border-white/10 p-3 space-y-2" data-testid="ads-net-stats">
        <div className="flex items-center gap-2">
          <div className="text-sm font-bold text-white flex-1">Статистика сетей</div>
          {[1, 7, 30].map((d) => <Button key={d} size="sm" variant={days === d ? 'default' : 'outline'} className="h-7" onClick={() => setDays(d)}>{d === 1 ? 'сутки' : `${d} дн.`}</Button>)}
        </div>
        {!stats?.rows?.length ? <div className="text-[11px] text-text-muted">Пока нет данных: статистика появится после первых показов у игроков.</div> : (
          <table className="w-full text-xs">
            <thead><tr className="text-text-muted text-left"><th className="py-1">Сеть</th><th>Попыток</th><th>Показано</th><th>Заполнение</th><th>Загрузка, мс</th><th>Нет рекламы</th><th>Долго / не загрузилась</th><th>Ошибки</th><th>Закрыл игрок</th></tr></thead>
            <tbody>{stats.rows.map((r) => (
              <tr key={r.network} className="border-t border-white/5 text-white/85">
                <td className="py-1">{NAME[r.network] || r.network}</td><td>{r.tries}</td><td>{r.shown}</td>
                <td className={r.fill_rate >= 70 ? 'text-emerald-300' : r.fill_rate >= 40 ? 'text-amber-300' : 'text-red-300'}>{r.fill_rate}%</td>
                <td>{r.avg_load_ms ?? '—'}</td><td>{r.no_fill}</td><td>{(r.timeout || 0) + (r.sdk || 0)}</td><td>{r.failed}</td><td>{r.skipped}</td>
              </tr>))}</tbody>
          </table>
        )}
        {stats?.countries?.length > 0 && (
          <div className="text-[11px] text-text-muted">По странам: {stats.countries.slice(0, 12).map((x) => `${x.country} · ${NAME[x.network] || x.network}: ${x.fill_rate}% из ${x.tries}`).join(' · ')}</div>
        )}
        <div className="text-[10px] text-text-muted">Статусы: {Object.entries(ST).map(([k, v]) => `${k} — ${v}`).join(' · ')}.</div>
      </div>
    </div>
  );
}
