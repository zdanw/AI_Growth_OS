/** Dependency-free SVG chart primitives for the dashboard. */

import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import type { SearchSeriesPoint } from "../api/types";

const IMPRESSION_COLOR = "#93c5fd";
const CLICK_COLOR = "#2563eb";
const GRID_COLOR = "#e2e8f0";

function formatNumber(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}k`;
  return String(value);
}

/** Dual-series line chart: impressions (area) + clicks (line). */
export function TimeSeriesChart({ series }: { series: SearchSeriesPoint[] }) {
  const { t } = useTranslation("common");
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);

  const width = 720;
  const height = 240;
  const padding = { top: 16, right: 40, bottom: 28, left: 44 };
  const innerW = width - padding.left - padding.right;
  const innerH = height - padding.top - padding.bottom;

  const { impressionsPath, clicksPath, impressionsArea, maxima, points } =
    useMemo(() => {
      if (series.length === 0) {
        return {
          impressionsPath: "",
          clicksPath: "",
          impressionsArea: "",
          maxima: { impressions: 0, clicks: 0 },
          points: [] as Array<{ x: number; yImp: number; yClicks: number }>,
        };
      }
      const maxImpressions = Math.max(...series.map((p) => p.impressions), 1);
      const maxClicks = Math.max(...series.map((p) => p.clicks), 1);
      const pts = series.map((p, i) => {
        const x =
          padding.left +
          (series.length === 1 ? innerW / 2 : (i / (series.length - 1)) * innerW);
        return {
          x,
          yImp: padding.top + innerH - (p.impressions / maxImpressions) * innerH,
          yClicks: padding.top + innerH - (p.clicks / maxClicks) * innerH,
        };
      });
      const toPath = (key: "yImp" | "yClicks") =>
        pts.map((pt, i) => `${i === 0 ? "M" : "L"}${pt.x.toFixed(1)},${pt[key].toFixed(1)}`).join(" ");
      const area =
        `M${pts[0].x.toFixed(1)},${(padding.top + innerH).toFixed(1)} ` +
        pts.map((pt) => `L${pt.x.toFixed(1)},${pt.yImp.toFixed(1)}`).join(" ") +
        ` L${pts[pts.length - 1].x.toFixed(1)},${(padding.top + innerH).toFixed(1)} Z`;
      return {
        impressionsPath: toPath("yImp"),
        clicksPath: toPath("yClicks"),
        impressionsArea: area,
        maxima: { impressions: maxImpressions, clicks: maxClicks },
        points: pts,
      };
    }, [series, innerW, innerH, padding.left, padding.top]);

  if (series.length === 0) {
    return <p className="muted chart-empty">{t("dashboard.noChartData")}</p>;
  }

  const yTicks = 4;
  const hovered = hoverIndex != null ? series[hoverIndex] : null;
  const hoveredPoint = hoverIndex != null ? points[hoverIndex] : null;

  return (
    <div className="chart-wrap">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="time-series"
        role="img"
        aria-label={t("dashboard.searchTrend")}
        onMouseLeave={() => setHoverIndex(null)}
      >
        {Array.from({ length: yTicks + 1 }, (_, i) => {
          const y = padding.top + (innerH / yTicks) * i;
          return (
            <g key={i}>
              <line x1={padding.left} x2={width - padding.right} y1={y} y2={y} stroke={GRID_COLOR} />
              {/* Left axis: impressions scale */}
              <text x={padding.left - 6} y={y + 4} textAnchor="end" className="chart-tick">
                {formatNumber(Math.round(maxima.impressions * (1 - i / yTicks)))}
              </text>
              {/* Right axis: clicks has its own scale; both axes are labeled so the two lines cannot be misread against one grid. */}
              <text
                x={width - padding.right + 6}
                y={y + 4}
                textAnchor="start"
                className="chart-tick chart-tick-clicks"
              >
                {formatNumber(Math.round(maxima.clicks * (1 - i / yTicks)))}
              </text>
            </g>
          );
        })}
        {/* x labels: first, middle, last */}
        {[0, Math.floor((series.length - 1) / 2), series.length - 1].map((idx, i, arr) =>
          arr.indexOf(idx) === i && series[idx] ? (
            <text
              key={idx}
              x={points[idx].x}
              y={height - 8}
              textAnchor={i === 0 ? "start" : i === arr.length - 1 ? "end" : "middle"}
              className="chart-tick"
            >
              {series[idx].date.slice(5)}
            </text>
          ) : null,
        )}
        <path d={impressionsArea} fill={IMPRESSION_COLOR} opacity={0.25} />
        <path d={impressionsPath} fill="none" stroke={IMPRESSION_COLOR} strokeWidth={1.5} />
        <path d={clicksPath} fill="none" stroke={CLICK_COLOR} strokeWidth={2} />
        {hoveredPoint ? (
          <g>
            <line
              x1={hoveredPoint.x}
              x2={hoveredPoint.x}
              y1={padding.top}
              y2={padding.top + innerH}
              stroke={CLICK_COLOR}
              strokeDasharray="3 3"
            />
            <circle cx={hoveredPoint.x} cy={hoveredPoint.yClicks} r={3.5} fill={CLICK_COLOR} />
            <circle cx={hoveredPoint.x} cy={hoveredPoint.yImp} r={3.5} fill={IMPRESSION_COLOR} />
          </g>
        ) : null}
        {series.map((p, i) => (
          <rect
            key={p.date}
            x={points[i].x - innerW / Math.max(series.length, 1) / 2}
            y={padding.top}
            width={Math.max(innerW / Math.max(series.length, 1), 4)}
            height={innerH}
            fill="transparent"
            onMouseEnter={() => setHoverIndex(i)}
          />
        ))}
      </svg>
      <div className="chart-legend">
        <span className="legend-item">
          <span className="legend-swatch" style={{ background: IMPRESSION_COLOR }} />
          {t("dashboard.gscImpressions")}
        </span>
        <span className="legend-item">
          <span className="legend-swatch" style={{ background: CLICK_COLOR }} />
          {t("dashboard.gscClicks")}
        </span>
      </div>
      {hovered ? (
        <div className="chart-tooltip">
          <strong>{hovered.date}</strong>
          <span>
            {t("dashboard.gscClicks")}: {hovered.clicks}
          </span>
          <span>
            {t("dashboard.gscImpressions")}: {hovered.impressions}
          </span>
        </div>
      ) : null}
    </div>
  );
}

/** Horizontal bar list for top pages / queries. */
export function BarList({
  items,
  valueKey,
  labelKey,
}: {
  items: Array<Record<string, unknown>>;
  valueKey: "clicks" | "impressions";
  labelKey: "url" | "query";
}) {
  if (items.length === 0) {
    return null;
  }
  const max = Math.max(...items.map((item) => Number(item[valueKey]) || 0), 1);
  return (
    <ul className="bar-list">
      {items.map((item, index) => {
        const value = Number(item[valueKey]) || 0;
        const rawLabel = String(item[labelKey] ?? "");
        const label =
          labelKey === "url"
            ? rawLabel.replace(/^https?:\/\/[^/]+/, "") || "/"
            : rawLabel;
        const fullLabel = labelKey === "url" ? rawLabel : rawLabel;
        return (
          <li key={`${label}-${index}`} className="bar-item">
            <span className="bar-label" title={fullLabel}>
              {label}
            </span>
            <span className="bar-track">
              <span
                className="bar-fill"
                style={{ width: `${Math.max((value / max) * 100, 1)}%` }}
              />
            </span>
            <span className="bar-value">{formatNumber(value)}</span>
          </li>
        );
      })}
    </ul>
  );
}

/** Donut for data health partitions (coverage / partial / failed). */
export function DonutChart({
  coverage,
  partial,
  failed,
}: {
  coverage: number;
  partial: number;
  failed: number;
}) {
  const { t } = useTranslation("common");
  const total = coverage + partial + failed;
  if (total === 0) {
    return <p className="muted chart-empty">{t("dashboard.noChartData")}</p>;
  }
  const radius = 52;
  const circumference = 2 * Math.PI * radius;
  const segments = [
    { value: coverage, color: "#15803d", labelKey: "dataSources.coverageRows" },
    { value: partial, color: "#b45309", labelKey: "dataSources.partial" },
    { value: failed, color: "#b91c1c", labelKey: "dataSources.failed" },
  ];
  let offset = 0;
  return (
    <div className="donut-wrap">
      <svg viewBox="0 0 140 140" className="donut" role="img" aria-label={t("dataSources.health")}>
        {segments.map((seg) => {
          const fraction = seg.value / total;
          const dash = fraction * circumference;
          const circle = (
            <circle
              key={seg.labelKey}
              cx="70"
              cy="70"
              r={radius}
              fill="none"
              stroke={seg.color}
              strokeWidth={16}
              strokeDasharray={`${dash} ${circumference - dash}`}
              strokeDashoffset={-offset}
              transform="rotate(-90 70 70)"
            />
          );
          offset += dash;
          return circle;
        })}
        <text x="70" y="66" textAnchor="middle" className="donut-total">
          {formatNumber(total)}
        </text>
        <text x="70" y="84" textAnchor="middle" className="donut-sub">
          {t("dashboard.healthRows")}
        </text>
      </svg>
      <ul className="donut-legend">
        {segments.map((seg) => (
          <li key={seg.labelKey}>
            <span className="legend-swatch" style={{ background: seg.color }} />
            {t(seg.labelKey)} {formatNumber(seg.value)}
          </li>
        ))}
      </ul>
    </div>
  );
}
