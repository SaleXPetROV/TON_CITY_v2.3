import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { packOf } from './source';
import { fillEmpty } from './fillEmpty';
import { hasLanguage, loadLanguage, textOf } from './index';
import { useTranslation } from '../translations';
import { LanguageProvider, useLanguage } from '../../context/LanguageContext';
import { patiently } from '../patientImport';

const LANGS = ['en', 'ru', 'es', 'zh', 'fr', 'de', 'ja', 'ko', 'id'];

it('a pack has every text: in its language, or in English', () => {
  const en = packOf('en');
  for (const l of LANGS) {
    const p = packOf(l);
    for (const part of ['t', 'tutorialUi', 'tutorialSteps', 'guide', 'wiki', 'blackout']) {
      expect(Object.keys(en[part]).filter((k) => !p[part][k])).toEqual([]);
    }
  }
  expect(packOf('ru').t.notifSettings).toBe('Настройки');
});

it('a machine translation fills only an empty place', () => {
  const d = { en: { a: 'A', b: 'B' }, ru: { a: 'А', b: ' ' } };
  fillEmpty({ d }, { d: [[['ru', 'a'], 'x'], [['ru', 'b'], 'Б'], [['es', 'a'], 'Ä']], other: [[['ru', 'a'], 'x']] });
  expect(d.ru).toEqual({ a: 'А', b: 'Б' });
  expect(d.es).toEqual({ a: 'Ä' });
});

it('the screen changes its language when the texts are here; the last choice wins', async () => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  global.fetch = jest.fn(() => Promise.resolve({ ok: true }));
  localStorage.setItem('ton_city_lang', 'ru');
  await loadLanguage('ru');
  let choose;
  const Screen = () => {
    const { lang, setLang } = useLanguage();
    choose = setLang;
    return <p>{`${lang}:${useTranslation(lang).t('notifSettings')}`}</p>;
  };
  const box = document.createElement('div');
  const root = createRoot(box);
  await act(async () => { root.render(<LanguageProvider><Screen /></LanguageProvider>); });
  expect(box.textContent).toBe('ru:Настройки');
  expect(hasLanguage('de')).toBe(false);
  act(() => { choose('de'); choose('es'); });
  expect(box.textContent).toBe('ru:Настройки');
  await act(async () => { await Promise.all([loadLanguage('de'), loadLanguage('es')]); });
  expect(box.textContent).toBe(`es:${packOf('es').t.notifSettings}`);
  expect(textOf('xx', 'notifSettings')).toBeTruthy();                       // an unknown language never breaks the page
  await act(async () => root.unmount());
});

it('a part of the app that did not download is asked for again', async () => {
  const load = jest.fn().mockRejectedValueOnce(new Error('net')).mockRejectedValueOnce(new Error('net')).mockResolvedValue('ok');
  await expect(patiently(load)).resolves.toBe('ok');                        // 0.5 s + 1 s of waiting
  expect(load).toHaveBeenCalledTimes(3);
  await expect(patiently(() => Promise.reject(new Error('gone')), 1)).rejects.toThrow('gone');
});
