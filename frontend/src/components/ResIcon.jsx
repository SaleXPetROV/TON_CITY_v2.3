import React from 'react';
import { getResource, resourceImage } from '@/lib/resourceConfig';

/**
 * A resource's icon: its picture from the GRAM CITY icon set (/sprites/resources/<id>.webp), or the emoji when the
 * resource has no picture. Sized in `em`, so it takes the font size of the place it stands in (text-xl, text-3xl …).
 *   <ResIcon id="energy" />            — 1.25em, inline with text
 *   <ResIcon id={r.id} size="100%" />  — fills its box
 *   <ResIcon id="neuro_core" boost />  — the booster token (a gift unit `neuro_core_tutorial` gets it by itself)
 */
export default function ResIcon({ id, size = '1.25em', className = '', fallback, title, boost = false }) {
  const src = resourceImage(id, boost);
  if (!src) return <span className={className}>{fallback ?? (getResource(id)?.icon || '📦')}</span>;
  return (
    <img src={src} alt={title || ''} title={title} draggable={false} loading="lazy" decoding="async"
      className={`inline-block align-middle object-contain select-none shrink-0 ${className}`}
      style={{ width: size, height: size }} data-res-icon={id} />
  );
}

/** Booster item kinds that have a picture: /sprites/boosters/<kind>.webp (a glossy capsule per kind). */
export const BOOSTER_ITEM_KINDS = new Set(['auto_shift', 'warehouse_guard', 'repair_all', 'streak_shield', 'xp_x2']);

/** A booster item's icon (auto_shift, warehouse_guard, repair_all, streak_shield, xp_x2) or the emoji `fallback`. */
export function BoosterIcon({ kind, size = '1.25em', className = '', fallback = '🎁' }) {
  if (!BOOSTER_ITEM_KINDS.has(kind)) return <span className={className}>{fallback}</span>;
  return (
    <img src={`/sprites/boosters/${kind}.webp`} alt="" draggable={false} loading="lazy" decoding="async"
      className={`inline-block align-middle object-contain select-none shrink-0 ${className}`}
      style={{ width: size, height: size }} data-booster-icon={kind} />
  );
}
