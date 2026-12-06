/** «Сезон» — a side button under «Задания» on «Бизнесы» (same 56/64 px size as its neighbours). New Year look: a frosty
 *  night tile with a snow cap and a small garland whose lights blink one after another; a fir tree with a star.
 *  Shown only while there is a season to see (GET /api/season/brief: upcoming / running / just ended) — opens /season. */
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useLanguage } from '@/context/LanguageContext';
import { useTranslation } from '@/lib/translations';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || '';
const LIGHTS = ['#FF4D6D', '#FFD166', '#2BD98A', '#5CE1FF'];

export function FirTree({ className = '' }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden="true">
      <path d="M12 2.2l1.05 2.1 2.3.33-1.67 1.62.4 2.3L12 7.47 9.92 8.56l.4-2.3-1.67-1.62 2.3-.33z" fill="#FFD166" />
      <path d="M12 7.6l4.2 5.2h-2.1l3.6 4.4h-2.4l2.9 3.4H5.8l2.9-3.4H6.3l3.6-4.4H7.8z" fill="#2BD98A" opacity=".95" />
      <rect x="10.9" y="20.6" width="2.2" height="1.8" rx=".4" fill="#9a6a3a" />
      <circle cx="10.3" cy="14.6" r=".75" fill="#FF4D6D" /><circle cx="13.9" cy="17.8" r=".75" fill="#5CE1FF" />
      <circle cx="12.6" cy="11.6" r=".6" fill="#FFD166" />
    </svg>
  );
}

let briefAt = 0;
let briefReq = null;

/** The season to show (GET /api/season/brief) or null. One request serves every user on the page (the button in
 *  both layouts, the snow); asked again after a minute. */
export function useSeasonBrief() {
  const [season, setSeason] = useState(null);
  useEffect(() => {
    let alive = true;
    if (!briefReq || Date.now() - briefAt > 60000) {
      briefAt = Date.now();
      briefReq = fetch(`${BACKEND_URL}/api/season/brief`).then((r) => (r.ok ? r.json() : null))
        .then((d) => d?.season || null).catch(() => { briefAt = 0; return null; });
    }
    briefReq.then((s) => { if (alive) setSeason(s); });
    return () => { alive = false; };
  }, []);
  return season;
}

export default function SeasonButton() {
  const navigate = useNavigate();
  const { language: lang } = useLanguage();
  const { t } = useTranslation(lang);
  const season = useSeasonBrief();
  if (!season) return null;
  return (
    <button type="button" onClick={() => navigate('/season')} data-testid="biz-side-season"
      className="sn-btn relative w-14 h-14 sm:w-16 sm:h-16 rounded-xl flex flex-col items-center justify-end gap-0.5 pb-1 text-[#D7F3FF] active:scale-95 transition-transform focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#5CE1FF]"
      aria-label={t('sn_title_new_year')}>
      {/* snow cap over the top edge */}
      <svg className="absolute -top-[5px] left-[-2px] right-[-2px] w-[calc(100%+4px)] h-[12px] pointer-events-none" viewBox="0 0 64 12" preserveAspectRatio="none" aria-hidden="true">
        <path d="M0 6 Q4 0 10 3 Q15 -1 21 3 Q27 0 32 4 Q38 -1 44 3 Q50 0 55 3 Q60 0 64 5 L64 8 Q60 12 56 8 Q52 11 47 8 Q44 12 40 8 Q35 11 30 8 Q26 12 21 8 Q17 11 12 8 Q8 12 4 8 Q2 10 0 8 Z" fill="#F4FBFF" />
      </svg>
      {/* the garland */}
      <span className="absolute top-[7px] left-1.5 right-1.5 flex justify-between pointer-events-none" aria-hidden="true">
        {LIGHTS.map((c, i) => <i key={c} className="sn-light" style={{ background: c, color: c, animationDelay: `${i * 0.45}s` }} />)}
      </span>
      <FirTree className="relative z-[1] w-6 h-6 sm:w-7 sm:h-7 drop-shadow-[0_0_6px_rgba(92,225,255,.45)]" />
      <span className="relative z-[1] text-[8px] sm:text-[9px] font-bold uppercase tracking-wide text-center leading-tight">{t('sn_btn')}</span>
      <style>{`.sn-btn{background:linear-gradient(180deg,#14306b 0%,#0a1230 70%);border:1px solid rgba(215,243,255,.55);box-shadow:0 0 14px rgba(92,225,255,.28),inset 0 -8px 14px rgba(92,225,255,.12)}
.sn-btn:hover{filter:brightness(1.12)}
.sn-light{display:block;width:5px;height:5px;border-radius:9999px;opacity:.35;animation:snBlink 1.8s ease-in-out infinite}
@keyframes snBlink{0%,100%{opacity:.35;box-shadow:none}45%{opacity:1;box-shadow:0 0 6px currentColor}}
@media (prefers-reduced-motion: reduce){.sn-light{animation:none;opacity:.9}}`}</style>
    </button>
  );
}
