import { useState } from 'react';
import { useTradeRequest } from '../lib/useTradeRequest';

function city(gram, lang) {
  return new Intl.NumberFormat(lang === 'ru' ? 'ru-RU' : 'en-US', { maximumFractionDigits: 3 }).format(gram * 1000) + ' $CITY';
}

export function loanLimit(calc, lender) {
  if (!calc) return 0;
  const terms = lender === 'government' ? calc.government : calc.banks?.find(b => b.bank_id === lender);
  return Math.max(0, Math.min(Number(calc.max_credit) || 0, Number(terms?.available) || 0));
}

export function LoanTerms({ calc, lender, lang }) {
  const ru = lang === 'ru';
  const limit = loanLimit(calc, lender);
  return <section className="rounded-xl border border-amber-400/30 bg-amber-400/5 p-3 text-sm text-white" aria-live="polite">
    <div className="flex flex-wrap justify-between gap-1">
      <span className="text-gray-300">{ru ? 'Подтверждённая стоимость залога' : 'Verified collateral value'}</span>
      <strong>{city(calc.business_value, lang)}</strong>
    </div>
    <div className="mt-2 flex flex-wrap justify-between gap-1 text-amber-300">
      <span>{ru ? 'Доступно в кредит' : 'Available to borrow'}</span>
      <strong>{city(limit, lang)}</strong>
    </div>
    <p className="mt-2 text-xs leading-relaxed text-gray-300">
      {!calc.max_credit ? (ru ? 'Для залога нужна подтверждённая покупка за реальные средства.' : 'Collateral requires a verified real payment.')
        : !limit ? (ru ? 'В фонде нет средств. Выберите другого кредитора.' : 'No funds available. Choose another lender.')
        : ru ? 'Лимит учитывает 30% стоимости залога и остаток фонда.' : 'Limited to 30% of collateral and available funds.'}
    </p>
    <p className="mt-1 text-xs leading-relaxed text-gray-300">
      {ru ? 'Для снятия просрочки внесите суммарно ' : 'To clear arrears, pay a total of '}
      {calc.minimum_payment_pct}% {ru ? 'суммы кредита или весь остаток долга.' : 'of the principal or the remaining debt.'}
    </p>
  </section>;
}

export function BankReserve({ initial, bankId, token, api, lang, refresh, submit = fetch }) {
  const ru = lang === 'ru';
  const [available, setAvailable] = useState(initial);
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const once = useTradeRequest();
  const amount = Number(value.replace(',', '.')) / 1000;
  const valid = /^\d+([.,]\d{1,3})?$/.test(value) && Number.isFinite(amount) && amount > 0;
  const act = async release => {
    if (busy || !valid) return;
    setBusy(true);
    setMessage('');
    try {
      const result = await once({ bankId, amount, release }, ({ bankId: id, ...body }) =>
        submit(api + '/credit/bank/' + encodeURIComponent(id) + '/reserve', {
          method: 'POST', headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
          body: JSON.stringify(body)
        }));
      if (!result?.ok) throw new Error();
      const data = await result.json();
      setAvailable(data.available);
      setMessage(ru ? 'Остаток обновлён' : 'Balance updated');
      setValue('');
      refresh?.();
    } catch {
      setMessage(ru ? 'Проверьте баланс и историю операций перед повтором.' : 'Check your balance and history before retrying.');
    } finally { setBusy(false); }
  };
  return <section className="rounded-xl border border-cyan-400/20 bg-cyan-400/5 p-3 text-sm text-white">
    <div className="flex flex-wrap justify-between gap-1">
      <span>{ru ? 'Свободный резерв банка' : 'Available lending reserve'}</span>
      <strong className="text-cyan-300">{city(available, lang)}</strong>
    </div>
    <p className="mt-2 text-xs leading-relaxed text-gray-300">{ru ? 'Пополнение списывается с реального баланса. Выданная часть возвращается в резерв по мере погашения кредита.' : 'Deposits use your real balance. Principal returns to the reserve as loans are repaid.'}</p>
    <label className="mt-2 block text-xs">{ru ? 'Сумма в $CITY' : 'Amount in $CITY'}
      <input className="mt-1 w-full rounded-lg border border-white/20 bg-black/30 p-2 text-base" inputMode="decimal" value={value}
        disabled={busy} onChange={e => setValue(e.target.value)} />
    </label>
    <div className="mt-2 flex flex-wrap gap-2">
      <button type="button" className="flex-1 rounded-lg bg-cyan-300 px-2 py-2 font-semibold text-black disabled:opacity-40" disabled={!valid || busy} onClick={() => act(false)}>{ru ? 'Пополнить' : 'Deposit'}</button>
      <button type="button" className="flex-1 rounded-lg border border-white/30 px-2 py-2 disabled:opacity-40" disabled={!valid || busy || amount > available} onClick={() => act(true)}>{ru ? 'Вернуть' : 'Release'}</button>
    </div>
    {message && <p className="mt-2 text-xs" role="status">{message}</p>}
  </section>;
}
