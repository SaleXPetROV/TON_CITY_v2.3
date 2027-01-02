// t('key') of the interface. The texts themselves: translationsBase / Pages / ExtraTexts / MoreTexts — the browser
// gets them as ONE ready pack of the player's language (lib/lang/).
import { usePacks, textOf } from './lang';

export { textOf };

/** The text in the language, or in English (the pack is built with it), or the key itself. */
export const useTranslation = (lang = 'en') => {
  usePacks();                                 // draws again when a pack arrives
  return { t: (key) => textOf(lang, key) };
};

// Available languages
export const languages = [
  { code: 'en', name: 'English', flag: '🇬🇧' },
  { code: 'ru', name: 'Русский', flag: '🇷🇺' },
  { code: 'es', name: 'Español', flag: '🇪🇸' },
  { code: 'zh', name: '中文', flag: '🇨🇳' },
  { code: 'fr', name: 'Français', flag: '🇫🇷' },
  { code: 'de', name: 'Deutsch', flag: '🇩🇪' },
  { code: 'ja', name: '日本語', flag: '🇯🇵' },
  { code: 'ko', name: '한국어', flag: '🇰🇷' },
  { code: 'id', name: 'Indonesia', flag: '🇮🇩' },
];
