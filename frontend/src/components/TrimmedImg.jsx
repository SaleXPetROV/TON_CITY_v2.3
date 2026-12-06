/**
 * A sprite without its empty transparent margins. City sprites are drawn on a large canvas (the building stands
 * on the lot's anchor, the space above is empty), so as a picture in a card or a modal they look small and sit
 * low. The visible box (alpha > 16) is measured once per image on a small canvas and the picture is shown
 * cropped to it, fitted into the given box (`className` sets its size). If the image can't be read (another
 * origin without CORS), it is shown as is, with object-contain.
 */
import { useEffect, useRef, useState } from 'react';

const boxes = new Map();          // src → {x, y, w, h (fractions of the image), ar (width / height)} or null
const pending = new Map();        // src → the measuring in flight (cards with one picture share it)

function measure(src) {
  return new Promise((resolve) => {
    const im = new Image();
    im.crossOrigin = 'anonymous';
    im.onload = () => {
      let box = null;
      try {
        const k = Math.min(1, 256 / Math.max(im.naturalWidth, im.naturalHeight));
        const w = Math.max(1, Math.round(im.naturalWidth * k));
        const h = Math.max(1, Math.round(im.naturalHeight * k));
        const c = document.createElement('canvas');
        c.width = w; c.height = h;
        const ctx = c.getContext('2d', { willReadFrequently: true });
        ctx.drawImage(im, 0, 0, w, h);
        const d = ctx.getImageData(0, 0, w, h).data;
        let x0 = w; let y0 = h; let x1 = -1; let y1 = -1;
        for (let y = 0; y < h; y += 1) {
          for (let x = 0; x < w; x += 1) {
            if (d[(y * w + x) * 4 + 3] > 16) {
              if (x < x0) x0 = x; if (x > x1) x1 = x;
              if (y < y0) y0 = y; if (y > y1) y1 = y;
            }
          }
        }
        if (x1 >= x0 && y1 >= y0) {
          const bw = (x1 - x0 + 1) / w; const bh = (y1 - y0 + 1) / h;
          box = { x: x0 / w, y: y0 / h, w: bw, h: bh, ar: (bw * im.naturalWidth) / (bh * im.naturalHeight) };
        }
      } catch (_) { /* a tainted canvas: show the picture as is */ }
      resolve(box);
    };
    im.onerror = () => resolve(undefined);
    im.src = src;
  });
}

export default function TrimmedImg({ src, alt = '', className = '', loading, ...rest }) {
  const [state, setState] = useState(() => ({ src, box: boxes.get(src) }));
  const [size, setSize] = useState(null);                 // the outer box, to fit the picture by its own ratio
  const outer = useRef(null);
  useEffect(() => {
    if (!src) return undefined;
    if (boxes.has(src)) {
      setState((st) => (st.src === src && st.box === boxes.get(src) ? st : { src, box: boxes.get(src) }));
      return undefined;
    }
    let live = true;
    if (!pending.has(src)) {
      pending.set(src, measure(src).then((b) => {
        pending.delete(src);
        if (b !== undefined) boxes.set(src, b);            // a failed load is not remembered: tried again next time
        return b;
      }));
    }
    pending.get(src).then((b) => { if (live) setState({ src, box: b || null }); });
    return () => { live = false; };
  }, [src]);
  useEffect(() => {
    const el = outer.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    return () => ro.disconnect();
  }, [state.box]);

  if (!src) return null;
  const box = state.src === src ? state.box : null;       // never crop a new picture with the old one's box
  if (!box) return <img src={src} alt={alt} loading={loading} className={`object-contain ${className}`} {...rest} />;
  let w = '100%'; let h = 'auto';
  if (size && size.w && size.h) {                          // the largest box of the picture's ratio that fits
    const fitW = Math.min(size.w, size.h * box.ar);
    w = `${fitW}px`; h = `${fitW / box.ar}px`;
  }
  return (
    <span ref={outer} className={`inline-flex items-center justify-center ${className}`} {...rest}>
      <span className="relative block overflow-hidden shrink-0" style={{ width: w, height: h, aspectRatio: box.ar }}>
        <img src={src} alt={alt} loading={loading} draggable={false} className="absolute max-w-none select-none"
          style={{ width: `${100 / box.w}%`, height: `${100 / box.h}%`, left: `${(-box.x / box.w) * 100}%`, top: `${(-box.y / box.h) * 100}%` }} />
      </span>
    </span>
  );
}
