/** The penalty for leaving an alliance (server: alliances.next_penalty / core.effects.leave_penalty): every business
 *  makes −5 … −20 % for a week; at the maximum no alliance can be joined until the end. `penalty` = {pct, until, blocked}. */
import { useEffect, useState } from 'react';
import { TrendingDown } from 'lucide-react';
import { fill, fmtLeft } from '@/lib/translationsMore';
import { buffTimeLeft } from '@/components/BusinessBuffs';

const running = (p) => (p?.until && new Date(p.until).getTime() > Date.now() ? p : null);

/** The penalty while it runs (null after its end), re-checked every 30 s. */
export function useLivePenalty(penalty) {
  const [, tick] = useState(0);
  const until = penalty?.until;
  useEffect(() => {
    if (!until) return undefined;
    const id = setInterval(() => tick((x) => x + 1), 30000);
    return () => clearInterval(id);
  }, [until]);
  return running(penalty);
}

export function LeavePenaltyNotice({ penalty, t }) {
  const p = useLivePenalty(penalty);
  if (!p) return null;
  const left = fmtLeft(p.until, t);
  return (
    <div className="rounded-xl border border-red-400/40 bg-red-500/10 p-3 space-y-1 text-sm" data-testid="leave-penalty">
      <div className="flex items-center gap-2 font-bold text-red-200"><TrendingDown className="w-4 h-4 shrink-0" />{t('al_pen_title')}</div>
      <div className="text-white/80">{fill(t('al_pen_now'), { p: p.pct })}</div>
      <div className="text-red-200/90 text-xs">{p.blocked ? fill(t('al_err_leave_block'), { t: left }) : fill(t('al_pen_left'), { t: left })}</div>
    </div>
  );
}

/** «−5% · 6д 23ч» next to the status of a business. */
export function LeavePenaltyChip({ penalty, t }) {
  const p = useLivePenalty(penalty);
  if (!p) return null;
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-red-400/40 bg-red-500/15 px-2 py-0.5 text-[11px] font-semibold text-red-200 whitespace-nowrap"
      title={t('al_pen_title')} data-testid="leave-penalty-chip">
      <TrendingDown className="w-3 h-3" />−{p.pct}% · {buffTimeLeft(p.until, t)}
    </span>
  );
}

/** Lines of the «Leave the alliance?» window. `next` = {pct, days, blocked} — what this exit costs (null: no penalty). */
export function leaveWarning({ next, current, config, t }) {
  const rejoin = fill(t('al_rejoin_in'), { n: config.rejoin_cooldown_hours });
  if (!next) return [rejoin];
  const live = running(current);
  return [
    live ? fill(t('al_pen_warn_more'), { a: live.pct, p: next.pct, d: next.days }) : fill(t('al_pen_warn'), { p: next.pct, d: next.days }),
    ...(next.blocked ? [t('al_pen_warn_block')]
      : [fill(t('al_pen_warn_next'), { s: config.leave_penalty_step_pct, m: config.leave_penalty_max_pct }), rejoin]),
  ];
}
