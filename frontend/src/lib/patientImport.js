import { lazy as reactLazy } from 'react';

const pause = (ms) => new Promise((r) => { setTimeout(r, ms); });

/** Downloads a part of the app; a lost connection is tried again: after 0.5 s, 1 s, 2 s … at most every 15 s. */
export async function patiently(load, tries = Infinity) {
  for (let n = 1, wait = 500; ; n += 1, wait = Math.min(wait * 2, 15000)) {
    try {
      // eslint-disable-next-line no-await-in-loop
      return await load();
    } catch (e) {
      if (n >= tries) throw e;
      // eslint-disable-next-line no-await-in-loop
      await pause(wait);
    }
  }
}

/** React.lazy for a page: about 15 seconds of trying before the error screen. */
export const lazy = (load) => reactLazy(() => patiently(load, 6));
