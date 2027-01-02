/**
 * The texts of the interface, one language at a time.
 *
 * Translators edit the dictionaries (translationsBase / Pages / ExtraTexts / MoreTexts, tutorialTranslations, guideTexts,
 * wikiTexts, blackoutTexts). The build turns them into nine ready packs — packs/<lang>.js, see source.js — and the
 * browser downloads only the player's one, with English already in the places nobody has translated.
 * index.js waits for the first pack before drawing; a new language is shown once its pack is here (LanguageContext).
 */
import { useSyncExternalStore } from 'react';
import { resourceI18n, businessI18n, buffI18n, contractI18n, transactionTypeI18n } from '../translationsExtra';
import { BUSINESS_NAMES } from '../businessNames';
import { RESOURCE_NAMES } from '../resourceConfig';
import { patiently } from '../patientImport';
import { fillEmpty } from './fillEmpty';

// `lang-xx` is the name of the file in the build: craco.config.js tells the page to fetch it early
const PACKS = {
  en: () => import(/* webpackChunkName: "lang-en" */ './packs/en'),
  ru: () => import(/* webpackChunkName: "lang-ru" */ './packs/ru'),
  es: () => import(/* webpackChunkName: "lang-es" */ './packs/es'),
  zh: () => import(/* webpackChunkName: "lang-zh" */ './packs/zh'),
  fr: () => import(/* webpackChunkName: "lang-fr" */ './packs/fr'),
  de: () => import(/* webpackChunkName: "lang-de" */ './packs/de'),
  ja: () => import(/* webpackChunkName: "lang-ja" */ './packs/ja'),
  ko: () => import(/* webpackChunkName: "lang-ko" */ './packs/ko'),
  id: () => import(/* webpackChunkName: "lang-id" */ './packs/id'),
};
const NAMES = { resourceI18n, businessI18n, buffI18n, contractI18n, transactionTypeI18n, BUSINESS_NAMES, RESOURCE_NAMES };
const EMPTY = { t: {} };

const loaded = {};
const loading = {};
const listeners = new Set();
let version = 0;
let last = null;                                     // what to show while the asked one is on its way

const has = (lang) => Object.prototype.hasOwnProperty.call(PACKS, lang);
const known = (lang) => (has(lang) ? lang : 'en');

/** Resolves when the texts of the language are here. */
export function loadLanguage(asked) {
  const lang = known(asked);
  if (loaded[lang]) return Promise.resolve();
  if (!loading[lang]) {
    loading[lang] = patiently(PACKS[lang]).then(({ default: pack }) => {
      fillEmpty(NAMES, pack.names);
      loaded[lang] = pack;
      last = pack;
      version += 1;
      listeners.forEach((f) => f());
    });
  }
  return loading[lang];
}

export const hasLanguage = (lang) => !!loaded[known(lang)];

/** The language chosen on this device, or null. */
export function storedLanguage() {
  try {
    const lang = localStorage.getItem('ton_city_lang');
    return has(lang) ? lang : null;
  } catch (e) { return null; }
}

/** The pack of the language; until it arrives — the one that is already here. */
export function packFor(asked) {
  const pack = loaded[known(asked)];
  if (pack) return pack;
  loadLanguage(asked);
  return last || EMPTY;
}

export const textOf = (lang, key) => packFor(lang).t[key] || key;

const subscribe = (f) => { listeners.add(f); return () => listeners.delete(f); };
const current = () => version;
export const usePacks = () => useSyncExternalStore(subscribe, current);
