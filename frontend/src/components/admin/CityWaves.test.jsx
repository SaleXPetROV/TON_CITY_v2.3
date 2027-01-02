import { nextStep } from './CityWaves';
jest.mock('axios', () => ({}));
jest.mock('sonner', () => ({ toast: {} }));

const base = { active: true, enabled: true, waiting: false, total: 478, open: 60, taken: 40, closed: 418, blocked: 0, wave: 60, left_to_next: 17 };
test.each([
  [{}, 'Следующие 60 участков откроются, когда займут ещё 17'], [{ active: false }, 'Продажи не начаты'],
  [{ waiting: true }, 'обратный отсчёт'], [{ enabled: false }, 'выключено'], [{ closed: 0 }, 'уже открыты'],
  [{ closed: 0, blocked: 5 }, 'закрытых районах'], [{ taken: 478 }, 'Карта заполнена'], [{ closed: 58 }, 'Следующие 58'],
])('%j', (patch, text) => expect(nextStep({ ...base, ...patch })).toContain(text));
