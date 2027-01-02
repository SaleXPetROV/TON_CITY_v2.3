// Texts of the tutorial (tutorialTranslations.js) in the player's language, from its pack (lib/lang/).
import { packFor } from './lang';

export const getUiText = (lang, key) => packFor(lang).tutorialUi?.[key] || key;
export const getStepText = (lang, stepId, key) => packFor(lang).tutorialSteps?.[stepId]?.[key] || '';
