"""Turn a building picture into a city-map sprite (same pipeline as tools/art/process_owner_art.py):
dark opaque background cut by silhouette (glow kept, watermark dropped) — or a transparent PNG
taken as is — then the foundation is found and placed on the same anchor as all sprites."""
import io
from typing import Dict, Tuple

import numpy as np
from PIL import Image

CANVAS = {1: (400, 500), 2: (512, 640), 3: (640, 800),     # bigger than before: crisp on high-DPI phones
          'park1': (512, 512), 'park2': (1024, 1024)}            # park pictures 1x1 / 2x2 (square, like parks/manifest.json)
WIDE = {'chips_factory', 'ai_lab', 'nft_studio', 'logistics_hub', 'cyber_cafe', 'vr_club', 'repair_shop'}


T_LOW, T_HIGH = 26, 70                    # background distance: below — background, above — picture


def _border_bg(a) -> np.ndarray:
    """The background colour: the median of the picture's border."""
    return np.median(np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]]).astype(np.float32), axis=0)


def _ramp(dist, t_low=T_LOW, t_high=T_HIGH):
    return np.clip((dist - t_low) / (t_high - t_low), 0, 1)


def _unmatte(px, bg, k):
    """The colour of a half-transparent pixel without the background mixed into it."""
    return np.clip((px - bg * (1 - k)) / np.maximum(k, 0.15), 0, 255)


def _is_transparent(alpha) -> bool:
    """A picture with its own transparent background: taken as is."""
    return (alpha < 16).mean() > 0.05


def _webp(img: Image.Image, **opts) -> bytes:
    buf = io.BytesIO(); img.save(buf, 'WEBP', **opts)
    return buf.getvalue()


def cutout(im: Image.Image, t_low=T_LOW, t_high=T_HIGH, band=4, close=7) -> Image.Image:
    from scipy import ndimage as ndi
    a = np.asarray(im.convert('RGB')).astype(np.float32)
    H, W, _ = a.shape
    bg = _border_bg(a)
    dist = np.abs(a - bg).max(axis=2)
    lum = a.mean(axis=2)
    cand = (dist < t_low) & (lum < 40)
    lab, _n = ndi.label(cand)
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    bgmask = np.isin(lab, edge[edge > 0])
    st = ndi.generate_binary_structure(2, 1)
    sil = ndi.binary_fill_holes(ndi.binary_closing(~bgmask, structure=st, iterations=close))
    sil &= ~ndi.binary_erosion(bgmask, iterations=close + 2)
    sil = ndi.binary_fill_holes(sil)
    alpha = np.zeros((H, W), np.float32); alpha[sil] = 1
    ring = ndi.binary_dilation(sil, iterations=band) & ~sil
    alpha[ring] = _ramp(dist, t_low, t_high)[ring]
    solid = alpha > 0.35
    lab2, n2 = ndi.label(ndi.binary_dilation(solid, iterations=6))
    if n2 > 1:
        keep = 1 + int(np.argmax(ndi.sum(solid, lab2, range(1, n2 + 1))))
        alpha[lab2 != keep] = 0
    rgb = a.copy(); f = (alpha > 0) & (alpha < 1); k = alpha[f][:, None]
    rgb[f] = _unmatte(a[f], bg, k)
    return Image.fromarray(np.dstack([rgb, alpha * 255]).astype(np.uint8), 'RGBA')


def _foundation(alpha):
    m = alpha > 128; rows = m.sum(axis=1); ys = np.where(rows > 0)[0]
    top, maxw = ys[0], rows.max()
    bottom = ys[rows[ys] > maxw * 0.22][-1]
    lower = m[int(bottom - (bottom - top) * 0.45):bottom + 1]
    cols = np.where(lower.any(axis=0))[0]
    return top, bottom, cols[0], cols[-1]


def _layout(alpha, tier: int, wide: bool) -> Tuple[float, int, int, Dict]:
    """Scale and position that put the foundation on the anchor, plus the placement meta."""
    W, H = CANVAS.get(tier, CANVAS[1])
    top, bottom, left, right = _foundation(alpha)
    fw = right - left
    s = (W * 0.86) / max(1, fw)
    bottom_y = H * 0.9
    if (bottom - top) * s > bottom_y - 4:
        s = (bottom_y - 4) / (bottom - top)
    x = round(W / 2 - (left + right) / 2 * s); y = round(bottom_y - bottom * s)
    fwp = fw * s
    return s, x, y, {'size': [W, H], 'footprint_width': round(fwp / W, 4), 'anchor': [0.5, round((bottom_y - fwp / 4) / H, 4)],
                     'top': round(max(0, (y + top * s)) / H, 4), 'long_axis': 'y' if wide else None}


def _put(rgba: Image.Image, size, s: float, x: int, y: int) -> Image.Image:
    img = rgba.resize((max(1, round(rgba.width * s)), max(1, round(rgba.height * s))), Image.LANCZOS)
    canvas = Image.new('RGBA', tuple(size), (0, 0, 0, 0)); canvas.alpha_composite(img, (x, y))
    return canvas


def place(rgba: Image.Image, tier: int, wide: bool) -> Tuple[Image.Image, Dict]:
    s, x, y, meta = _layout(np.asarray(rgba)[..., 3], tier, wide)
    return _put(rgba, meta['size'], s, x, y), meta


def make_sprite(raw: bytes, tier: int, sprite_type: str, mirror: bool = False) -> Tuple[bytes, Dict]:
    im = Image.open(io.BytesIO(raw))
    im.load()
    rgba = im.convert('RGBA')
    cut = rgba if _is_transparent(np.asarray(rgba)[..., 3]) else cutout(im)
    if mirror:
        cut = cut.transpose(Image.FLIP_LEFT_RIGHT)
    img, meta = place(cut, tier, sprite_type in WIDE)
    if mirror and meta['long_axis']:
        meta['long_axis'] = 'x'
    return _webp(img, quality=90, method=6), meta


# ── animated pictures (GIF / animated WebP or PNG) ──────────────────────────────────────────────────────────
# The map is a canvas, and a canvas draws only the first frame of an animated image. So an animation is stored
# as a still (the first frame, used everywhere a picture is shown) plus a sheet of frames the map plays itself.
# The sheet is made as small as the animation allows: frames resampled to at most ANIM_FPS and ANIM_MAX_FRAMES,
# repeated frames merged, every frame cut to the box the animation really moves in, the whole sheet within
# ANIM_SHEET_PIXELS (its decoded size on a phone) and ANIM_SHEET_SIDE, lossy WebP with alpha.
ANIM_MAX_FRAMES = 48
ANIM_FPS = 14
ANIM_MAX_SOURCE_FRAMES = 1000
ANIM_SHEET_PIXELS = 3_000_000          # ≈ 12 MB once decoded
ANIM_SHEET_SIDE = 4096                 # the largest texture every phone accepts
ANIM_MAX_SOURCE_PIXELS = 25_000_000    # one frame of the source (bigger pictures are refused before decoding)
ANIM_WORK_SIDE = 1.25                  # frames are worked on at most this × the sprite canvas (memory stays small)
ANIM_FORMATS = {'GIF', 'WEBP', 'PNG'}  # a multi-picture JPEG from a phone (MPO) is a still picture


def _plan(im: Image.Image):
    """Which source frames to keep and for how long: at most ANIM_MAX_FRAMES, at most ANIM_FPS per second,
    over the whole loop. Only durations are read here; frames are decoded later, just the kept ones."""
    durs = []
    for i in range(im.n_frames):
        im.seek(i)
        d = int(im.info.get('duration') or 0)
        durs.append(d if d > 10 else 100)                 # like browsers: 0–10 ms means 100 ms
    total = sum(durs)
    step = max(1000 / ANIM_FPS, total / ANIM_MAX_FRAMES)
    out, t, i, acc = [], 0.0, 0, 0
    while t < total and len(out) < ANIM_MAX_FRAMES:
        while acc + durs[i] <= t:
            acc += durs[i]; i += 1
        if out and out[-1][0] == i:
            out[-1][1] += step
        else:
            out.append([i, step])
        t += step
    return out


def _frames(im: Image.Image, plan, side: int):
    """The kept frames, each scaled down right after decoding so its longer side is at most `side`."""
    k = min(1.0, side / max(im.size))
    size = (max(1, round(im.width * k)), max(1, round(im.height * k)))
    out = []
    for i, d in plan:                                     # ascending: a GIF is decoded once, front to back
        im.seek(i)
        f = im.convert('RGBA')
        out.append((f if k == 1 else f.resize(size, Image.LANCZOS), d))
    return out


def _sample9(xs):
    """Up to 9 frames spread over the loop (enough for the still part's median)."""
    return xs[::max(1, len(xs) // 9)][:9]


def _cut_animation(frames):
    """Cut a dark background out of every frame cheaply. The still part of the picture (the per-pixel median of the
    frames) gets the full cutout once; in each frame only the pixels that differ from it are cut, by their
    distance from the background colour. Sparks, snow or lights that move stay in every frame alike."""
    arr = [np.asarray(f.convert('RGB')) for f, _ in frames]          # uint8; int16 only one frame at a time
    ref = np.median(np.stack(_sample9(arr)), axis=0).astype(np.int16)
    ref_cut = np.asarray(cutout(Image.fromarray(ref.astype(np.uint8), 'RGB')))      # uint8 RGBA
    solid = ref_cut[..., 3] >= 253                                                  # on the building
    bg = _border_bg(ref)
    # the zone where anything ever moves: there every frame is cut on its own (a light that is on in most frames
    # is a separate spot the full cutout would drop); elsewhere the frame is the still part, cut once
    from scipy import ndimage as ndi
    zone = np.zeros(ref.shape[:2], bool)
    for a in arr:
        zone |= np.abs(a.astype(np.int16) - ref).max(axis=2) > 12
    zone = ndi.binary_dilation(zone, iterations=2)
    out = []
    for j, (a, (_, d)) in enumerate(zip(arr, frames)):
        arr[j] = None                                                  # free the source frame as soon as it is cut
        rgba = ref_cut.copy()
        if zone.any():
            px = a[zone].astype(np.float32)
            k = np.where(solid[zone], 1.0, _ramp(np.abs(px - bg).max(axis=1)))    # on the building: stays solid
            rgba[zone] = np.concatenate([_unmatte(px, bg, k[:, None]), (k * 255)[:, None]], axis=1)
        out.append((Image.fromarray(rgba, 'RGBA'), d))
    return out, ref_cut[..., 3].copy()


def _same(a: np.ndarray, b: np.ndarray) -> bool:
    """Frames (int16 RGBA arrays) a viewer can't tell apart: fewer than 8 pixels changed visibly."""
    return int((np.abs(a - b).max(axis=2) > 24).sum()) < 8


def make_sprite_any(raw: bytes, tier: int, sprite_type: str):
    """(still WebP, sheet WebP or None, meta). A still picture: as make_sprite. An animation: the first frame as
    the still, and meta['anim'] = {n, cols, fw, fh, box, dur} for the sheet (the caller adds its url)."""
    im = Image.open(io.BytesIO(raw))
    if not (im.format in ANIM_FORMATS and getattr(im, 'is_animated', False) and getattr(im, 'n_frames', 1) > 1):
        still, meta = make_sprite(raw, tier, sprite_type)
        return still, None, meta
    if im.n_frames > ANIM_MAX_SOURCE_FRAMES:
        raise ValueError(f'too many frames ({im.n_frames}, at most {ANIM_MAX_SOURCE_FRAMES})')
    if im.width * im.height > ANIM_MAX_SOURCE_PIXELS:
        raise ValueError(f'the picture is too large ({im.width}×{im.height})')
    frames = _frames(im, _plan(im), round(max(CANVAS.get(tier, CANVAS[1])) * ANIM_WORK_SIDE))
    if _is_transparent(np.asarray(frames[0][0])[..., 3]):
        cut, still_a = frames, None
    else:
        cut, still_a = _cut_animation(frames)
    del frames
    alphas = [np.asarray(f)[..., 3] for f, _ in cut]
    if still_a is None:
        still_a = np.median(np.stack(_sample9(alphas)), axis=0).astype(np.uint8)
    # the foundation is found on the part that stays still: sparks or snow flying around don't move the building
    if (still_a > 128).sum() < 0.2 * max(1, max((a > 128).sum() for a in alphas)):
        still_a = np.max(np.stack(alphas), axis=0)                    # everything moves: all of it
    del alphas
    s, x, y, meta = _layout(still_a, tier, sprite_type in WIDE)

    merged = []                                           # [frame, int16 array, ms]; a frame that looks like
    for j, (f, d) in enumerate(cut):                      # the one before just makes it last longer
        cut[j] = None                                     # free the cut frame once it is placed
        img = _put(f, meta['size'], s, x, y); arr = np.asarray(img, np.int16)
        if merged and _same(merged[-1][1], arr):
            merged[-1][2] += d
        else:
            merged.append([img, arr, d])
    if len(merged) > 1 and _same(merged[-1][1], merged[0][1]):   # the loop ends as it starts
        merged[0][2] += merged.pop()[2]
    still = _webp(merged[0][0], quality=90, method=6)
    if len(merged) == 1:
        return still, None, meta

    W, H = meta['size']
    union = np.zeros((H, W), bool)
    for _, arr, _ in merged:
        union |= arr[..., 3] > 0
    ys, xs = np.where(union)
    box = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    bw, bh = box[2] - box[0], box[3] - box[1]
    n = len(merged)
    k = min(1.0, (ANIM_SHEET_PIXELS / (n * bw * bh)) ** 0.5)
    while True:
        fw, fh = max(1, round(bw * k)), max(1, round(bh * k))
        cols = max(1, min(n, ANIM_SHEET_SIDE // fw)); rows = -(-n // cols)
        if rows * fh <= ANIM_SHEET_SIDE:
            break
        k *= 0.9
    sheet = Image.new('RGBA', (cols * fw, rows * fh), (0, 0, 0, 0))
    for i, (f, _, _) in enumerate(merged):
        sheet.paste(f.crop(box).resize((fw, fh), Image.LANCZOS), ((i % cols) * fw, (i // cols) * fh))
    sheet_webp = _webp(sheet, quality=80, alpha_quality=90, method=4)
    meta['anim'] = {'n': n, 'cols': cols, 'fw': fw, 'fh': fh,
                    'box': [round(box[0] / W, 5), round(box[1] / H, 5), round(bw / W, 5), round(bh / H, 5)],
                    'dur': [int(round(d)) for _, _, d in merged]}
    return still, sheet_webp, meta
