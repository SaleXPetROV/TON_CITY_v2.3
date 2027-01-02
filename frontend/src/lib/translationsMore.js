/** t('key') + {placeholder} replacement */
export const fill = (s, vars = {}) => String(s || '').replace(/\{(\w+)\}/g, (_, k) => (vars[k] ?? `{${k}}`));

/** «2д 5ч 13мин» — days (if any), hours and minutes left until `iso` (or of `ms`). */
export const fmtLeft = (isoOrMs, t) => {
  const ms = Math.max(0, typeof isoOrMs === 'number' ? isoOrMs : new Date(isoOrMs).getTime() - Date.now());
  const d = Math.floor(ms / 86400000), h = Math.floor((ms % 86400000) / 3600000), m = Math.floor((ms % 3600000) / 60000);
  const part = (n, k) => `${n}${t(k)}`;
  return [d > 0 && part(d, 'tl_d'), (d > 0 || h > 0) && part(h, 'tl_h'), part(m, 'tl_m')].filter(Boolean).join(' ');
};
