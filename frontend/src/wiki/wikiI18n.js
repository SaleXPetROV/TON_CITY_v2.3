import { packFor } from '@/lib/lang';

/** Interface strings of «Справочник» (wikiTexts.js) in the player's language: wt(lang)('path.to.text'). */
export const wt = (lang) => (k) => k.split('.').reduce((o, p) => (o ? o[p] : undefined), packFor(lang).wiki) ?? k;
export const fill = (s, v = {}) => String(s ?? '').replace(/\{(\w+)\}/g, (m, k) => (v[k] != null ? String(v[k]) : m));
