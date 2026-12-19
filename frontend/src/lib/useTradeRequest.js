import { useRef } from 'react';

// Keep the same identifier on double-clicks, lost replies and server errors.
export function useTradeRequest() {
  const pending = useRef(null);
  return async (payload, send) => {
    const key = JSON.stringify(payload);
    if (pending.current?.busy) return null;
    if (pending.current?.key !== key) {
      pending.current = { key, id: Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-') };
    }
    const request = pending.current;
    request.busy = true;
    try {
      const result = await send({ ...payload, request_id: request.id });
      if (result.status < 500) pending.current = null;
      return result;
    } catch (error) {
      if (error.response?.status < 500) pending.current = null;
      throw error;
    } finally {
      request.busy = false;
    }
  };
}
