import { chromeOverlays } from './useTelegramWebApp';

jest.mock('react-router-dom', () => ({ useLocation: () => ({}), useNavigate: () => () => {} }), { virtual: true });

const win = (innerWidth, innerHeight) => ({ innerWidth, innerHeight, screen: { width: 1512, height: 982 } });

test('phone: fullscreen means the buttons lie over the page', () => {
  expect(chromeOverlays({ platform: 'android', isFullscreen: true }, win(1, 1))).toBe(true);
  expect(chromeOverlays({ platform: 'ios', isFullscreen: false }, win(1, 1))).toBe(false);
});

test('computer: a window with its own title bar has no buttons over the page, whatever isFullscreen says', () => {
  expect(chromeOverlays({ platform: 'macos', isFullscreen: true }, win(403, 646))).toBe(false);
  expect(chromeOverlays({ platform: 'tdesktop', isFullscreen: true }, win(1512, 982))).toBe(true);
});
