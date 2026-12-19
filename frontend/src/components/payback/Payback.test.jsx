import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import PaybackButton from './Payback';

jest.mock('@radix-ui/primitive/is-development', () => ({ IS_DEVELOPMENT: false }), { virtual: true });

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
