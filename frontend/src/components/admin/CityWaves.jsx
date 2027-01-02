import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';

const API = `${process.env.REACT_APP_BACKEND_URL}/api/admin/city/waves`;

/** What happens next, in one sentence. */
export function nextStep(d) {
  if (d.taken === d.total && d.total > 0) return 'Карта заполнена: заняты все участки.';
  if (!d.active) return `Продажи не начаты. Кнопка ниже откроет первые ${d.wave} участков.`;
  if (d.waiting) return 'Идёт обратный отсчёт до открытия продаж.';
  if (!d.closed) return d.blocked ? 'Остались только участки в закрытых районах или с более поздней датой продаж.' : 'Все участки карты уже открыты.';
  if (!d.enabled) return 'Автоматическое открытие выключено.';
  return `Следующие ${Math.min(d.wave, d.closed)} участков откроются, когда займут ещё ${d.left_to_next}.`;
}

export default function CityWaves({ headers, onChange }) {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);

  const run = useCallback(async (request, done) => {
    setBusy(true);
    try {
      setData((await request()).data);
      if (done) { toast.success(done); onChange?.(); }
    } catch (e) {
      const detail = e.response?.data?.detail;
      toast.error(typeof detail === 'string' ? detail : 'Не удалось получить данные об открытии карты');
    } finally { setBusy(false); }
  }, [onChange]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { run(() => axios.get(API, { headers })); }, [headers]);

  if (!data) return null;
  const open = () => {
    if (!window.confirm(`Открыть следующие ${Math.min(data.wave, data.closed)} участков сейчас?`)) return;
    run(() => axios.post(`${API}/open`, {}, { headers }), 'Участки открыты');
  };
  return (
    <section className="glass-panel rounded-2xl border border-white/10 p-5 space-y-4" data-testid="city-waves">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h4 className="text-base font-bold text-white">Автоматическое открытие карты</h4>
        <label className="inline-flex items-center gap-2 text-sm text-white">
          <input type="checkbox" checked={data.enabled} disabled={busy} data-testid="city-waves-enabled"
            onChange={(e) => run(() => axios.put(API, { enabled: e.target.checked }, { headers }), 'Сохранено')} />
          Включено
        </label>
      </div>
      <p className="text-sm text-white" data-testid="city-waves-next">{nextStep(data)}</p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm text-white">
          <thead className="text-xs text-text-muted">
            <tr><th className="py-1 text-left font-medium">Эшелон</th><th className="font-medium">Занято</th><th className="font-medium">Открыто</th><th className="font-medium">Всего</th></tr>
          </thead>
          <tbody className="text-center font-mono">
            {data.tiers.map((t) => (
              <tr key={t.tier} className="border-t border-white/5">
                <td className="py-1.5 text-left font-sans">{t.tier}-й</td><td>{t.taken}</td><td>{t.open}</td><td>{t.total}</td>
              </tr>
            ))}
            <tr className="border-t border-white/20 font-bold">
              <td className="py-1.5 text-left font-sans">Вся карта</td><td>{data.taken}</td><td>{data.open}</td><td>{data.total}</td>
            </tr>
          </tbody>
        </table>
      </div>
      {data.closed > 0 && (
        <button type="button" disabled={busy} onClick={open} data-testid="city-waves-open"
          className="rounded-lg border border-white/20 px-3 py-2 text-sm text-white disabled:opacity-40">
          {data.active ? `Открыть ещё ${Math.min(data.wave, data.closed)} сейчас` : 'Начать продажи'}
        </button>
      )}
      {data.log.length > 0 && (
        <details className="text-sm text-gray-300">
          <summary className="cursor-pointer">Последние открытия</summary>
          <ul className="space-y-1 pt-2">
            {data.log.map((x) => (
              <li key={x.at}>{new Date(x.at).toLocaleString('ru-RU')}: {x.lots} участков ({Object.entries(x.tiers).map(([t, n]) => `${t}-й эшелон ${n}`).join(', ')}){x.reason === 'admin' ? ', вручную' : ''}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
