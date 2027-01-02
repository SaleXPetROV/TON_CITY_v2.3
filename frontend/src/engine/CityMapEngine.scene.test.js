import { CityMapEngine } from './CityMapEngine';
import { mapStore } from './mapStore';

/** The engine without a browser canvas: counts how often the scene picture is really drawn. */
function engine() {
  const e = new CityMapEngine(document.createElement('div'), { width: 400, height: 300 });
  e.canvas = { width: 400, height: 300 }; e.dpr = 1; e.cam = { x: 0, y: 300, z: 1 };
  e.scenes = 0;
  const g = new Proxy({}, { get: (t, k) => (k in t ? t[k] : () => ({ addColorStop() {}, width: 10 })), set: (t, k, v) => { t[k] = v; return true; } });
  e.ctx = g;
  e._paintScene = () => { e.scenes += 1; e._hit = []; };
  return e;
}

beforeAll(() => {
  HTMLCanvasElement.prototype.getContext = () => ({ setTransform() {}, clearRect() {}, scale() {}, translate() {} });
});
beforeEach(() => {
  jest.useFakeTimers();
  mapStore.dispatch({ type: 'SET_LAYOUT', layout: { parks: ['5,5'], width: 39 } });
  mapStore.dispatch({ type: 'SET_CELLS', cells: [{ q: 1, r: 1 }, { q: 3, r: 1, w: 2, h: 2, building: { type: 'helios', level: 1 } }] });
});
afterEach(() => jest.useRealTimers());

describe('the scene picture', () => {
  it('is drawn once and only moved while the camera stays inside it', () => {
    const e = engine(); e._drawMinimap = () => {};
    e._draw();
    for (let i = 0; i < 10; i++) { e.cam.x += 5; e._draw(); }
    expect(e.scenes).toBe(1);
    e.cam.x += 400; e._draw();                          // left the picture
    expect(e.scenes).toBe(2);
  });

  it('is stretched while the zoom moves and drawn sharp when it stops', () => {
    const e = engine(); e._drawMinimap = () => {};
    e._draw();
    for (let i = 0; i < 5; i++) { e.cam.z *= 1.03; e._draw(); }
    expect(e.scenes).toBe(1);
    jest.advanceTimersByTime(130); e._draw();
    expect(e.scenes).toBe(2);
    expect(e._scene.z).toBeCloseTo(e.cam.z);
  });

  it('is drawn again when a lot changes, not when a lot is selected', () => {
    const e = engine(); e._drawMinimap = () => {}; e._repaint = () => {};
    const off = mapStore.subscribe((_, what) => { if (what !== 'SET_SELECTED') e._invalidate(); });
    e._draw();
    mapStore.dispatch({ type: 'SET_SELECTED', cell: { q: 1, r: 1 } }); e._draw();
    expect(e.scenes).toBe(1);
    mapStore.dispatch({ type: 'MERGE_CELLS', cells: [] }); e._draw();
    expect(e.scenes).toBe(1);
    mapStore.dispatch({ type: 'MERGE_CELLS', cells: [{ q: 1, r: 1, owner: 'bob' }] }); e._draw();
    expect(e.scenes).toBe(2);
    off();
  });

  it('puts what stands in front after what stands behind', () => {
    const order = engine()._model().standing.map(({ c }) => `${c.q},${c.r}`);
    expect(order).toEqual(['1,1', '3,1', '5,5']);
  });
});
