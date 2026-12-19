import { marketPurchase } from './useMarketPurchase';

test('one click in flight, same key after a connection loss, new key after success', async () => {
  const original = global.fetch;
  const cryptoBefore = global.crypto;
  global.crypto = require('crypto').webcrypto;
  try {
    let reject;
    global.fetch = jest.fn().mockImplementationOnce(() => new Promise((_, no) => { reject = no; }))
      .mockResolvedValue({ ok: true, status: 200, json: async () => ({ status: 'purchased' }) });
    const submit = marketPurchase({ current: null });
    const buy = () => submit('/api', 'user', 'lot', 3);
    const attempt = buy();
    expect(await buy()).toBeNull();
    reject(new Error('offline'));
    await expect(attempt).rejects.toThrow('offline');
    expect((await buy()).ok).toBe(true);
    await buy();
    const keys = global.fetch.mock.calls.map(([, opts]) => JSON.parse(opts.body).request_id);
    expect(keys).toHaveLength(3);
    expect(keys[0]).toBe(keys[1]);
    expect(keys[2]).not.toBe(keys[1]);
  } finally {
    global.fetch = original;
    global.crypto = cryptoBefore;
  }
});
