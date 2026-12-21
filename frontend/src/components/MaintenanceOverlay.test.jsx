import { maintenanceVisible } from './MaintenanceOverlay';

const on = { maintenance: true, authenticated: true, token: 't2', onAdminPage: false, updating: false };

test('an admin never gets the works screen', () => {
  expect(maintenanceVisible({ ...on, appUser: { is_admin: true } })).toBe(false);
  // Telegram signed in again: the old saved token was refused, the new one says «admin»
  expect(maintenanceVisible({ ...on, appUser: null, adminChecked: true, checkedToken: 't2' })).toBe(false);
});

test('a player gets it, but only once we know who is signed in', () => {
  expect(maintenanceVisible({ ...on, appUser: { is_admin: false } })).toBe(true);
  expect(maintenanceVisible({ ...on, appUser: null, adminChecked: false, checkedToken: 't2' })).toBe(true);
  // checked with an older token only: wait instead of covering a possible admin
  expect(maintenanceVisible({ ...on, appUser: null, adminChecked: false, checkedToken: 't1' })).toBe(false);
});

test('works off, guests and the admin page see the game; a server update covers everybody', () => {
  expect(maintenanceVisible({ ...on, maintenance: false, appUser: { is_admin: false } })).toBe(false);
  expect(maintenanceVisible({ ...on, authenticated: false, appUser: null })).toBe(false);
  expect(maintenanceVisible({ ...on, onAdminPage: true, appUser: { is_admin: false } })).toBe(false);
  expect(maintenanceVisible({ ...on, updating: true, appUser: { is_admin: true } })).toBe(true);
});
