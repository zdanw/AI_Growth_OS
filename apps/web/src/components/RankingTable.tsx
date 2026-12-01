import { useTranslation } from "react-i18next";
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
  emptyLabel,
}: {
  rows: PageValueRow[];
  title: string;
  emptyLabel?: string;
}) {
  const { t } = useTranslation("common");
  const empty = emptyLabel ?? t("ranking.empty");

  return (
    <section className="panel">
      <h2>{title}</h2>
      {rows.length === 0 ? (
        <p className="muted">{empty}</p>
      ) : (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>{t("ranking.url")}</th>
                <th className="num">{t("ranking.realizedValue")}</th>
                <th>{t("ranking.status")}</th>
                <th>{t("ranking.rankable")}</th>
                <th>{t("ranking.currency")}</th>
                <th>{t("ranking.staleHead")}</th>
                <th>{t("ranking.reasons")}</th>
                <th>{t("ranking.definitions")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const defs = definitionBreakdown(row.data_completeness ?? {});
                return (
                  <tr key={row.url_identity_id}>
                    <td>{row.canonical_url}</td>
                    <td className="num">{displayRealizedValue(row)}</td>
                    <td>
                      <StatusBadge status={row.landing_page_realized_value_status} />
                    </td>
                    <td>{row.is_rankable ? t("common.yes") : t("common.no")}</td>
                    <td>{row.value_currency}</td>
                    <td>{row.head_is_stale ? t("common.yes") : t("common.no")}</td>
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
        </div>
      )}
    </section>
  );
}
