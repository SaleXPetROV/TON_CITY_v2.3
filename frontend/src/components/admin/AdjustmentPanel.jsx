import { useState } from 'react';
import axios from 'axios';

const format = value => new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 9 }).format(value);
const field = 'w-full min-w-0 rounded-lg border border-gray-600 bg-gray-900 p-2 text-sm text-white';
const button = 'rounded-lg bg-teal-300 px-3 py-2 text-sm font-bold text-gray-950 disabled:opacity-40';

export function adjustmentPreview(user, asset, raw) {
  const before = Number(asset === 'real' ? user.balance_ton : asset === 'bonus' ? user.bonus_balance : user.resources?.[asset]) || 0;
  const delta = Number(String(raw).trim().replace(',', '.'));
  const after = Number((before + delta).toFixed(9));
  const money = asset === 'real' || asset === 'bonus';
  const valid = Number.isFinite(delta) && delta !== 0 && Math.abs(delta) <= 1000000 && after >= 0 &&
    (money ? Number(delta.toFixed(6)) === delta : Number.isInteger(delta));
  return { before, delta, after, valid };
}

// One number per filled-in change: a repeated click or a lost answer never applies it twice;
// edited fields are a new change.
const newTicket = () => `adj-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

export default function AdjustmentPanel({ user, catalog = {}, api, headers, refresh, client = axios, demo = false }) {
  const [asset, setAsset] = useState('real');
  const [raw, setRaw] = useState('');
  const [ticket, setTicket] = useState(newTicket);
  const [reason, setReason] = useState('');
  const [code, setCode] = useState('');
  const [rows, setRows] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const { before, delta, after, valid } = adjustmentPreview(user, asset, raw);
  const base = api + '/admin/adjustments/';
  const personal = base + encodeURIComponent(user.id);
  const ready = !busy && /^\d{6}$/.test(code);

  async function send(action, row) {
    if (busy) return;
    setBusy(true);
    setMessage('');
    const config = { headers: { ...headers, 'X-Admin-TOTP': code } };
    setCode('');
    try {
      if (action === 'list') {
        setRows((await client.get(personal, config)).data);
      } else if (action === 'submit') {
        const res = await client.post(personal, { asset, delta, ticket, reason: reason.trim() }, config);
        setRows(null);
        setTicket(newTicket());
        if (res.data.status === 'completed') {
          setMessage('Готово. Новый остаток ' + format(res.data.after));
          setRaw('');
          refresh?.();
        } else setMessage('Заявка сохранена. Её должен подтвердить другой администратор.');
      } else {
        const r = await client.post(base + encodeURIComponent(row._id) + '/approve', {}, config);
        setRows(rows.filter(x => x._id !== row._id));
        setMessage('Проведено. Итоговый остаток ' + format(r.data.after));
        refresh?.();
      }
    } catch (e) {
      const detail = e.response?.data?.detail;
      setMessage(({ second_admin_required: 'Для подтверждения нужен другой администратор.',
        insufficient_account_balance: 'В фонде недостаточно средств.', ticket_conflict: 'Номер занят другой заявкой.',
        admin_2fa_enrollment_required: 'Подключите двухфакторную аутентификацию.',
        insufficient_available_balance: 'Недостаточно свободных средств.', insufficient_stock: 'На складе меньше, чем вы списываете.',
        self_adjustment: 'Свой собственный баланс изменить нельзя.', 'Invalid TOTP code': 'Неверный код 2FA.',
        wallet_transactions_required: 'База работает без транзакций. На сервере выполните deploy/mongo-replica-set.sh.' })[detail] ||
        'Запрос не подтверждён. Обновите карточку игрока и проверьте остаток перед повтором.');
    } finally { setBusy(false); }
  }

  return <section className="space-y-3 rounded-xl border border-gray-700 bg-gray-950 p-4 text-gray-200">
    <h3 className="font-bold text-white">Корректировка счёта</h3>
    <p className="text-xs leading-relaxed text-gray-300">Укажите изменение со знаком: +10 начислит, −5 спишет. Баланс меняется сразу, запись остаётся в журнале.</p>
    <div className="grid grid-cols-2 gap-2 text-xs">
      <label>Актив<select className={field} value={asset} onChange={e => { setAsset(e.target.value); setTicket(newTicket()); }}>
        <option value="real">GRAM</option><option value="bonus">Бонусы</option>
        {Object.entries(catalog).map(([id, r]) => <option key={id} value={id}>{r.name_ru || id}</option>)}
      </select></label>
      <label>Изменение<input className={field} placeholder="+10 или −5" value={raw} onChange={e => { setRaw(e.target.value.replace('−', '-')); setTicket(newTicket()); }}/></label>
    </div>
    <div className="grid grid-cols-3 gap-1 rounded-lg bg-gray-800 p-3 text-xs">
      {[['Было', format(before)], ['Изменение', valid ? (delta > 0 ? '+' : '') + format(delta) : '—'], ['Станет', valid ? format(after) : '—']].map(([label, amount]) =>
        <div key={label} className="min-w-0">{label}<strong className="mt-1 block break-all text-base text-teal-200">{amount}</strong></div>)}
    </div>
    {raw && !valid && <p className="text-xs text-amber-300">Проверьте сумму и остаток. Для ресурсов нужны целые единицы.</p>}
    <label className="block text-xs">Причина (от 8 символов)<textarea className={field} maxLength={300} value={reason} onChange={e => { setReason(e.target.value); setTicket(newTicket()); }}/></label>
    <label className="block text-xs">{demo ? 'Учебный код 000000' : 'Код 2FA'}<input className={field} type="password" autoComplete="one-time-code" inputMode="numeric" maxLength={6} value={code} onChange={e => setCode(e.target.value)}/></label>
    <div className="flex flex-wrap gap-2">
      <button type="button" className={button} disabled={!ready || !valid || reason.trim().length < 8} onClick={() => send('submit')}>Изменить баланс</button>
      <button type="button" className="rounded-lg border border-gray-600 px-3 py-2 text-sm disabled:opacity-40" disabled={!ready} onClick={() => send('list')}>Старые заявки</button>
    </div>
    <p aria-live="polite" className="text-sm text-teal-200">{message}</p>
    {rows?.length === 0 && <p className="text-xs">Ожидающих заявок нет.</p>}
    {rows?.map(row => <div key={row._id} className="space-y-2 break-words rounded-lg bg-gray-800 p-3 text-sm">
      <b>{row.ticket} · {row.kind} · {row.asset}</b>
      <p>{row.reason}</p><p>Автор {row.operator}</p>
      <p>При подаче {format(row.preview)} → {format(row.preview + row.delta)}. Изменение {format(row.delta)}</p>
      <button type="button" className={button} disabled={!ready} onClick={() => send('approve', row)}>Подтвердить с новым кодом</button>
    </div>)}
  </section>;
}
