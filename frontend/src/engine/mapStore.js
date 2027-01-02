/** The data of the map (lots, districts, sale lists, the player) shared by the page and the engine that draws it.
 *  Kept apart from the engines: whoever needs only the data does not load a drawing library with it. */

export const GRID_COLS = 35;
export const GRID_ROWS = 35;

// Building icons for legacy support
export const BUILDING_ICONS = {
  helios: '☀️', nano_dc: '💾', quartz_mine: '💎', signal: '📡',
  cooler: '❄️', bio_farm: '🌱', scrap: '♻️', chip_fab: '🏭',
  nft_studio: '🎨', ai_lab: '🧠', hangar: '🚁', cafe: '☕',
  repair: '🔧', vr_club: '🎮', validator: '⚡', gram_bank: '🏦',
  dex: '📊', casino: '🎰', arena: '🏟️', incubator: '🚀', bridge: '🌉'
};

export function getZone(x, y, centerX, centerY) {
  const dist = Math.abs(x - centerX) + Math.abs(y - centerY);
  const maxDist = Math.max(centerX, centerY);
  if (dist <= maxDist * 0.15) return 'core';
  if (dist <= maxDist * 0.35) return 'inner';
  if (dist <= maxDist * 0.6) return 'middle';
  return 'outer';
}

// ==============================================
// MAP STORE
// ==============================================

class MapStore {
  constructor() {
    this.state = {
      cells: new Map(),
      selectedCell: null,
      hoveredCell: null,
      userId: null,
      userWallet: null,
      isNight: false, // Night mode state
      // Presale: coord-set of admin-picked cells that must render with a
      // gold tint (before an owner buys them). Written from
      // TonIslandPage.jsx via `SET_PRESALE_SET`.
      presaleSet: null,
      // new city map (CityMapEngine)
      layout: null, layoutVersion: 0, cellsVersion: 0,
      viewer: null, trading: null, districts: null, listings: null, rentOffers: null, labels: null,
    };
    this.listeners = [];
    this.dirtySet = new Set();
  }
  
  subscribe(listener) {
    this.listeners.push(listener);
    return () => { this.listeners = this.listeners.filter(l => l !== listener); };
  }
  
  getState() { return this.state; }
  
  dispatch(action) {
    switch (action.type) {
      case 'SET_CELLS':
        this.state.cellsVersion += 1;
        this.state.cells.clear();
        action.cells.forEach(cell => {
          const key = `${cell.q},${cell.r}`;
          this.state.cells.set(key, cell);
          this.dirtySet.add(key);
        });
        break;
      case 'MERGE_CELLS':                      // only the lots that changed since the last answer
        if (!action.cells.length) return;
        this.state.cellsVersion += 1;
        action.cells.forEach(cell => {
          const key = `${cell.q},${cell.r}`;
          this.state.cells.set(key, cell);
          this.dirtySet.add(key);
        });
        break;
      case 'UPDATE_CELL':
        this.state.cellsVersion += 1;
        const key = `${action.cell.q},${action.cell.r}`;
        this.state.cells.set(key, { ...this.state.cells.get(key), ...action.cell });
        this.dirtySet.add(key);
        break;
      case 'SET_SELECTED':
        if (this.state.selectedCell) this.dirtySet.add(`${this.state.selectedCell.q},${this.state.selectedCell.r}`);
        this.state.selectedCell = action.cell;
        if (action.cell) this.dirtySet.add(`${action.cell.q},${action.cell.r}`);
        break;
      case 'SET_HOVERED':
        if (this.state.hoveredCell) this.dirtySet.add(`${this.state.hoveredCell.q},${this.state.hoveredCell.r}`);
        this.state.hoveredCell = action.cell;
        if (action.cell) this.dirtySet.add(`${action.cell.q},${action.cell.r}`);
        break;
      case 'SET_USER':
        this.state.userId = action.userId;
        this.state.userWallet = action.userWallet;
        this.state.cells.forEach((_, k) => this.dirtySet.add(k));
        break;
      case 'SET_NIGHT_MODE':
        this.state.isNight = action.isNight;
        // Mark ALL cells dirty — tiles AND buildings need re-tinting
        this.state.cells.forEach((_, k) => this.dirtySet.add(k));
        break;
      case 'SET_LAYOUT':                       // parks / districts / grid of the city map
        this.state.layout = action.layout || null; this.state.layoutVersion += 1;
        break;
      case 'SET_VIEWER':                       // 'newbie' | 'zero' | 'level1' — how prices are shown
        this.state.viewer = action.viewer || null;
        break;
      case 'SET_TRADING':                      // zone -> ISO open time (admin trading schedule)
        this.state.trading = action.trading || null;
        break;
      case 'SET_RENT_OFFERS':                  // "x,y" -> {id, price_city} (businesses offered for rent)
        this.state.rentOffers = action.rentOffers || null;
        break;
      case 'SET_LABELS':                       // translated map texts
        this.state.labels = action.labels || null;
        break;
      case 'SET_LISTINGS':                     // "x,y" -> {id, price_city, seller} (marketplace lots)
        this.state.listings = action.listings || null;
        break;
      case 'SET_DISTRICTS':                    // {unlocked, open_count} (admin district settings)
        this.state.districts = action.districts || null;
        break;
      case 'SET_PRESALE_SET':
        // Coord-set of "gold" (presale) cells; null clears the highlight.
        this.state.presaleSet = action.presaleSet || null;
        // Every cell needs a re-tint pass.
        this.state.cells.forEach((_, k) => this.dirtySet.add(k));
        break;
      default:
        break;
    }
    this.listeners.forEach(l => l(this.state, action.type));
  }
  
  getCell(q, r) { return this.state.cells.get(`${q},${r}`); }
  getDirtyAndClear() {
    const dirty = new Set(this.dirtySet);
    this.dirtySet.clear();
    return dirty;
  }
}

export const mapStore = new MapStore();
