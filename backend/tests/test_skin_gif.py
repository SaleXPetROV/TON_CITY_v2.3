"""Animated skins (GIF): a still first frame for every place a picture is shown, plus a small sheet of frames the
map plays itself (a canvas draws only the first frame of a GIF)."""
import io

from PIL import Image, ImageDraw

from core import sprite_art as sa


def _building(bg, i, size=(600, 700)):
    im = Image.new("RGBA", size, bg); d = ImageDraw.Draw(im)
    d.polygon([(300, 660), (570, 520), (300, 380), (30, 520)], fill=(70, 90, 120, 255))
    d.rectangle([170, 180, 430, 530], fill=(40, 160, 200, 255))
    d.ellipse([280, 100 + (i % 4) * 6, 320, 140 + (i % 4) * 6], fill=(255, 60, 60, 255) if i % 2 else (60, 255, 90, 255))
    return im


def _gif(frames, duration, transparent=False):
    buf = io.BytesIO()
    if transparent:
        frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=duration, loop=0, disposal=2, transparency=0)
    else:
        frames = [f.convert("RGB") for f in frames]
        frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=duration, loop=0)
    return buf.getvalue()


def test_gif_on_dark_background_gives_still_and_sheet():
    raw = _gif([_building((8, 10, 18, 255), i) for i in range(20)], 50)            # 20 fps, 1 s
    still, sheet, meta = sa.make_sprite_any(raw, 1, "helios")
    a = meta["anim"]
    assert Image.open(io.BytesIO(still)).size == (400, 500)                      # the still: like any building
    sh = Image.open(io.BytesIO(sheet))
    assert sh.format == "WEBP" and sh.size == (a["cols"] * a["fw"], -(-a["n"] // a["cols"]) * a["fh"])
    assert 2 <= a["n"] <= 1000 / 50 * sa.ANIM_FPS / 20 + 1                       # resampled to ≤ ANIM_FPS
    assert abs(sum(a["dur"]) - 1000) <= 80 and len(a["dur"]) == a["n"]
    assert 0 <= a["box"][0] and a["box"][0] + a["box"][2] <= 1.0001 and a["box"][1] + a["box"][3] <= 1.0001
    # the blinking light is kept whole (it is a separate spot a plain cutout drops): as many lit pixels as in the
    # same animation drawn on a transparent background, where nothing is cut
    clean, _, _ = sa.make_sprite_any(_gif([_building((0, 0, 0, 0), i) for i in range(20)], 50, transparent=True), 1, "helios")
    assert _lit(still) >= 0.85 * _lit(clean) > 50


def _lit(webp):
    """Pixels of the green light, solid."""
    import numpy as np
    a = np.asarray(Image.open(io.BytesIO(webp)).convert("RGBA")).astype(int)
    return int(((a[..., 1] > 200) & (a[..., 0] < 140) & (a[..., 3] > 200)).sum())


def test_transparent_gif_and_limits():
    raw = _gif([_building((0, 0, 0, 0), i) for i in range(200)], 40, transparent=True)   # 8 s at 25 fps
    still, sheet, meta = sa.make_sprite_any(raw, 1, "helios")
    a = meta["anim"]
    assert a["n"] <= sa.ANIM_MAX_FRAMES and abs(sum(a["dur"]) - 8000) <= 200
    sh = Image.open(io.BytesIO(sheet))
    assert sh.width <= sa.ANIM_SHEET_SIDE and sh.height <= sa.ANIM_SHEET_SIDE
    assert a["n"] * a["fw"] * a["fh"] <= sa.ANIM_SHEET_PIXELS * 1.01


def test_still_pictures_and_gifs_that_do_not_move_have_no_sheet():
    buf = io.BytesIO(); _building((8, 10, 18, 255), 0).convert("RGB").save(buf, "PNG")
    still, sheet, meta = sa.make_sprite_any(buf.getvalue(), 1, "helios")
    assert sheet is None and "anim" not in meta and meta["size"] == [400, 500]
    f = _building((8, 10, 18, 255), 0)
    still, sheet, meta = sa.make_sprite_any(_gif([f, f.copy(), f.copy()], 100), 1, "helios")
    assert sheet is None and "anim" not in meta


def test_too_many_frames_is_refused():
    f = Image.new("RGB", (8, 8)); frames = [Image.new("RGB", (8, 8), (i % 250, 0, 0)) for i in range(sa.ANIM_MAX_SOURCE_FRAMES + 1)]
    buf = io.BytesIO(); f.save(buf, "GIF", save_all=True, append_images=frames, duration=40)
    try:
        sa.make_sprite_any(buf.getvalue(), 1, "helios")
    except ValueError as e:
        assert "too many frames" in str(e)
    else:
        raise AssertionError("expected a refusal")


def test_multi_picture_files_that_are_not_animations_stay_still():
    """A phone JPEG (MPO) or a multi-page TIFF is a still picture: only its first image is used."""
    a = _building((8, 10, 18, 255), 0).convert("RGB"); b = Image.new("RGB", (120, 90), (200, 0, 0))
    buf = io.BytesIO(); a.save(buf, "TIFF", save_all=True, append_images=[b])
    assert Image.open(io.BytesIO(buf.getvalue())).n_frames == 2
    still, sheet, meta = sa.make_sprite_any(buf.getvalue(), 1, "helios")
    assert sheet is None and "anim" not in meta


def test_a_huge_animation_is_refused_before_decoding():
    frames = [Image.new("P", (6000, 4500), i) for i in range(2)]                  # 27 Mpx a frame
    buf = io.BytesIO(); frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=100)
    try:
        sa.make_sprite_any(buf.getvalue(), 1, "helios")
    except ValueError as e:
        assert "too large" in str(e)
    else:
        raise AssertionError("expected a refusal")


def test_sparks_flying_around_do_not_move_the_building():
    """The foundation is found on the still part: the same building with and without sparks lands the same."""
    plain = _gif([_building((8, 10, 18, 255), i) for i in range(12)], 80)
    sparky = []
    for i in range(12):
        im = _building((8, 10, 18, 255), i); d = ImageDraw.Draw(im)
        d.ellipse([10 + i * 8, 620, 30 + i * 8, 640], fill=(255, 240, 120, 255))     # a spark sweeping low on the left
        sparky.append(im)
    placed = []                                    # (scale, x, y) the building is put on the canvas with
    real = sa._layout
    def spy(*a, **k):
        r = real(*a, **k); placed.append(tuple(round(float(v), 4) for v in r[:3])); return r
    sa._layout = spy
    try:
        sa.make_sprite_any(plain, 1, "helios")
        sa.make_sprite_any(_gif(sparky, 80), 1, "helios")
    finally:
        sa._layout = real
    assert placed[0] == placed[1]                  # (with the sparks in the layout it was 0.688 instead of 0.714)


def test_big_frames_are_worked_on_small():
    """Frames are scaled down right after decoding: a 2000×2000 source is never held whole 48 times."""
    raw = _gif([_building((8, 10, 18, 255), i, size=(2000, 2000)) for i in range(6)], 100)
    seen = []
    real = sa._cut_animation
    def spy(frames, *a, **k):
        seen.append(max(frames[0][0].size)); return real(frames, *a, **k)
    sa._cut_animation = spy
    try:
        sa.make_sprite_any(raw, 1, "helios")
    finally:
        sa._cut_animation = real
    assert seen and seen[0] <= max(sa.CANVAS[1]) * sa.ANIM_WORK_SIDE
