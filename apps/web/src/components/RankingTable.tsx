import {
  definitionBreakdown,
  displayRealizedValue,
  type PageValueRow,
} from "../lib/ranking";

export function StatusBadge({ status }: { status: string }) {
  const cls =
    status === "known" ||
    status === "partial" ||
    status === "unknown" ||
    status === "failed"
      ? status
      : "unknown";
  return <span className={`status ${cls}`}>{status}</span>;
}

export function RankingTable({
  rows,
  title,
  emptyLabel = "No rows",
}: {
  rows: PageValueRow[];
  title: string;
  emptyLabel?: string;
}) {
  return (
    <section className="panel">
      <h2>{title}</h2>
      {rows.length === 0 ? (
        <p className="muted">{emptyLabel}</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>URL</th>
              <th>Realized value</th>
              <th>Status</th>
              <th>Rankable</th>
              <th>Currency</th>
              <th>Stale head</th>
              <th>Reasons</th>
              <th>Definitions</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const defs = definitionBreakdown(row.data_completeness ?? {});
              return (
                <tr key={row.url_identity_id}>
                  <td>{row.canonical_url}</td>
                  <td>{displayRealizedValue(row)}</td>
                  <td>
                    <StatusBadge status={row.landing_page_realized_value_status} />
                  </td>
                  <td>{row.is_rankable ? "yes" : "no"}</td>
                  <td>{row.value_currency}</td>
                  <td>{row.head_is_stale ? "yes" : "no"}</td>
                  <td>{row.reasons?.length ? row.reasons.join(", ") : "—"}</td>
                  <td>
                    {defs.length === 0
                      ? "—"
                      : defs
                          .map((d) => (d.status ? `${d.id}:${d.status}` : d.id))
                          .join("; ")}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}
