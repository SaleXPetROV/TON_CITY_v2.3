/**
 * Puts machine translations (`npm run i18n:autofill` → translationsAuto.json: { dictionary: [[path, text], …] }) into the
 * EMPTY places of the dictionaries. A hand-written translation always wins.
 */
export function fillEmpty(dicts, data) {
  for (const [name, entries] of Object.entries(data || {})) {
    const root = dicts[name];
    if (!root || !Array.isArray(entries)) continue;
    for (const [path, text] of entries) {
      if (!Array.isArray(path) || !path.length || typeof text !== 'string') continue;
      let node = root;
      for (let i = 0; i < path.length - 1; i += 1) {
        const k = path[i];
        if (node[k] === undefined || node[k] === null) node[k] = {};
        node = node[k];
        if (typeof node !== 'object') { node = null; break; }
      }
      const leaf = path[path.length - 1];
      if (node && !(typeof node[leaf] === 'string' && node[leaf].trim() !== '')) node[leaf] = text;
    }
  }
}
