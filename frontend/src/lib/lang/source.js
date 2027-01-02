/**
 * All dictionaries of the interface → the pack of one language. Runs during the BUILD (scripts/pack-loader.cjs), so the
 * nine languages never reach the browser together. Only packs/<lang>.js may import this file.
 */
import auto from '../translationsAuto.json';
import { translations } from '../translationsBase';
import { pageTranslations } from '../translationsPages';
import { translationsExtra } from '../translationsExtraTexts';
import { translationsMore } from '../translationsMoreTexts';
import { TUTORIAL_UI, TUTORIAL_STEP_TEXTS } from '../tutorialTranslations';
import { GUIDE_I18N } from '../../guide/guideTexts';
import { WIKI_I18N } from '../../wiki/wikiTexts';
import { BLACKOUT_I18N } from '../../components/blackout/blackoutTexts';
import { fillEmpty } from './fillEmpty';

const TEXTS = { translations, pageTranslations, translationsExtra, translationsMore, TUTORIAL_UI, TUTORIAL_STEP_TEXTS };
fillEmpty(TEXTS, auto);

// The first dictionary that has the text wins; an empty text counts as a missing one.
const CHAIN = [translations, pageTranslations, translationsExtra, translationsMore];

const firstText = (dicts) => {
  const out = {};
  for (const d of dicts) for (const [k, v] of Object.entries(d || {})) if (v && !out[k]) out[k] = v;
  return out;
};

const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);

/** `a` with the gaps filled from `b`, at any depth. */
const over = (a, b) => {
  if (!isObj(a) || !isObj(b)) return a ?? b;
  const out = { ...a };
  for (const k of Object.keys(b)) out[k] = over(a[k], b[k]);
  return out;
};

export function packOf(lang) {
  return {
    t: firstText([...CHAIN.map((d) => d[lang]), ...CHAIN.map((d) => d.en)]),
    tutorialUi: firstText([TUTORIAL_UI[lang], TUTORIAL_UI.en]),
    tutorialSteps: Object.fromEntries(
      Object.entries(TUTORIAL_STEP_TEXTS).map(([id, s]) => [id, firstText([s[lang], s.en])]),
    ),
    guide: over(over(GUIDE_I18N[lang], GUIDE_I18N.en), GUIDE_I18N.ru),
    wiki: over(WIKI_I18N[lang], WIKI_I18N.en),
    blackout: firstText([BLACKOUT_I18N[lang], BLACKOUT_I18N.en]),
    // machine translations of the names (resources, businesses, operations): these dictionaries stay in the app
    names: Object.fromEntries(
      Object.entries(auto).filter(([name]) => !TEXTS[name])
        .map(([name, entries]) => [name, entries.filter(([path]) => path[path.length - 1] === lang)]),
    ),
  };
}
