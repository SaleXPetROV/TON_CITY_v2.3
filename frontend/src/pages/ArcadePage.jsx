/** /arcade and /arcade/:gameId — the Arcade (src/arcade/ArcadeApp.jsx) inside the usual page chrome. */
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import Sidebar from '@/components/Sidebar';
import { ScrollArea } from '@/components/ui/scroll-area';
import ArcadeApp from '@/arcade/ArcadeApp';
import { GAMES } from '@/arcade/core';
import { useLanguage } from '@/context/LanguageContext';
import { useTranslation } from '@/lib/translations';

export default function ArcadePage({ user, refreshBalance }) {
  const { gameId } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const { language: lang } = useLanguage();
  const { t } = useTranslation(lang);
  // back = the page the player came from (opened by a link: to «Бизнесы»)
  const goBack = () => (location.key && location.key !== 'default' ? navigate(-1) : navigate('/my-businesses'));
  return (
    <div className="flex h-screen bg-void" data-testid="arcade-page">
      <Sidebar user={user} refreshBalance={refreshBalance} />
      <div className="flex-1 overflow-hidden lg:ml-16">
        <ScrollArea className="h-full">
          {/* Telegram Mini App: start below Telegram's own buttons («Назад», «⌄ ⋮») */}
          <div className="px-4 lg:px-6 pb-bottom-nav max-w-lg mx-auto w-full min-w-0" style={{ paddingTop: 'calc(var(--tg-safe-top, 0px) + var(--bo-strip, 0px) + 1rem)' }}>
            <button type="button" onClick={goBack} aria-label={t('sn_back')} data-testid="arcade-back"
              className="mb-3 w-[38px] h-[38px] rounded-full flex items-center justify-center text-white/85 bg-white/[0.06] border border-white/15 hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-amber-300">
              <ArrowLeft className="w-5 h-5" />
            </button>
            <ArcadeApp initialGame={GAMES.includes(gameId) ? gameId : null} />
          </div>
        </ScrollArea>
      </div>
    </div>
  );
}
