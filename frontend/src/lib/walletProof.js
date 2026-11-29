/**
 * ton_proof for LINKING a wallet to an account (the server refuses a link without it:
 * a wallet address is public, only a signature proves the wallet is yours).
 *
 * The proof exists only for a connection that was opened AFTER a fresh nonce was registered, so linking
 * always reconnects: armProofConnect() disconnects, fetches a nonce, and the caller opens the TonConnect modal.
 * proofFields(wallet) returns the fields for the request body ({} when this connection carries no proof).
 */
const API = `${process.env.REACT_APP_BACKEND_URL || ''}/api`;

export function proofFields(wallet) {
  try {
    const tp = wallet?.connectItems?.tonProof;
    if (!tp || !tp.proof) return {};
    return {
      proof: {
        timestamp: tp.proof.timestamp,
        domain: tp.proof.domain,
        signature: tp.proof.signature,
        payload: tp.proof.payload,
        state_init: wallet?.account?.walletStateInit || undefined,
      },
      public_key: wallet?.account?.publicKey || undefined,
    };
  } catch (_) {
    return {};
  }
}

export const hasProof = (wallet) => Boolean(proofFields(wallet).proof);

/** Disconnect and register a fresh nonce; then call ui.openModal(). Returns false if the nonce could not be fetched. */
export async function armProofConnect(ui) {
  if (!ui) return false;
  if (ui.connected) {
    try { await ui.disconnect(); } catch (_) { /* noop */ }
  }
  try {
    ui.setConnectRequestParameters({ state: 'loading' });
    const res = await fetch(`${API}/auth/wallet/proof-payload`);
    const data = await res.json();
    if (data?.payload) {
      ui.setConnectRequestParameters({ state: 'ready', value: { tonProof: data.payload } });
      return true;
    }
  } catch (_) { /* noop */ }
  try { ui.setConnectRequestParameters(null); } catch (_) { /* noop */ }
  return false;
}
