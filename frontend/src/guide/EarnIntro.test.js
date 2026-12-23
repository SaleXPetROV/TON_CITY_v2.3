import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import EarnIntro from './EarnIntro';

const mockNavigate = jest.fn();
jest.mock('react-router-dom', () => ({ useNavigate: () => mockNavigate }));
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
  const titles = [];
  for (let i = 0; i < 4; i += 1) {
    titles.push(t('earn-title').textContent);
    expect(t(`earn-cta-${i + 1}`)).toBeTruthy();
    if (i < 3) await click(t('earn-next'));
  }
  expect(titles).toEqual(['Возьмите бизнес бесплатно', 'Запустите смену', 'Продайте товар', 'Улучшите до ур. 1']);
  expect(t('earn-next').textContent).toBe('Начать играть');
  await click(t('earn-next'));
  expect(onClose).toHaveBeenCalledTimes(1);
  expect(mockNavigate).not.toHaveBeenCalled();
});

it('the first step opens the map', async () => {
  await act(async () => root.render(<EarnIntro lang="en" onClose={() => {}} />));
  expect(t('earn-title').textContent).toBe('Take a business for free');
  await click(t('earn-cta-1'));
  expect(mockNavigate).toHaveBeenCalledWith('/ton-island');
});
