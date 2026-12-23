import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { TutorialProvider, TutorialOnboarding, useTutorial } from './TutorialContext';

// Owner, 23 Dec 2026: the first entry shows the short «how to earn» guide to every player; the long tour is
// started from the menu only.
const mockNavigate = jest.fn();
jest.mock('react-router-dom', () => ({ useNavigate: () => mockNavigate }));
jest.mock('@/components/tutorial/TutorialStartModal', () => () => <div data-testid="tour-start" />);
jest.mock('@/components/tutorial/TutorialTour', () => () => <div data-testid="tour" />);
jest.mock('@/components/tutorial/TutorialFinishModal', () => ({
  TutorialFinishConfirm: () => null, TutorialCompletedModal: () => null, TutorialAbandonConfirm: () => null,
}));

const user = { id: 'p1', language_chosen: true };
let host, root, tour, session;
const t = (id) => host.querySelector(`[data-testid="${id}"]`);
function Probe() { tour = useTutorial(); return null; }
const render = (content) => act(async () => {
  root.render(<TutorialProvider user={user}><Probe />{content}</TutorialProvider>);
});

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
  localStorage.setItem('token', 'test-token');
  global.fetch = jest.fn(async (url) => ({ ok: true, status: 200,
    json: async () => (url.endsWith('/tutorial/status') ? session : {}) }));
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  jest.clearAllMocks();
  localStorage.clear();
  delete global.fetch;
});

it('shows the short guide at first entry for the tour cohort too, never the tour by itself', async () => {
  jest.useFakeTimers();
  session = { active: false, completed: false, onboarding_mode: 'tutorial', t3_reward_claimed: false };
  await render(<TutorialOnboarding><div data-testid="guide" /></TutorialOnboarding>);
  await act(async () => { jest.advanceTimersByTime(2000); });
  jest.useRealTimers();
  expect(t('guide')).toBeTruthy();
  expect(tour.showStartModal).toBe(false);
  await act(async () => { await tour.launch(); });
  expect(tour.showStartModal).toBe(true);          // the menu still starts the tour
  expect(t('tour-start')).toBeTruthy();
  expect(t('guide')).toBeNull();                   // …and the guide steps aside, no two overlays at once
});

it('a running tour replaces the guide', async () => {
  session = { active: true, completed: false, onboarding_mode: 'tutorial', current_step_id: 'welcome',
    current_step: { id: 'welcome', index: 0, gate: 'client_ack' } };
  await render(<TutorialOnboarding><div data-testid="guide" /></TutorialOnboarding>);
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(t('guide')).toBeNull();
  expect(t('tour')).toBeTruthy();
});
