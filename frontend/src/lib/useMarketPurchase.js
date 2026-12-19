import { useRef } from 'react';

// Keep the key across transport failures. A later intentional purchase gets a new one.
export function useMarketPurchase() {
  return marketPurchase(useRef(null));
}

export function marketPurchase(pending) {
  return async (api, token, listing, amount) => {
    if (pending.current?.busy) return null;
    const prior = pending.current;
    const signature = JSON.stringify([listing, Number(amount)]);
    const id = prior?.signature === signature && prior.token === token
      ? prior.id : Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-');
    pending.current = { id, signature, token, busy: true };
    try {
      const response = await fetch(api + '/market/buy', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
        body: JSON.stringify({ listing_id: listing, amount, request_id: id }),
      });
      // Parse before releasing the key so a truncated JSON response can be retried.
      const body = await response.json();
      if (response.status < 500) pending.current = null;
      return { status: response.status, ok: response.ok, json: async () => body };
    } finally {
      if (pending.current) pending.current.busy = false;
    }
  };
}
