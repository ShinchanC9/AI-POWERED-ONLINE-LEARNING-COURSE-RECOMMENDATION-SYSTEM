// Small, dependency-free charts following the data-viz method:
// horizontal bars (<=24px, 4px rounded data end, square at the baseline, value at the tip),
// tall segmented bars for shares of a whole (labels inside only when they fit),
// a hover/focus tooltip on every mark, a legend for >=2 series and a table view for every chart.
import { useId, useState, type ReactNode } from "react";

export interface Datum {
  label: string;
  value: number;
  note?: string; // extra tooltip/table text
}

function Tooltip({ x, y, children }: { x: number; y: number; children: ReactNode }) {
  return (
    <div className="viz-tooltip" role="tooltip" style={{ left: x, top: y }}>
      {children}
    </div>
  );
}

export function ChartFrame({ title, subtitle, table, children }: { title: string; subtitle?: string; table: ReactNode; children: ReactNode }) {
  const [showTable, setShowTable] = useState(false);
  const id = useId();
  return (
    <figure className="viz-root chart" aria-labelledby={`${id}-t`}>
      <div className="chart-head">
        <figcaption>
          <div id={`${id}-t`} className="chart-title">{title}</div>
          {subtitle && <div className="chart-subtitle">{subtitle}</div>}
        </figcaption>
        <button className="btn ghost small" aria-pressed={showTable} onClick={() => setShowTable(!showTable)}>
          {showTable ? "Show chart" : "Show table"}
        </button>
      </div>
      {showTable ? <div className="table-wrap">{table}</div> : children}
    </figure>
  );
}

export function DataTable({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  return (
    <table className="table">
      <thead>
        <tr>{head.map((h) => <th key={h} scope="col">{h}</th>)}</tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <tr key={i}>{r.map((c, j) => (j === 0 ? <th key={j} scope="row">{c}</th> : <td key={j}>{c}</td>))}</tr>
        ))}
      </tbody>
    </table>
  );
}

/** Horizontal bar chart, single series. */
export function BarList({ data, format = (v) => v.toLocaleString(), max }: { data: Datum[]; format?: (v: number) => string; max?: number }) {
  const [hover, setHover] = useState<{ i: number; x: number; y: number } | null>(null);
  const top = max ?? Math.max(1, ...data.map((d) => d.value));
  return (
    <div className="barlist" onMouseLeave={() => setHover(null)}>
      {data.map((d, i) => {
        const w = Math.max(0, (d.value / top) * 100);
        return (
          <div
            key={d.label}
            className="bar-row"
            tabIndex={0}
            aria-label={`${d.label}: ${format(d.value)}${d.note ? `, ${d.note}` : ""}`}
            onMouseMove={(e) => {
              const box = (e.currentTarget.parentElement as HTMLElement).getBoundingClientRect();
              setHover({ i, x: e.clientX - box.left + 12, y: e.clientY - box.top + 12 });
            }}
            onFocus={(e) => setHover({ i, x: e.currentTarget.offsetLeft + 40, y: e.currentTarget.offsetTop + 28 })}
            onBlur={() => setHover(null)}
          >
            <span className="bar-label">{d.label}</span>
            <span className="bar-track">
              <span className="bar" style={{ width: `${w}%` }} />
              <span className="bar-value">{format(d.value)}</span>
            </span>
          </div>
        );
      })}
      {hover && (
        <Tooltip x={hover.x} y={hover.y}>
          <strong>{data[hover.i].label}</strong>
          <div>{format(data[hover.i].value)}</div>
          {data[hover.i].note && <div className="muted">{data[hover.i].note}</div>}
        </Tooltip>
      )}
    </div>
  );
}

export interface Part {
  key: "positive" | "neutral" | "negative";
  label: string;
  value: number; // share 0..1
}

/** Tall segmented bar: one whole split into parts (sentiment shares). Legend kept, labels inside when they fit. */
export function SegmentedBar({ parts, ariaLabel }: { parts: Part[]; ariaLabel: string }) {
  const [hover, setHover] = useState<{ p: Part; x: number } | null>(null);
  const shown = parts.filter((p) => p.value > 0);
  return (
    <div className="segbar-wrap">
      <div className="segbar" role="img" aria-label={`${ariaLabel}: ${parts.map((p) => `${p.label} ${(p.value * 100).toFixed(0)}%`).join(", ")}`}
        onMouseLeave={() => setHover(null)}>
        {shown.map((p) => (
          <span
            key={p.key}
            className={`seg seg-${p.key}`}
            style={{ flexGrow: p.value, flexBasis: 0 }}
            onMouseMove={(e) => {
              const box = (e.currentTarget.parentElement as HTMLElement).getBoundingClientRect();
              setHover({ p, x: e.clientX - box.left });
            }}
          >
            {p.value >= 0.08 && <span className="seg-label">{(p.value * 100).toFixed(0)}%</span>}
          </span>
        ))}
        {hover && (
          <Tooltip x={hover.x + 8} y={34}>
            <strong>{hover.p.label}</strong>
            <div>{(hover.p.value * 100).toFixed(1)}%</div>
          </Tooltip>
        )}
      </div>
      <Legend items={parts.map((p) => ({ key: p.key, label: p.label }))} />
    </div>
  );
}

export function Legend({ items }: { items: { key: string; label: string }[] }) {
  return (
    <ul className="legend">
      {items.map((i) => (
        <li key={i.key}>
          <span className={`swatch seg-${i.key}`} aria-hidden="true" />
          {i.label}
        </li>
      ))}
    </ul>
  );
}

/** Rows of thin segmented bars (positive / other / negative) - one per aspect or course. */
export function ShareRows({ rows }: { rows: { label: string; positive: number; negative: number; note?: string }[] }) {
  const [hover, setHover] = useState<{ i: number; x: number; y: number } | null>(null);
  return (
    <div className="sharerows" onMouseLeave={() => setHover(null)}>
      {rows.map((r, i) => {
        const neutral = Math.max(0, 1 - r.positive - r.negative);
        return (
          <div
            key={r.label}
            className="share-row"
            tabIndex={0}
            aria-label={`${r.label}: ${(r.positive * 100).toFixed(0)}% positive, ${(r.negative * 100).toFixed(0)}% negative${r.note ? `, ${r.note}` : ""}`}
            onMouseMove={(e) => {
              const box = (e.currentTarget.parentElement as HTMLElement).getBoundingClientRect();
              setHover({ i, x: e.clientX - box.left + 12, y: e.clientY - box.top + 12 });
            }}
          >
            <span className="bar-label">{r.label}</span>
            <span className="thinbar">
              <span className="seg seg-positive" style={{ flexGrow: r.positive }} />
              <span className="seg seg-neutral" style={{ flexGrow: neutral }} />
              <span className="seg seg-negative" style={{ flexGrow: r.negative }} />
            </span>
            <span className="share-value">{(r.positive * 100).toFixed(0)}%</span>
          </div>
        );
      })}
      {hover && (
        <Tooltip x={hover.x} y={hover.y}>
          <strong>{rows[hover.i].label}</strong>
          <div>{(rows[hover.i].positive * 100).toFixed(1)}% positive</div>
          <div>{(rows[hover.i].negative * 100).toFixed(1)}% negative</div>
          {rows[hover.i].note && <div className="muted">{rows[hover.i].note}</div>}
        </Tooltip>
      )}
      <Legend items={[{ key: "positive", label: "Positive" }, { key: "neutral", label: "Neutral" }, { key: "negative", label: "Negative" }]} />
    </div>
  );
}

export const ASPECT_LABELS: Record<string, string> = {
  instructor: "Instructor",
  explanations: "Clarity of explanations",
  content: "Course content",
  assignments: "Assignments & quizzes",
  pace_difficulty: "Pace & difficulty",
  practical_value: "Practical value",
  platform_technical: "Platform & technical",
  certificate_cost: "Certificate & cost",
  workload: "Workload",
};
