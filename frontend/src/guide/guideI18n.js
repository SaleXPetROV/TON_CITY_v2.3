import { packFor } from '@/lib/lang';

/** One text of the guide (guideTexts.js) in the player's language. `path` like 's17.x' or 'ui.next'. */
export const gt = (lang, path) => path.split('.').reduce((o, k) => (o == null ? o : o[k]), packFor(lang).guide) ?? '';

/** Fill {placeholders}. */
export function fill(s, vars) {
  return String(s || '').replace(/\{(\w+)\}/g, (m, k) => (vars && vars[k] != null ? String(vars[k]) : m));
}
