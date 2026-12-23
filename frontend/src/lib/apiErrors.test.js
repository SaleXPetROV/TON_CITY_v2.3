import { formatErrorDetail } from './apiErrors';

describe('server error codes are shown as text, never as JSON', () => {
  afterEach(() => localStorage.clear());

  it('a known code reads in the player language', () => {
    localStorage.setItem('ton_city_lang', 'ru');
    expect(formatErrorDetail({ code: 'zero_trial_unavailable' })).toMatch(/^Бесплатная аренда недоступна/);
    localStorage.setItem('ton_city_lang', 'en');
    expect(formatErrorDetail({ code: 'plot_already_owned' })).toBe('This plot is already taken by another player.');
  });

  it('an unknown code still reads as a sentence', () => {
    localStorage.setItem('ton_city_lang', 'ru');
    const text = formatErrorDetail({ code: 'something_new' });
    expect(text).toBe('Не удалось выполнить действие (код: something_new).');
    expect(text).not.toMatch(/[{}"]/);
  });

  it('a message from the server wins over the code', () => {
    expect(formatErrorDetail({ code: 'presale_locked', message: 'Покупка недоступна' })).toBe('Покупка недоступна');
  });
});
