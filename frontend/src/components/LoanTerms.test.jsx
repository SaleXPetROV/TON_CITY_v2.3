import { renderToStaticMarkup } from 'react-dom/server';
import { loanLimit, LoanTerms } from './LoanTerms';
import RewardState from './RewardState';

const calc = { business_value: 10, max_credit: 3, minimum_payment_pct: 1,
  government: { available: 2 }, banks: [{bank_id:'b', available:4}] };
test('lending uses smaller of reserve and collateral ceiling', () => {
  expect(loanLimit(calc, 'government')).toBe(2);
  expect(loanLimit(calc, 'b')).toBe(3);
  expect(loanLimit(calc, 'missing')).toBe(0);
});
test('empty pool and missing collateral have separate explanations', () => {
  const view = info => renderToStaticMarkup(<LoanTerms calc={info} lender="missing" lang="ru" />);
  expect(view(calc)).toContain('В фонде нет средств');
  expect(view({...calc, max_credit:0})).toContain('подтверждённая покупка');
});
test('reward state is announced and clears previous reason', () => {
  const reason = 'Свободно 0 мест';
  const display = completed => renderToStaticMarkup(<RewardState completed={completed} lang="ru" reason={reason} />);
  expect(display(false)).toContain(reason);
  expect(display(false)).toContain('role="status"');
  expect(display(true)).toContain('Награда получена');
  expect(display(true)).not.toContain(reason);
});
