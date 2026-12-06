// A plain .zip in the browser (files stored as they are: webp pictures are compressed already) — no library needed.
// makeZip([{ name: 'a/b.webp', data: Uint8Array }]) → Blob. Names are UTF-8 (flag bit 11).

const CRC = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

const crc32 = (d) => {
  let c = 0xFFFFFFFF;
  for (let i = 0; i < d.length; i += 1) c = CRC[(c ^ d[i]) & 0xFF] ^ (c >>> 8);
  return (c ^ 0xFFFFFFFF) >>> 0;
};

const head = (sig, size) => {
  const b = new DataView(new ArrayBuffer(size));
  b.setUint32(0, sig, true);
  return b;
};

export function makeZip(files) {
  const enc = new TextEncoder();
  const parts = [];
  const central = [];
  let offset = 0;
  files.forEach(({ name, data }) => {
    const nm = enc.encode(name);
    const crc = crc32(data);
    const loc = head(0x04034B50, 30 + nm.length);
    loc.setUint16(4, 20, true); loc.setUint16(6, 0x0800, true); loc.setUint16(8, 0, true);
    loc.setUint32(14, crc, true); loc.setUint32(18, data.length, true); loc.setUint32(22, data.length, true);
    loc.setUint16(26, nm.length, true);
    new Uint8Array(loc.buffer).set(nm, 30);
    const cen = head(0x02014B50, 46 + nm.length);
    cen.setUint16(4, 20, true); cen.setUint16(6, 20, true); cen.setUint16(8, 0x0800, true);
    cen.setUint32(16, crc, true); cen.setUint32(20, data.length, true); cen.setUint32(24, data.length, true);
    cen.setUint16(28, nm.length, true); cen.setUint32(42, offset, true);
    new Uint8Array(cen.buffer).set(nm, 46);
    parts.push(loc, data);
    central.push(cen);
    offset += 30 + nm.length + data.length;
  });
  const size = central.reduce((s, c) => s + c.byteLength, 0);
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054B50, true);
  end.setUint16(8, files.length, true); end.setUint16(10, files.length, true);
  end.setUint32(12, size, true); end.setUint32(16, offset, true);
  return new Blob([...parts, ...central, end], { type: 'application/zip' });
}

export function saveBlob(blob, filename) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
