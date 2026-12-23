import { CityMapEngine } from './CityMapEngine';

jest.mock('./IsometricMapEngine', () => ({ mapStore: {} }));   // pixi.js does not load in jsdom

// an engine without a canvas: only the sprite drawing is exercised
const engine = (z = 1, now = 0) => Object.assign(Object.create(CityMapEngine.prototype), { _animNext: Infinity, _animT: now, cam: { z } });
const ctx = () => ({ calls: [], drawImage(...a) { this.calls.push(a); }, save() {}, restore() {}, translate() {}, scale() {} });
const base = { tag: 'still' }, sheet = { tag: 'sheet' };
const anim = { sheet, n: 3, cols: 2, fw: 50, fh: 60, box: [0.1, 0.2, 0.5, 0.5], dur: [100, 200, 300], ends: [100, 300, 600] };
const sprite = { im: base, x: 10, y: 20, dw: 200, dh: 400, cx: 110, mirror: false, anim };

describe('animated skins on the map', () => {
  it.each([[0, 0, 100], [150, 1, 150], [450, 2, 150], [650, 0, 50]])('at %i ms of the loop draws frame %i, the next one due in %i ms', (now, frame, next) => {
    const e = engine(1, now), g = ctx();
    e._drawBuilding(g, sprite);
    const [im, sx, sy, sw, sh, dx, dy, dw, dh] = g.calls[0];
    expect(im).toBe(sheet);
    expect([sx, sy, sw, sh]).toEqual([(frame % 2) * 50, Math.floor(frame / 2) * 60, 50, 60]);
    expect([dx, dy, dw, dh]).toEqual([10 + 0.1 * 200, 20 + 0.2 * 400, 100, 200]);   // the box, in the sprite's place
    expect(e._animNext).toBe(next);
  });

  it('zoomed out, the still is drawn and nothing asks for a redraw', () => {
    const e = engine(0.5), g = ctx();
    e._drawBuilding(g, sprite);
    expect(g.calls[0]).toEqual([base, 10, 20, 200, 400]);
    expect(e._animNext).toBe(Infinity);
  });

  it('night and blackout pictures of an animated skin stay still', () => {
    const e = engine(), g = ctx(), night = { tag: 'night' };
    e._drawSprite(g, { ...sprite, im: night });             // what _drawNight / the blackout draw with
    expect(g.calls[0]).toEqual([night, 10, 20, 200, 400]);
    expect(e._animNext).toBe(Infinity);
  });
});
