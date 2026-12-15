import { useMemo, useState } from "react";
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
  const [valueSort, setValueSort] = useState<"desc" | "asc" | null>("desc");

  const sortedRows = useMemo(() => {
    if (valueSort === null) return rows;
    const copy = [...rows];
    copy.sort((a, b) => {
      const av = a.landing_page_realized_value;
      const bv = b.landing_page_realized_value;
      // 无值行固定排最后；有值行按当前方向比较
      if (av === null && bv === null) return 0;
      if (av === null) return 1;
      if (bv === null) return -1;
      return valueSort === "desc" ? bv - av : av - bv;
    });
    return copy;
  }, [rows, valueSort]);

  const toggleValueSort = () =>
    setValueSort((cur) => (cur === "desc" ? "asc" : cur === "asc" ? null : "desc"));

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
                <th
                  className="num"
                  role="button"
                  tabIndex={0}
                  aria-sort={
                    valueSort === "desc"
                      ? "descending"
                      : valueSort === "asc"
                        ? "ascending"
                        : "none"
                  }
                  style={{ cursor: "pointer", userSelect: "none" }}
                  onClick={toggleValueSort}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") toggleValueSort();
                  }}
                  title={t("ranking.sortByValue")}
                >
                  {t("ranking.realizedValue")}
                  {valueSort === "desc" ? " ▼" : valueSort === "asc" ? " ▲" : ""}
                </th>
                <th>{t("ranking.status")}</th>
                <th>{t("ranking.rankable")}</th>
                <th>{t("ranking.currency")}</th>
                <th>{t("ranking.staleHead")}</th>
                <th>{t("ranking.reasons")}</th>
                <th>{t("ranking.definitions")}</th>
              </tr>
            </thead>
            <tbody>
              {sortedRows.map((row) => {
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
