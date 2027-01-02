import { toMapCell } from './islandData';

const lot = (x, extra = {}) => ({ x, y: 0, zone: 'core', pre_business: 'helios', ...extra });
const answer = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });
const load = async () => { jest.resetModules(); return (await import('./islandData')).loadIsland; };

describe('loading the map', () => {
  let urls;
  const serve = (...bodies) => { urls = []; global.fetch = jest.fn(async (u) => { urls.push(u); return bodies.shift(); }); };

  it('asks for the whole map once, then only for what changed', async () => {
    const loadIsland = await load();
    serve(answer({ snapshot: 'v1', width: 39, cells: [lot(1), lot(2)] }),
      answer({ snapshot: 'v2', since: 'v1', cells: [lot(2, { owner: 'bob' })], stats: { owned_cells: 1 } }),
      answer({ snapshot: 'v2', since: 'v2', cells: [] }));
    const first = await loadIsland();
    expect(first.changed).toBeNull();
    const second = await loadIsland({ fresh: true });
    expect(urls[1]).toMatch(/\/island\?since=v1&fresh=1$/);
    expect(second.changed.map((c) => c.x)).toEqual([2]);
    expect(second.lots.get('2,0').owner).toBe('bob');
    expect(second.lots.size).toBe(2);
    expect(second.head).toBe(first.head);
    expect((await loadIsland()).changed).toEqual([]);
  });

  it('takes the whole map when the server does not know the version any more', async () => {
    const loadIsland = await load();
    serve(answer({ snapshot: 'v1', cells: [lot(1)] }), answer({ snapshot: 'v9', cells: [lot(1), lot(5)] }));
    await loadIsland();
    const r = await loadIsland();
    expect(r.changed).toBeNull();
    expect(r.lots.size).toBe(2);
  });

  it('two calls at once go one after another, a failed one does not stop the next', async () => {
    const loadIsland = await load();
    serve(answer({}, 404), answer({ snapshot: 'v1', cells: [lot(1)] }));
    const [a, b] = await Promise.allSettled([loadIsland(), loadIsland()]);
    expect(a.status).toBe('rejected');
    expect(a.reason.status).toBe(404);
    expect(b.value.lots.size).toBe(1);
  });
});

describe('a lot for the map', () => {
  it('a free lot shows its planned business, a taken one without a business nothing', () => {
    expect(toMapCell(lot(1), {}).building).toMatchObject({ type: 'helios', isPreview: true, level: 1 });
    expect(toMapCell(lot(1, { owner: 'bob' }), {}).building).toBeNull();
  });

  it('a claimed level-0 business stays level 0', () => {
    const c = toMapCell(lot(1, { owner: 'bob', business: { type: 'helios', level: 0, durability: 40 } }), {});
    expect(c.building).toMatchObject({ level: 0, isZero: true, durability: 40, isPreview: false, skinGroup: 'standard' });
  });

  it('the lot reserved by the tutorial looks like one to buy', () => {
    const c = toMapCell({ x: 3, y: 4, is_empty: true }, { overlay: { x: 3, y: 4, type: 'helios' } });
    expect(c.isEmptyPlot).toBe(false);
    expect(c.building.type).toBe('helios');
  });
});
