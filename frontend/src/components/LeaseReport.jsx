/**
 * LeaseReport — the free-lease report the server builds (backend/lease_report.py) and sends as a notification:
 * at the end of the lease and at 22:00 МСК on lease days 1–2. The text is already in the player's language;
 * this draws its blocks: headings, paragraphs, tables, the big potential sum, a list and a quote.
 */
export default function LeaseReport({ doc }) {
  const blocks = Array.isArray(doc?.blocks) ? doc.blocks : [];
  return (
    <div className="mt-2 space-y-2 text-[12px] text-zinc-300" data-testid="lease-report">
      {blocks.map((b, i) => {
        if (b.h) return <div key={i} className="pt-1 text-[13px] font-bold text-white">{b.h}</div>;
        if (b.big) return <div key={i} className="text-xl font-black text-emerald-300" data-testid="lease-report-big">{b.big}</div>;
        if (b.kv) return <div key={i} className="leading-relaxed"><b className="text-white">{b.kv[0]}</b> {b.kv[1]}</div>;
        if (b.p) return <div key={i} className="leading-relaxed">{b.p}</div>;
        if (b.note) return <div key={i} className="text-[11px] text-amber-300/90">{b.note}</div>;
        if (b.quote) return <div key={i} className="border-l-2 border-white/20 pl-2 whitespace-pre-line leading-relaxed">{b.quote}</div>;
        if (Array.isArray(b.list)) {
          return <ul key={i} className="list-disc pl-4 space-y-0.5">{b.list.map((x, j) => <li key={j}>{x}</li>)}</ul>;
        }
        if (b.table) {
          const head = b.table.head || [];
          return (
            <table key={i} className="w-full text-[11px]" data-testid="lease-report-table">
              <thead>
                <tr className="text-white/60 border-b border-white/10">
                  {head.map((h, j) => <th key={j} className={`py-1 font-semibold ${j ? 'text-right' : 'text-left'}`}>{h}</th>)}
                </tr>
              </thead>
              <tbody>
                {(b.table.rows || []).map((r, j) => (
                  <tr key={j} className="border-b border-white/5">
                    {r.map((c, k) => <td key={k} className={`py-1 ${k ? 'text-right text-white font-semibold whitespace-nowrap' : ''}`}>{c}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          );
        }
        return null;
      })}
    </div>
  );
}
