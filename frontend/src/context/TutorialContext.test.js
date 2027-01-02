import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { TutorialProvider, TutorialOnboarding, useTutorial } from './TutorialContext';
import TradingPage from '../pages/TradingPageNew';
import MyBusinessesPage from '../pages/MyBusinessesPage';

// Render the actual practice pages with no sockets, external services or navigation.
const mockNavigate = jest.fn();
// Jest 27 cannot resolve the package's conditional subpath export.
jest.mock('@radix-ui/primitive/is-development', () => ({ IS_DEVELOPMENT: false }), { virtual: true });
jest.mock('react-router-dom', () => ({
  useNavigate: () => mockNavigate,
  useSearchParams: () => [new URLSearchParams(), () => {}],
  useLocation: () => ({ pathname: '/trading', search: '' }),
}));
jest.mock('@/context/LanguageContext', () => ({ useLanguage: () => ({ language: 'ru' }) }));
jest.mock('@/lib/userSocket', () => ({ subscribeUserSocket: () => () => {} }));
jest.mock('@/lib/gameMode', () => ({ getGameMode: () => 'real' }));
jest.mock('@/lib/skins', () => ({ fetchSkinsIndex: async () => ({}), resolveSkinUrl: () => null }));
jest.mock('@/lib/citySprites', () => ({ citySpriteUrl: () => null }));
jest.mock('@/hooks/useQuestReadyCount', () => () => 0);
jest.mock('@/components/NotificationCenter', () => ({ useChatUnreadCount: () => ({ count: 0 }) }));
jest.mock('@/components/SeasonButton', () => ({ __esModule: true, default: () => null, useSeasonBrief: () => null }));
jest.mock('@/components/Sidebar', () => () => null);
jest.mock('@/components/PageHeader', () => () => null);
jest.mock('@/components/BusinessProfileHeader', () => () => null);
jest.mock('@/components/BusinessBuffs', () => ({}));
jest.mock('@/components/EventBanner', () => () => null);
jest.mock('@/components/ShiftButton', () => () => null);
jest.mock('@/components/payback/Payback', () => () => null);
jest.mock('@/components/SkinPicker', () => () => null);
jest.mock('@/components/RentalDialogs', () => ({}));
jest.mock('@/components/spot/SpotTrading', () => () => <div data-testid="real-book" />);
jest.mock('@/components/TenderContractsTab', () => () => null);
jest.mock('@/components/DemoQuickTrade', () => () => null);
jest.mock('@/components/ResourceInfoModal', () => () => null);
jest.mock('@/wiki/WikiHelp', () => () => null);
jest.mock('canvas-confetti', () => () => {});

const user = { id: 'guest', language_chosen: true };
const t = name => document.querySelector('[data-testid="' + name + '"]');
const response = data => ({ ok: true, status: 200, json: async () => data });
let host, root, tour, session;

function Probe() {
  tour = useTutorial();
  return null;
}

function render(content) {
  return act(async () => {
    root.render(<TutorialProvider user={user}><Probe />{content}</TutorialProvider>);
  });
}

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
  localStorage.setItem('token', 'test-token');
  session = { active: true, completed: false, onboarding_mode: 'tutorial', current_step_id: 'buy_lot',
    state: { granted_resources: { neuro_core: 5 } } };
  global.fetch = jest.fn(async url => {
    if (url.endsWith('/tutorial/status')) return response(session);
    if (url.endsWith('/tutorial/seed-lot')) return response({ lot: {
      id: 'bot-lot', resource_type: 'neuro_core', amount: 5, price_per_unit: 0.5, tutorial: true,
    } });
    if (url.endsWith('/tutorial/advance')) {
      session.current_step_id = 'create_lot';
      return response({ ok: true });
    }
    if (url.endsWith('/my/businesses')) return response({ businesses: [{ id: 'real', business_type: 'helios' }] });
    if (url.endsWith('/my/resources')) return response({ resources: { neuro_core: 9999 } });
    if (url.endsWith('/market/listings') || url.endsWith('/market/my-listings')) {
      return response({ listings: [{ id: 'real', resource_type: 'neuro_core', amount: 9999, price_per_unit: 1 }] });
    }
    return response({});
  });
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  jest.clearAllMocks();
  localStorage.clear();
  delete global.fetch;
  delete global.IS_REACT_ACT_ENVIRONMENT;
});

it('keeps the normal guide and Spot order book outside the tour', async () => {
  session = { active: false, completed: true, onboarding_mode: 'quests' };
  await render(<><TutorialOnboarding><div data-testid="guide" /></TutorialOnboarding><TradingPage user={user} /></>);
  expect(t('guide')).toBeTruthy();
  expect(t('real-book')).toBeTruthy();
  expect(t('tutorial-trading-tab-my')).toBeNull();
});

it('never resets or restarts a completed tour on manual launch', async () => {
  session = { active: false, completed: true, onboarding_mode: 'tutorial', t3_reward_claimed: true };
  await render(null);
  await act(async () => { await tour.launch(); });
  expect(tour.showStartModal).toBe(false);
  expect(mockNavigate).toHaveBeenCalledWith('/tasks');
  expect(fetch.mock.calls.every(([url]) => url.endsWith('/tutorial/status'))).toBe(true);
});

it('shows only practice lots and controls even if the player owns sellable stock', async () => {
  await render(<TradingPage user={user} />);
  expect(t('tutorial-buy-bot-lot-btn')).toBeTruthy();
  expect(t('market-lot-real')).toBeNull();
  expect(t('real-book')).toBeNull();
  session.current_step_id = 'go_trading_my';
  await act(async () => { await tour.refreshStatus(); });
  await act(async () => { t('tutorial-trading-tab-my').click(); });
  expect(t('tutorial-create-lot-btn')).toBeTruthy();
  expect(t('my-lot-real')).toBeNull();
  session = { ...session, current_step_id: 'observe_listing', state: {
    fake_listing: { tutorial: true, id: 'practice', amount: 4, price_per_unit: 0.1, resource_type: 'neuro_core' },
    granted_resources: { neuro_core: 1 },
  } };
  await act(async () => { await tour.refreshStatus(); });
  expect(t('my-lot-practice')).toBeTruthy();
  expect(t('my-lot-actions-practice')).toBeNull();
  expect(t('tutorial-create-lot-btn')).toBeNull();
  expect(host.textContent).not.toContain('9999');
});

it('displays the practice business and the one remaining T3 without enabling a real buff', async () => {
  session = { ...session, current_step_id: 'explain_t3_buff', state: {
    granted_resources: { biomass: 50, neuro_core: 1 },
    fake_business: { tutorial: true, id: 'practice', business_type: 'helios', level: 1, durability: 100 },
  } };
  await render(<MyBusinessesPage user={user} />);
  expect(t('tutorial-business-card')).toBeTruthy();
  expect(t('business-card-real')).toBeNull();
  expect(t('resource-card-neuro_core').textContent).toContain('× 1');
  await act(async () => { t('resource-card-neuro_core').click(); });
  expect(t('resource-buff-modal')).toBeTruthy();
  expect(t('resource-buff-activate').disabled).toBe(true);
  expect(fetch.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false);
});

it('mounts the interactive tutorial instead of the task guide for an active session', async () => {
  session = { ...session, current_step_id: 'welcome',
    current_step: { id: 'welcome', index: 0, gate: 'client_ack' } };
  await render(<TutorialOnboarding><div data-testid="guide" /></TutorialOnboarding>);
  expect(t('guide')).toBeNull();
  expect(t('tutorial-card')).toBeTruthy();
  expect(t('tutorial-primary-action-btn')).toBeTruthy();
});
