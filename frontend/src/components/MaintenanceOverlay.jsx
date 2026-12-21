import { useState, useEffect, useRef } from 'react';
import axios from 'axios';
import api from '@/lib/api';
import { motion, AnimatePresence } from 'framer-motion';
import { Wrench, Clock } from 'lucide-react';
import { ADMIN_PATH } from '@/lib/adminPath';
import { runAfterFirstInteraction } from '@/lib/firstGesture';
import { useLanguage } from '@/context/LanguageContext';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
const API = `${BACKEND_URL}/api`;

// The default title returned by the backend when the admin has NOT set a custom
// message. When we detect this value we render the localized title instead of
// the raw string, so the whole maintenance screen follows the user's language.
const DEFAULT_MAINTENANCE_MESSAGE = 'Технические работы';

// Full translations of the maintenance screen for every language the project
// supports (must match SUPPORTED in context/LanguageContext.js).
const MAINT_I18N = {
  en: { title: 'Under Maintenance', subtitle: "We're improving GRAM City for you. Please check back later.", badge: 'Work in progress', footer: 'Back soon!' },
  ru: { title: 'Технические работы', subtitle: 'Мы улучшаем GRAM City для вас. Пожалуйста, вернитесь позже.', badge: 'Проводим работы', footer: 'Скоро вернёмся!' },
  es: { title: 'En mantenimiento', subtitle: 'Estamos mejorando GRAM City para ti. Por favor, vuelve más tarde.', badge: 'Trabajos en curso', footer: '¡Volvemos pronto!' },
  zh: { title: '系统维护中', subtitle: '我们正在为您改进 GRAM City。请稍后再来。', badge: '维护进行中', footer: '马上回来！' },
  fr: { title: 'En maintenance', subtitle: 'Nous améliorons GRAM City pour vous. Veuillez revenir plus tard.', badge: 'Travaux en cours', footer: 'De retour bientôt !' },
  de: { title: 'Wartungsarbeiten', subtitle: 'Wir verbessern GRAM City für dich. Bitte schau später wieder vorbei.', badge: 'Arbeiten laufen', footer: 'Bald zurück!' },
  ja: { title: 'メンテナンス中', subtitle: 'GRAM City をより良くするため作業中です。しばらくしてからまたお越しください。', badge: '作業中', footer: 'まもなく再開します！' },
  ko: { title: '점검 중', subtitle: '여러분을 위해 GRAM City를 개선하고 있습니다. 잠시 후 다시 방문해 주세요.', badge: '작업 진행 중', footer: '곧 돌아올게요!' },
  id: { title: 'Sedang Pemeliharaan', subtitle: 'Kami sedang meningkatkan GRAM City untuk Anda. Silakan kembali lagi nanti.', badge: 'Sedang dikerjakan', footer: 'Segera kembali!' },
};

// The server is being updated: our nginx answers /api with 503 {"detail":"server_updating"} while the backend restarts
// (frontend/nginx.conf), a proxy in front gives 502 / 504, Cloudflare 520–530 when the origin is down. A plain network
// failure (no answer at all) is the player's connection — never shown as maintenance.
const isServerUpdating = async (res) => {
  if (res.status === 502 || res.status === 504 || (res.status >= 520 && res.status <= 530)) return true;
  if (res.status !== 503) return false;
  try { return (await res.json())?.detail === 'server_updating'; } catch (_) { return false; }
};

/**
 * Whether the works screen covers the game. Never for an admin: the app's own signed-in user says so, or the
 * overlay's own check made with the token the app holds now. Until one of them is known the screen waits, so an
 * admin never sees it flash. A server update covers everybody (nothing works then).
 */
export function maintenanceVisible({ maintenance, authenticated, appUser, adminChecked, checkedToken, token,
  onAdminPage, updating }) {
  if (updating) return true;
  if (!maintenance || !authenticated || onAdminPage) return false;
  const known = appUser?.is_admin !== undefined || (!!token && checkedToken === token);
  const admin = appUser?.is_admin === true || adminChecked === true;
  return known && !admin;
}

export default function MaintenanceOverlay({ user = null }) {
  const { language } = useLanguage();
  const tr = MAINT_I18N[language] || MAINT_I18N.en;
  const [isMaintenanceMode, setIsMaintenanceMode] = useState(false);
  const [message, setMessage] = useState(DEFAULT_MAINTENANCE_MESSAGE);
  const [isAdmin, setIsAdmin] = useState(false);
  // the token the admin check was last made with: the screen waits for it, so an admin never sees it flash
  const [checkedToken, setCheckedToken] = useState(null);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [updating, setUpdating] = useState(false);       // the server is being updated right now
  const wasUpdating = useRef(false);

  // Admin can set a custom message; when they haven't (still the default), we
  // show the localized title so the screen matches the user's account language.
  const displayTitle = (updating || !message || message === DEFAULT_MAINTENANCE_MESSAGE) ? tr.title : message;

  useEffect(() => {
    let interval = null;
    // Defer ALL network to the first interaction (immediate inside Telegram) so
    // the cold start stays completely silent for a plain-browser guest/scanner.
    runAfterFirstInteraction(() => {
      const token = localStorage.getItem('token') || localStorage.getItem('ton_city_token');
      if (token) {
        setIsAuthenticated(true);
        checkAdminStatus(token);
      }
      checkMaintenanceStatus();
      interval = setInterval(checkMaintenanceStatus, 30000);
    });

    // Listen for login events
    const handleStorageChange = (e) => {
      if (e.key === 'token') {
        const newToken = e.newValue;
        if (newToken) {
          setIsAuthenticated(true);
          checkAdminStatus(newToken);
        } else {
          setIsAuthenticated(false);
          setIsAdmin(false);
        }
      }
    };
    
    window.addEventListener('storage', handleStorageChange);
    
    // Custom event for same-tab login detection
    const handleAuthEvent = () => {
      const t = localStorage.getItem('token');
      if (t) {
        setIsAuthenticated(true);
        checkAdminStatus(t);
      }
    };
    
    window.addEventListener('ton-city-auth', handleAuthEvent);
    
    return () => {
      if (interval) clearInterval(interval);
      window.removeEventListener('storage', handleStorageChange);
      window.removeEventListener('ton-city-auth', handleAuthEvent);
    };
  }, []);

  const currentToken = () => localStorage.getItem('token') || localStorage.getItem('ton_city_token');

  const checkAdminStatus = async (token) => {
    try {
      if (!token) return;
      
      const response = await fetch(`${API}/auth/me`, {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      if (response.ok) {
        const data = await response.json();
        setIsAdmin(data.is_admin === true);
      }
    } catch (error) {
      // Silent fail
    } finally {
      setCheckedToken(token);
    }
  };

  const checkMaintenanceStatus = async () => {
    try {
      const response = await fetch(`${API}/maintenance-status`, { cache: 'no-store' });
      if (response.ok) {
        const data = await response.json();
        setIsMaintenanceMode(data.enabled === true);
        // works are on: check the admin with the token the app holds NOW (Telegram signs in again on every start
        // and a stale saved token answers 401 — then the admin was taken for a player)
        const t = currentToken();
        if (data.enabled === true && t) {
          setIsAuthenticated(true);
          if (t !== checkedToken) checkAdminStatus(t);
        }
        if (data.message) {
          setMessage(data.message);
        }
        if (wasUpdating.current) {
          // the update is over: reload so the player gets the new version (old page chunks may be gone)
          wasUpdating.current = false;
          if (data.enabled !== true) window.location.reload();
          setUpdating(false);
        }
      } else if (await isServerUpdating(response)) {
        wasUpdating.current = true;
        setUpdating(true);
      }
    } catch (error) {
      console.error('Failed to check maintenance status:', error);
    }
  };

  // any game request that meets «the server is being updated» shows the screen at once (not after the 30 s poll)
  useEffect(() => {
    const onError = (error) => {
      const st = error?.response?.status;
      if (!wasUpdating.current && (st === 502 || st === 504 || (st >= 520 && st <= 530)
          || (st === 503 && error?.response?.data?.detail === 'server_updating'))) {
        checkMaintenanceStatus();
      }
      return Promise.reject(error);
    };
    // both clients of the game: plain axios and the shared instance of @/lib/api
    const ids = [axios, api].map((c) => [c, c.interceptors.response.use(undefined, onError)]);
    return () => ids.forEach(([c, id]) => c.interceptors.response.eject(id));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // while the server is being updated: look every 5 s, so the game comes back as soon as it can
  useEffect(() => {
    if (!updating) return undefined;
    const i = setInterval(checkMaintenanceStatus, 5000);
    return () => clearInterval(i);
  }, [updating]); // eslint-disable-line react-hooks/exhaustive-deps

  // Show if: maintenance is on AND user is authenticated (tried to login) AND user is NOT admin;
  // or the server is being updated (nothing works then — for everybody, admins too).
  const isOnAdminPage = typeof window !== 'undefined' && window.location.pathname === ADMIN_PATH;
  const shouldShow = maintenanceVisible({
    maintenance: isMaintenanceMode, authenticated: isAuthenticated, appUser: user, adminChecked: isAdmin,
    checkedToken, token: currentToken(), onAdminPage: isOnAdminPage, updating,
  });

  return (
    <AnimatePresence>
      {shouldShow && (
        <motion.div
          data-testid="maintenance-overlay"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          // above every window of the game (guide 2147483000, «Как заработать» 2147483100, rally modal…): during works nothing may cover it
          className="fixed inset-0 z-[2147483600] bg-void/98 backdrop-blur-xl flex items-center justify-center"
        >
          {/* Background Grid Effect */}
          <div className="absolute inset-0 opacity-5 pointer-events-none">
            <div 
              className="absolute inset-0"
              style={{
                backgroundImage: `linear-gradient(rgba(255, 165, 0, 0.1) 1px, transparent 1px), linear-gradient(90deg, rgba(255, 165, 0, 0.1) 1px, transparent 1px)`,
                backgroundSize: '40px 40px',
              }}
            />
          </div>

          {/* Content */}
          <motion.div
            initial={{ y: 20, opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            transition={{ delay: 0.2 }}
            className="relative text-center px-8 max-w-md"
          >
            {/* Icon */}
            <motion.div
              animate={{ 
                rotate: [0, 10, -10, 0],
                scale: [1, 1.05, 1]
              }}
              transition={{ 
                duration: 2,
                repeat: Infinity,
                ease: "easeInOut"
              }}
              className="w-32 h-32 mx-auto mb-8 rounded-full bg-gradient-to-br from-orange-500/20 to-yellow-500/20 border-2 border-orange-500/30 flex items-center justify-center"
            >
              <Wrench className="w-16 h-16 text-orange-400" />
            </motion.div>

            {/* Title */}
            <h1 className="font-unbounded text-3xl sm:text-4xl font-bold text-white mb-4 uppercase tracking-tight">
              {displayTitle}
            </h1>

            {/* Subtitle */}
            <p className="text-text-muted text-lg mb-8">
              {tr.subtitle}
            </p>

            {/* Status Indicator */}
            <div className="flex items-center justify-center gap-3 bg-orange-500/10 border border-orange-500/20 rounded-xl px-6 py-3">
              <motion.div
                animate={{ scale: [1, 1.2, 1] }}
                transition={{ duration: 1.5, repeat: Infinity }}
                className="w-3 h-3 rounded-full bg-orange-500"
              />
              <span className="text-orange-400 font-semibold uppercase tracking-wider text-sm">
                {tr.badge}
              </span>
            </div>

            {/* Animated Dots */}
            <div className="flex justify-center gap-2 mt-8">
              {[0, 1, 2].map((i) => (
                <motion.div
                  key={i}
                  animate={{ 
                    y: [0, -10, 0],
                    opacity: [0.3, 1, 0.3]
                  }}
                  transition={{
                    duration: 1,
                    repeat: Infinity,
                    delay: i * 0.2
                  }}
                  className="w-3 h-3 rounded-full bg-orange-500/50"
                />
              ))}
            </div>

            {/* Footer */}
            <div className="mt-12 pt-6 border-t border-white/10">
              <div className="flex items-center justify-center gap-2 text-text-muted text-sm">
                <Clock className="w-4 h-4" />
                <span>{tr.footer}</span>
              </div>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
