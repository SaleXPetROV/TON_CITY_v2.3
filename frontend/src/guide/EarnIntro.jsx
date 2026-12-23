/**
 * «Как заработать в GRAM City» — the first-entry guide. Owner, 23 Dec 2026: the fewest steps that show how to earn,
 * so 4: take the free business → run a shift → sell → level 1 (main balance, withdrawable). It opens by itself the
 * first time a player enters the game (and again after «Пройти гид заново», or from the «?» of any page).
 * Nothing is clicked for the player: each step says what to do and offers a button to the right page.
 * Texts: src/i18n/earn.json (the server's LibreTranslate text wins for every language but Russian, backend/ui_i18n.py).
 * Pictures: the game's own business, resource and truck sprites (public/sprites).
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useUiText } from '@/lib/uiI18n';
import L from '@/i18n/earn.json';
import './earn.css';

const SP = '/sprites';
const f = (s, v) => Object.entries(v || {}).reduce((a, [k, x]) => a.split(`{${k}}`).join(String(x)), String(s || ''));

// step → the page its button opens
const CTA = { 1: '/ton-island', 2: '/my-businesses', 3: '/trading?tab=spot', 4: '/my-businesses' };
const N = 4;

/** The picture of a step: the game's own sprites, arranged per step. */
function Art({ n, T }) {
  switch (n) {
    case 1: return (
      <div className="ei-plot">
        <div className="ei-tile" />
        <img src={`${SP}/city/bio_farm/stage1.webp`} alt="" className="ei-b big" />
        <span className="ei-chip cyan">{T.i_free}</span>
      </div>
    );
    case 2: return (
      <div className="ei-shift">
        <svg viewBox="0 0 120 120" className="ei-ring" aria-hidden="true">
          <circle cx="60" cy="60" r="54" className="bg" /><circle cx="60" cy="60" r="54" className="fg" />
        </svg>
        <img src={`${SP}/city/quartz_mine/stage3.webp`} alt="" className="ei-b" />
        <span className="ei-chip green">⏱ {T.i_shift}</span>
      </div>
    );
    case 3: return (
      <div className="ei-book" aria-hidden="true">
        {[['3.30', '4.5K', 90], ['3.20', '820', 40], ['3.05', '310', 22]].map(([p, a, w]) => (
          <div key={p} className="row ask"><i style={{ width: `${w}%` }} /><b>{p}</b><span>{a}</span></div>
        ))}
        <div className="mid">2.98</div>
        {[['2.95', '1.2K', 60, false], ['2.80', '2.0K', 100, true], ['2.60', '140', 18, false]].map(([p, a, w, c]) => (
          <div key={p} className={`row bid ${c ? 'city' : ''}`}><i style={{ width: `${w}%` }} /><b>{p}</b><span>{a}</span>{c && <em>{T.i_city}</em>}</div>
        ))}
      </div>
    );
    default: return (
      <div className="ei-up">
        <img src={`${SP}/city/chips_factory/stage1.webp`} alt="" className="ei-b sm dim" />
        <span className="ei-arrow">→</span>
        <img src={`${SP}/city/chips_factory/stage3.webp`} alt="" className="ei-b" />
        <div className="ei-chips"><span className="ei-chip cyan">{T.i_lvl}</span><span className="ei-chip green">↗ {T.i_main}</span></div>
      </div>
    );
  }
}

export default function EarnIntro({ lang, onClose }) {
  const T = useUiText('earn', lang, L);
  const navigate = useNavigate();
  const [n, setN] = useState(1);
  const touch = useRef(null);
  const close = useCallback((to) => { onClose(); if (to) navigate(to); }, [onClose, navigate]);
  const go = useCallback((k) => setN((v) => Math.min(N, Math.max(1, v + k))), []);

  useEffect(() => {
    const key = (e) => {
      if (e.key === 'ArrowRight') go(1);
      else if (e.key === 'ArrowLeft') go(-1);
      else if (e.key === 'Escape') close();
    };
    window.addEventListener('keydown', key);
    return () => window.removeEventListener('keydown', key);
  }, [go, close]);
  // the pictures of all steps load once, so a step never opens empty
  useEffect(() => {
    ['bio_farm/stage1', 'quartz_mine/stage3', 'chips_factory/stage1', 'chips_factory/stage3']
      .forEach((p) => { const i = new Image(); i.src = `${SP}/city/${p}.webp`; });
  }, []);

  const last = n === N;
  return (
    <div className="ei-root" data-testid="earn-intro">
      <div className="ei-bg" onClick={() => close()} />
      <div className="ei-card" role="dialog" aria-modal="true" aria-label={T.head}
        onTouchStart={(e) => { touch.current = e.touches[0].clientX; }}
        onTouchEnd={(e) => {
          if (touch.current == null) return;
          const dx = e.changedTouches[0].clientX - touch.current;
          touch.current = null;
          if (Math.abs(dx) > 50) go(dx < 0 ? 1 : -1);
        }}>
        <div className="ei-top">
          <span>{T.head}</span>
          <button type="button" onClick={() => close()} aria-label={T.close} data-testid="earn-close">✕</button>
        </div>
        <div className={`ei-stage s${n}`} key={n}>
          <span className="ei-num" aria-hidden="true">{n}</span>
          <Art n={n} T={T} />
        </div>
        <div className="ei-body" key={`b${n}`}>
          <div className="ei-step">{f(T.step, { n, t: N })}</div>
          <h2 className="ei-title" data-testid="earn-title">{T[`t${n}`]}</h2>
          <p className="ei-text">{T[`x${n}`]}</p>
          {CTA[n] && (
            <button type="button" className="ei-cta" onClick={() => close(CTA[n])} data-testid={`earn-cta-${n}`}>{T[`c${n}`]}</button>
          )}
        </div>
        <div className="ei-foot">
          <div className="ei-dots" role="tablist">
            {Array.from({ length: N }).map((_, i) => (
              <button type="button" key={i} role="tab" aria-selected={i + 1 === n} aria-label={f(T.step, { n: i + 1, t: N })}
                className={i + 1 === n ? 'on' : i + 1 < n ? 'done' : ''} onClick={() => setN(i + 1)} />
            ))}
          </div>
          <div className="ei-btns">
            {n > 1 ? <button type="button" className="ei-btn ghost" onClick={() => go(-1)} data-testid="earn-back">{T.back}</button>
              : <button type="button" className="ei-btn ghost" onClick={() => close()} data-testid="earn-skip">{T.skip}</button>}
            <button type="button" className="ei-btn" onClick={() => (last ? close() : go(1))} data-testid="earn-next">{last ? T.start : T.next}</button>
          </div>
        </div>
      </div>
    </div>
  );
}
