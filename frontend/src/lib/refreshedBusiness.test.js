import { refreshed } from './refreshedBusiness';

const quote = { cost: { city: 6500 } };
const open = { id: 'a', level: 0, durability: 97, upgrade_cost_data: quote, repair_cost_data: { cost_city: 3 } };

test('the open upgrade window keeps its price at the minute refresh', () => {
  const b = refreshed([{ id: 'b', level: 1 }, { id: 'a', level: 0, durability: 96 }], open);
  expect(b).toEqual({ id: 'a', level: 0, durability: 96, upgrade_cost_data: quote, repair_cost_data: { cost_city: 3 } });
});

test('a new level needs a new price', () => {
  expect(refreshed([{ id: 'a', level: 1 }], open).upgrade_cost_data).toBeUndefined();
});

test('nothing open, or the business is not in the list', () => {
  expect(refreshed([{ id: 'a' }], null)).toBeNull();
  expect(refreshed([], open)).toBe(open);
});
