import { problems, reasonText } from './DepositCheck';
jest.mock('axios', () => ({}));
jest.mock('sonner', () => ({ toast: {} }));

const fine = { shown_address: 'UQ', transactions: true, same_address: true, api_key: true, monitor: { checked_at: new Date().toISOString() } };
test('a healthy set-up has no problems', () => expect(problems(fine)).toEqual([]));
test.each([
  [{ shown_address: '' }, 'кошелёк'], [{ transactions: false }, 'replica set'], [{ monitor: {} }, 'ни разу'],
  [{ monitor: { checked_at: '2026-01-01T00:00:00+00:00' } }, '5 минут'], [{ same_address: false }, 'разные адреса'],
  [{ api_key: false }, 'TONCENTER_API_KEY'],
])('%j is reported', (patch, text) => expect(problems({ ...fine, ...patch }).join(' ')).toContain(text));
test('an unknown code is still shown', () => expect(reasonText('odd_code')).toContain('odd_code'));
