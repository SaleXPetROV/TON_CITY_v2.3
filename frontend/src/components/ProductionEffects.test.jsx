import { renderToStaticMarkup } from 'react-dom/server';
import ProductionEffects from './ProductionEffects';

jest.mock('@/context/LanguageContext', () => ({ useLanguage: () => ({ language: 'ru' }) }));
jest.mock('@/lib/translations', () => ({ useTranslation: () => ({ t: (k) => k }) }));
jest.mock('@/components/BusinessBuffs', () => ({ buffTimeLeft: () => '1д 2ч' }));

const fx = (over = {}) => ({
  stack: { output: 1.3, inputs: 0.8, critical_chance: 0.1 },
  uncapped: { output: 1.9, inputs: 0.5, critical_chance: 0.1 },
  limited: ['inputs', 'output'], caps: { output: 1.3, inputs: 0.8, critical_chance: 0.1 },
  caps_applied: true, next_expiry: new Date(Date.now() + 86400000).toISOString(), ...over,
});
const view = (production_effects) => renderToStaticMarkup(<ProductionEffects business={{ id: 'b', production_effects }} />);

test('capped totals are shown with the cap mark and the rule', () => {
  const html = view(fx());
  expect(html).toContain('Итоговая сила усилителей');
  expect(html).toMatch(/×1,30.*предел/);
  expect(html).toMatch(/×0,80.*предел/);
  expect(html).toContain('выпуск не больше ×1,30');
  expect(html).toContain('через 1д 2ч');
});

test('nothing to show without buffs or before the first data', () => {
  expect(view(undefined)).toBe('');
  expect(view(fx({ stack: { output: 1, inputs: 1, critical_chance: 0 }, limited: [] }))).toBe('');
});

test('an uncapped stack has no cap mark', () => {
  const html = view(fx({ stack: { output: 1.08, inputs: 1, critical_chance: 0 }, limited: [] }));
  expect(html).toContain('×1,08');
  expect(html).not.toContain('(предел)');
});
