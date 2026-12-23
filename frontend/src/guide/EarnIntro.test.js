import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import EarnIntro from './EarnIntro';

jest.mock('@/lib/uiI18n', () => ({ useUiText: (ns, lang, L) => L[lang] || L.ru }));

let host, root;
const t = (id) => host.querySelector(`[data-testid="${id}"]`);
const click = (el) => act(async () => { el.click(); });

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  jest.clearAllMocks();
});

it('shows how to earn in 4 steps: free business → shift → sell → level 1', async () => {
  const onClose = jest.fn();
  await act(async () => root.render(<EarnIntro lang="ru" onClose={onClose} />));
  expect(host.querySelectorAll('.ei-dots button')).toHaveLength(4);
  expect(host.textContent).toContain('Как играть и зарабатывать в GRAM CITY');
  // step 1: only «Далее» — no «Пропустить», no button to a page (owner, 23 Dec 2026)
  expect([...host.querySelectorAll('.ei-btns button')].map((b) => b.textContent)).toEqual(['Далее']);
  const titles = [];
  for (let i = 0; i < 4; i += 1) {
    titles.push(t('earn-title').textContent);
    expect(host.querySelectorAll('.ei-body button, .ei-body a')).toHaveLength(0);
    if (i < 3) await click(t('earn-next'));
  }
  expect(titles).toEqual(['Возьмите бизнес бесплатно', 'Запустите смену', 'Продайте товар', 'Улучшите до ур. 1']);
  expect(t('earn-next').textContent).toBe('Начать играть');
  await click(t('earn-next'));
  expect(onClose).toHaveBeenCalledTimes(1);
});

it('closes with ✕ on the first step', async () => {
  const onClose = jest.fn();
  await act(async () => root.render(<EarnIntro lang="en" onClose={onClose} />));
  expect(t('earn-title').textContent).toBe('Take a business for free');
  await click(t('earn-close'));
  expect(onClose).toHaveBeenCalledTimes(1);
});
