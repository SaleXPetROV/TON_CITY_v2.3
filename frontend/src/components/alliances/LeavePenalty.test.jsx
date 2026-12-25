import { renderToStaticMarkup } from 'react-dom/server';
import { LeavePenaltyChip, LeavePenaltyNotice, leaveWarning } from './LeavePenalty';
import A from '@/lib/translationsAlliances';

const RU = { tl_d: 'д', tl_h: 'ч', tl_m: 'мин' };
const t = (k) => A[k]?.[1] || RU[k] || k;
const inDays = (d) => new Date(Date.now() + d * 86400000 + 30000).toISOString();
const config = { rejoin_cooldown_hours: 24, leave_penalty_step_pct: 5, leave_penalty_max_pct: 20 };

test('the notice shows the share and the time left; at the maximum — the reason of the block', () => {
  const html = renderToStaticMarkup(<LeavePenaltyNotice t={t} penalty={{ pct: 5, until: inDays(6), blocked: false }} />);
  expect(html).toContain('на 5% меньше');
  expect(html).toContain('Осталось: 6д 0ч 0мин');
  const max = renderToStaticMarkup(<LeavePenaltyNotice t={t} penalty={{ pct: 20, until: inDays(2), blocked: true }} />);
  expect(max).toContain('пока нельзя вступить в альянс, подать заявку');
  expect(max).toContain('Осталось: 2д 0ч 0мин');
});

test('nothing is shown without a penalty or after its end', () => {
  expect(renderToStaticMarkup(<LeavePenaltyNotice t={t} penalty={null} />)).toBe('');
  expect(renderToStaticMarkup(<LeavePenaltyChip t={t} penalty={{ pct: 5, until: inDays(-1) }} />)).toBe('');
});

test('the warning before leaving names the cost of this very exit', () => {
  const first = leaveWarning({ next: { pct: 5, days: 7, blocked: false }, current: null, config, t });
  expect(first[0]).toBe('После выхода все ваши бизнесы 7 дн. будут производить на 5% меньше.');
  expect(first).toHaveLength(3);
  const last = leaveWarning({ next: { pct: 20, days: 7, blocked: true }, current: { pct: 15, until: inDays(3) }, config, t });
  expect(last[0]).toContain('уже есть штраф −15%');
  expect(last[0]).toContain('на 20% меньше');
  expect(last[1]).toContain('нельзя будет вступить в альянс');
  expect(leaveWarning({ next: null, current: null, config, t })).toEqual(['Вступить в альянс снова можно будет через 24 ч.']);
});

test('every new text has all 9 languages and the same placeholders', () => {
  const ph = (s) => (s.match(/\{\w+\}/g) || []).sort().join();
  Object.keys(A).filter((k) => /^al_(pen_|leave_q|rejoin_in|err_.*leave_block)/.test(k)).forEach((k) => {
    expect(A[k]).toHaveLength(9);
    A[k].forEach((s) => expect(ph(s)).toBe(ph(A[k][0])));
  });
});
