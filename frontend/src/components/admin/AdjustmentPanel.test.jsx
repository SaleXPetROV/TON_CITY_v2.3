import { adjustmentPreview } from './AdjustmentPanel';
jest.mock('axios', () => ({}));

const player = {balance_ton:15.5, bonus_balance:0.1, resources:{energy:125}};
test('preview normalizes the decimal comma and separates assets', () => {
  expect(adjustmentPreview(player,'real','+2,5')).toEqual({before:15.5,delta:2.5,after:18,valid:true});
  expect(adjustmentPreview(player,'bonus','0.2').after).toBe(0.3);
  expect(adjustmentPreview(player,'energy','-125').after).toBe(0);
});
test.each([['energy','0.5'],['energy','-126'],['real','0'],['real','0.0000001'],['bonus','-0.2'],['real','Infinity']])(
  'refuse %s change of %s', (asset, change) => {
    expect(adjustmentPreview(player, asset, change).valid).toBe(false);
  }
);
