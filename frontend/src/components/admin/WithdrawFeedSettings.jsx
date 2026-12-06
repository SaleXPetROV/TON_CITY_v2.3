/** Админка → Telegram: одобренные выводы в чат игры (backend/withdraw_feed.py) */
import { useEffect, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { RefreshCw } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';

const API = `${process.env.REACT_APP_BACKEND_URL || ''}/api/admin/withdraw-feed`;
const headers = () => ({ headers: { Authorization: `Bearer ${localStorage.getItem('token') || localStorage.getItem('ton_city_token')}` } });
const LANG_NAMES = { ru: 'Русский', en: 'English', es: 'Español', zh: '中文', fr: 'Français', de: 'Deutsch', ja: '日本語', ko: '한국어', id: 'Indonesia' };
const errText = (e, fallback) => e?.response?.data?.detail || fallback;

export default function WithdrawFeedSettings() {
  const [c, setC] = useState(null);
  const [busy, setBusy] = useState('');
  // `chat` is what the admin stored; empty = the game chat (default_chat, shown as the placeholder)
  useEffect(() => { axios.get(API, headers()).then((r) => setC(r.data)).catch(() => {}); }, []);
  if (!c) return null;

  const save = async (patch = {}) => {
    const next = { ...c, ...patch };
    setBusy('save');
    try {
      const r = await axios.put(API, { on: next.on, chat: (next.chat || '').trim(), lang: next.lang }, headers());
      setC(r.data);
      toast.success('Сохранено');
    } catch (e) {
      toast.error(errText(e, 'Ошибка сохранения'));
    } finally {
      setBusy('');
    }
  };
  const test = async () => {
    setBusy('test');
    try {
      const r = await axios.post(`${API}/test`, {}, headers());
      toast.success(`Пример отправлен в ${r.data.chat}`);
    } catch (e) {
      toast.error(errText(e, 'Не отправлено'));
    } finally {
      setBusy('');
    }
  };

  return (
    <div className="pt-2 border-t border-white/10" data-testid="withdraw-feed-settings">
      <div className="flex items-center justify-between gap-2 mb-1">
        <label className="text-xs text-text-muted">Одобренные выводы в чат</label>
        <Switch checked={!!c.on} disabled={!!busy} onCheckedChange={(v) => save({ on: v })} data-testid="withdraw-feed-on" />
      </div>
      <div className="flex gap-2">
        <Input
          data-testid="withdraw-feed-chat"
          type="text"
          placeholder={c.default_chat || '@gramcity_chat'}
          value={c.chat || ''}
          onChange={(e) => setC((x) => ({ ...x, chat: e.target.value }))}
          className="bg-white/5 border-white/10"
        />
        <select
          data-testid="withdraw-feed-lang"
          value={c.lang}
          onChange={(e) => setC((x) => ({ ...x, lang: e.target.value }))}
          className="bg-white/5 border border-white/10 rounded-md px-2 text-sm"
        >
          {Object.keys(LANG_NAMES).map((l) => <option key={l} value={l} className="bg-[#0b1020]">{LANG_NAMES[l]}</option>)}
        </select>
      </div>
      <div className="flex gap-2 mt-2">
        <Button onClick={() => save()} disabled={!!busy} className="flex-1 bg-[#26A5E4] text-white" data-testid="withdraw-feed-save">
          {busy === 'save' ? <RefreshCw className="w-4 h-4 animate-spin" /> : 'Сохранить'}
        </Button>
        <Button onClick={test} disabled={!!busy} variant="outline" className="flex-1 border-white/10" data-testid="withdraw-feed-test">
          {busy === 'test' ? <RefreshCw className="w-4 h-4 animate-spin" /> : 'Отправить пример'}
        </Button>
      </div>
      <p className="text-xs text-text-muted mt-1">
        Каждый выполненный вывод (админ одобрил, автовыплата, мгновенный вывод из банка) бот публикует в чат: сумма,
        ник и адрес кошелька скрыты наполовину, без ссылки на транзакцию. Чат — @username, ссылка t.me/… или id (-100…);
        пусто — {c.default_chat || 'чат игры'}. Бот должен быть участником чата с правом писать сообщения.
      </p>
    </div>
  );
}
