import { isPageStart, startPagePath } from './startPages';

it('turns a bot start parameter into a page, everything else is a referral code', () => {
  expect(startPagePath('go-purchases')).toBe('/trading?tab=operations&sub=purchases');
  expect(startPagePath('go-support')).toBe('/support-only');
  expect(startPagePath('go-wiki-first-days')).toBe('/wiki/first-days');
  expect(startPagePath('my_businesses')).toBe('/my-businesses');
  expect(startPagePath('go-nowhere')).toBeNull();
  expect(startPagePath('go-constructor')).toBeNull();
  expect(startPagePath('7b0c4c1e-1111-2222-3333-444455556666')).toBeNull();
  expect(isPageStart('go-nowhere')).toBe(true);           // never stored as an inviter
  expect(isPageStart('my_businesses')).toBe(true);
  expect(isPageStart('7b0c4c1e')).toBe(false);
});
