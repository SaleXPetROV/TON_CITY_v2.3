import { packFor } from '@/lib/lang';

/** One text of «Блэкаут острова» (blackoutTexts.js) in the player's language. */
export function bt(lang, key, vars) {
  const s = packFor(lang).blackout?.[key] || key;
  return vars ? s.replace(/\{(\w+)\}/g, (m, k) => (vars[k] != null ? String(vars[k]) : m)) : s;
}
export const dName = (lang, d) => bt(lang, `d${d}`);
