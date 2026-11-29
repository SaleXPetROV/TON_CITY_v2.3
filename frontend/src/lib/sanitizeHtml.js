/**
 * Allow-list HTML sanitizer for text that is shown with dangerouslySetInnerHTML.
 *
 * The HTML is parsed into an INERT document (DOMParser: scripts don't run, images don't load), then rebuilt keeping
 * only the allowed tags; every attribute is dropped except a safe link href (http/https/tg) and, for rich pages,
 * an image src (https, data:image or an uploaded picture /api/media/…) and a text colour (font color / style color). Unknown tags are unwrapped (their text stays), dangerous ones are removed
 * with their content. A regex "remove <script> and on…=" filter is not enough — this replaces it.
 *
 *   sanitizeHtml(text)                     — notifications (Telegram-like formatting, \n → <br>)
 *   sanitizeHtml(html, { rich: true })     — admin-written pages (rules): + headings, paragraphs, lists, images
 */
const BASIC = ['B', 'STRONG', 'I', 'EM', 'U', 'INS', 'S', 'STRIKE', 'DEL', 'CODE', 'PRE', 'BR', 'A', 'BLOCKQUOTE', 'SPAN', 'TG-SPOILER'];
const RICH = ['P', 'DIV', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'UL', 'OL', 'LI', 'HR', 'IMG', 'SMALL', 'SUB', 'SUP', 'MARK', 'FONT'];
const DROP = new Set(['SCRIPT', 'STYLE', 'IFRAME', 'FRAME', 'FRAMESET', 'OBJECT', 'EMBED', 'TEMPLATE', 'NOSCRIPT',
  'SVG', 'MATH', 'LINK', 'META', 'BASE', 'FORM', 'INPUT', 'BUTTON', 'TEXTAREA', 'SELECT', 'OPTION', 'VIDEO', 'AUDIO',
  'SOURCE', 'TRACK', 'CANVAS', 'APPLET', 'PORTAL', 'XML']);

// a colour the editor writes (execCommand foreColor): #hex, rgb()/rgba(), or a colour name — nothing else
const COLOR = /^(#[0-9a-f]{3,8}|rgba?\(\s*[\d.]+%?\s*,\s*[\d.]+%?\s*,\s*[\d.]+%?\s*(,\s*[\d.]+\s*)?\)|[a-z]{3,20})$/i;
const styleColor = (style) => {
  const m = /(?:^|;)\s*color\s*:\s*([^;]+)/i.exec(style || '');
  const c = m ? m[1].trim() : '';
  return COLOR.test(c) ? c : '';
};

const escapeText = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

export function sanitizeHtml(raw, { rich = false, newlines = !rich } = {}) {
  if (raw === null || raw === undefined || raw === '') return '';
  let text = String(raw);
  if (newlines) text = text.replace(/\r\n|\r|\n/g, '<br>');
  if (typeof window === 'undefined' || typeof window.DOMParser === 'undefined') return escapeText(raw);
  let root;
  try {
    // the body itself is the root: a stray </div> in the text must not cut the rest off
    root = new window.DOMParser().parseFromString(text, 'text/html').body;
  } catch (_) {
    return escapeText(raw);
  }
  if (!root) return '';
  const allowed = new Set(rich ? [...BASIC, ...RICH] : BASIC);

  const clean = (node) => {
    Array.from(node.childNodes).forEach((child) => {
      if (child.nodeType === 3) return;                                   // text
      if (child.nodeType !== 1) { child.remove(); return; }               // comments etc.
      const tag = String(child.tagName || '').toUpperCase();
      if (DROP.has(tag)) { child.remove(); return; }
      clean(child);
      if (!allowed.has(tag)) { child.replaceWith(...Array.from(child.childNodes)); return; }
      const color = rich ? (tag === 'FONT' ? (COLOR.test((child.getAttribute('color') || '').trim()) ? child.getAttribute('color').trim() : '') : styleColor(child.getAttribute('style'))) : '';
      Array.from(child.attributes).forEach((a) => {
        const keep = (tag === 'A' && a.name === 'href') || (tag === 'IMG' && (a.name === 'src' || a.name === 'alt'));
        if (!keep) child.removeAttribute(a.name);
      });
      if (color) child.setAttribute('style', `color: ${color}`);
      if (tag === 'A') {
        const href = (child.getAttribute('href') || '').trim();
        if (/^(https?:|tg:)/i.test(href)) {
          child.setAttribute('target', '_blank');
          child.setAttribute('rel', 'noopener noreferrer nofollow');
        } else {
          child.removeAttribute('href');
        }
      }
      if (tag === 'IMG') {
        const src = (child.getAttribute('src') || '').trim();
        // https, an inline picture, or a picture uploaded to this site (RichTextEditor stores /api/media/announcements/…)
        if (!/^(https:\/\/|data:image\/(png|jpe?g|gif|webp);|\/api\/media\/[\w./-]+$)/i.test(src) || src.includes('..')) child.remove();
      }
    });
  };
  clean(root);
  return root.innerHTML;
}

export default sanitizeHtml;
