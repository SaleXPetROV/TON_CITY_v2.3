import { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';

// Why a payment is not on the balance, in the admin's words. Codes come from backend/core/deposits.py.
const REASON = {
  sender_wallet_not_linked: 'Кошелёк отправителя не привязан ни к одному аккаунту. Игроку нужно привязать его в настройках.',
  deposit_predates_link: 'Оплата пришла раньше, чем игрок привязал кошелёк.',
  admin_review: 'Старый платёж, найден при проверке истории.',
  wallet_changed: 'Игрок сменил кошелёк после оплаты.',
  chain_event_mismatch: 'Сеть не подтвердила платёж: монеты вернулись отправителю или данные не совпали.',
  awaiting_confirmations: 'Ждёт подтверждений сети.',
  wallet_transactions_required: 'База работает без транзакций: зачислить нельзя, пока MongoDB не переведена в replica set.',
  second_admin: 'Ждёт подтверждения другого администратора.',
  waiting: 'В обработке, сервер повторит сам.',
};
const ERROR = {
  ...REASON,
  deposit_processed: 'Этот платёж уже зачислен.',
  manual_deposit_forbidden: 'Сумма больше лимита ручного зачисления (MANUAL_DEPOSIT_LIMIT на сервере).',
  admin_2fa_enrollment_required: 'Сначала подключите двухфакторную защиту своему аккаунту.',
  settled_before_update: 'Платёж пришёл до обновления и считается уже рассчитанным вручную.',
  self_adjustment: 'Нельзя зачислить платёж самому себе.',
};
export const reasonText = (code) => REASON[code] || `Сервер повторит попытку (${code}).`;

/** What is wrong with the set-up, most important first. */
export function problems(d) {
  const out = [];
  if (!d.shown_address) out.push('Не указан кошелёк для пополнений.');
  if (!d.transactions) out.push('MongoDB работает без replica set. Пополнения не зачисляются. На сервере выполните deploy/mongo-replica-set.sh.');
  if (!d.monitor?.checked_at) out.push('Проверка платежей ещё ни разу не запускалась.');
  else if (Date.now() - new Date(d.monitor.checked_at).getTime() > 5 * 60 * 1000) out.push('Проверка платежей не запускалась больше 5 минут. Перезапустите сервер.');
  if (d.monitor?.error === 'toncenter_unavailable') out.push('Toncenter не ответил на последний запрос. Сервер повторит сам.');
  if (!d.same_address) out.push('В настройках сети и в списке кошельков разные адреса. Игроки видят адрес из списка. Сервер проверяет оба.');
  if (!d.api_key) out.push('Не задан TONCENTER_API_KEY. Без ключа сеть часто отказывает в ответе, и зачисление задерживается.');
  return out;
}

export default function DepositCheck({ api, token, adminPost }) {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState('');

  const load = useCallback(async () => {
    try {
      setData((await axios.get(`${api}/admin/deposits-check`, { headers: { Authorization: `Bearer ${token}` } })).data);
    } catch (_) { toast.error('Не удалось проверить пополнения'); }
  }, [api, token]);
  useEffect(() => { load(); }, [load]);

  const act = async (id, request, done) => {
    if (busy) return;
    setBusy(id);
    try {
      toast.success(done((await request()).data));
      await load();
    } catch (e) {
      const detail = e.response?.data?.detail;
      toast.error(e.__cancelled ? 'Действие отменено' : ERROR[detail] || (typeof detail === 'string' ? detail : 'Запрос не выполнен'));
    } finally { setBusy(''); }
  };
  const rescan = () => act('rescan', () => adminPost(`${api}/admin/deposits-rescan`),
    (r) => r.error ? 'История прочитана не полностью. Повторите через минуту.' : `Проверено. Зачислено платежей: ${r.credited}`);
  const credit = (row) => act(row.tx_hash, () => adminPost(`${api}/admin/deposits/${row.tx_hash}/credit`,
    { ticket: `dep-${row.tx_hash}`, reason: 'Ручное зачисление пополнения' }), (r) => r.status === 'completed' ? `Зачислено ${r.delta} GRAM` : 'Запрос создан. Его должен подтвердить другой администратор.');

  if (!data) return null;
  const list = problems(data);
  const fresh = data.items.filter((x) => !x.before_update);
  const old = data.items.filter((x) => x.before_update);
  return (
    <section className="space-y-3 rounded-xl border border-white/10 bg-white/5 p-4" data-testid="deposit-check">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-lg font-semibold text-white">Проверка пополнений</h3>
        <button type="button" disabled={!!busy} onClick={rescan} data-testid="deposit-rescan"
          className="rounded-lg border border-white/20 px-3 py-2 text-sm text-white disabled:opacity-40">
          {busy === 'rescan' ? 'Проверяю…' : 'Проверить заново'}
        </button>
      </div>
      {list.length === 0
        ? <p className="text-sm text-green-400">Платежи проверяются. Ошибок настройки нет.</p>
        : <ul className="space-y-1 text-sm text-amber-300">{list.map((x) => <li key={x}>{x}</li>)}</ul>}
      <h4 className="text-sm font-semibold text-white">Не зачислено: {fresh.length}</h4>
      {fresh.map((row) => (
        <div key={row.tx_hash} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-black/30 p-3 text-sm">
          <div className="min-w-0 flex-1 basis-60">
            <b className="text-white">{row.amount} GRAM</b>
            <span className="text-gray-400"> · {new Date(row.utime * 1000).toLocaleString('ru-RU')}{row.username ? ` · ${row.username}` : ''}</span>
            <p className="break-words text-gray-300">{reasonText(row.reason)}</p>
            <p className="break-all font-mono text-xs text-gray-400">{row.wallet}</p>
          </div>
          {row.user_id && (
            <button type="button" disabled={!!busy} onClick={() => credit(row)}
              className="rounded-lg bg-green-600 px-3 py-2 font-semibold text-white disabled:opacity-40">
              {busy === row.tx_hash ? 'Зачисляю…' : 'Зачислить'}
            </button>
          )}
        </div>
      ))}
      {old.length > 0 && (
        <details className="text-sm text-gray-300" data-testid="deposit-before-update">
          <summary className="cursor-pointer py-2">Пришли до обновления: {old.length}</summary>
          <p className="pb-2">Сервер их не зачислит: они считаются рассчитанными вручную. Если какого-то платежа нет среди ваших начислений, измените баланс игрока вручную.</p>
          <ul className="space-y-2">
            {old.map((row) => (
              <li key={row.tx_hash} className="rounded-lg bg-black/30 p-3">
                <b className="text-white">{row.amount} GRAM</b> · {new Date(row.utime * 1000).toLocaleString('ru-RU')}{row.username ? ` · ${row.username}` : ''}
                <p className="break-all font-mono text-xs text-gray-400">{row.wallet}</p>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
