import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import PaybackButton, { ProfitLine, UpgradePaybackLine } from './Payback';

// jest can't resolve radix's subpath exports: a plain window is enough here
jest.mock('@/components/ui/dialog', () => {
  const Box = ({ children, className, ...p }) => <div {...p}>{children}</div>;
  return { Dialog: ({ open, children }) => (open ? <div>{children}</div> : null), DialogContent: Box, DialogHeader: Box, DialogTitle: Box };
});

const savedFetch = global.fetch;
let host;
let root;

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  global.fetch = savedFetch;
  delete global.IS_REACT_ACT_ENVIRONMENT;
});

it.each([true, false])('separates the ideal reference from trade observations (estimated = %s)', async (estimated) => {
  const scenario = {days: estimated ? null : 57.2, day: { profit_city: estimated ? null : 113.7 }};
  const result = {
    days: 40, invest_city: 6500, day: { resource: 'energy', qty: 110, profit_city: 165 },
    market: { estimated, price_city: 3, trades: estimated ? 0 : 14, as_of: '2026-12-17' },
    scenarios: { conservative: scenario, base: scenario, high: scenario }
  };
  global.fetch = jest.fn(async () => ({ ok: true, json: async () => result }));
  await act(async () => root.render(<PaybackButton type="helios" priceTon={6.5} lang="ru" />));
  const btn = host.querySelector('[data-testid="payback-btn"]');
  expect(btn.textContent).toContain(estimated ? 'оценка' : '57,2');
  expect(btn.textContent).not.toContain('40');
  await act(async () => btn.click());
  const market = document.querySelector('[data-testid="market-scenarios"]');
  expect(market.textContent).toContain(estimated ? 'Мало независимых' : '113,7');
  expect(market.textContent).not.toContain('~40');
  expect(document.querySelector('[data-testid="payback-dialog"]').textContent).toContain('~40');
});

it.each([[12, '~12 дн.'], [null, 'неизвестен']])('upgrade line shows the material and the time to collect it (%s)', async (days, text) => {
  const next = { level: 4, mode: 'extra', days: 30, cost_city: 900, extra_city: 30, resource: 'chips', qty: 40,
    material_days_lower_bound: days, material_estimated: days == null };
  global.fetch = jest.fn(async () => ({ ok: true, json: async () => ({ next }) }));
  await act(async () => root.render(<UpgradePaybackLine bizId="b1" lang="ru" />));
  const line = host.querySelector('[data-testid="upgrade-material"]');
  expect(line.textContent).toContain('40 ×');
  expect(line.textContent).toContain(text);
});

it.each([
  [71.7, 'Предполагаемая прибыль:72 $CITY (0.072 GRAM)/сутки'],
  [null, 'Предполагаемая прибыль:до 6,260 $CITY (6.26 GRAM)/сутки'],      // no trades: the ideal day is a ceiling
  [-12.4, 'Предполагаемая прибыль:-12 $CITY (-0.012 GRAM)/сутки'],
])('profit line under the inputs: forecast %s', async (forecast, text) => {
  const scenario = { days: 96.2, day: { profit_city: forecast } };
  const answer = { days: 40, invest_city: 6900, day: { profit_city: 6260 }, scenarios: { conservative: scenario, base: scenario, high: scenario } };
  global.fetch = jest.fn(async () => ({ ok: true, json: async () => answer }));
  await act(async () => root.render(<><ProfitLine type="scrap" priceTon={6.9} /><PaybackButton type="scrap" priceTon={6.9} /></>));
  expect(host.querySelector('[data-testid="estimated-profit"]').textContent).toBe(text);
  expect(global.fetch).toHaveBeenCalledTimes(1);                            // both blocks share one request
});

it('profit line disappears when the server has no answer', async () => {
  global.fetch = jest.fn(async () => ({ ok: false }));
  await act(async () => root.render(<ProfitLine type="scrap" />));
  expect(host.querySelector('[data-testid="estimated-profit"]')).toBeNull();
});
