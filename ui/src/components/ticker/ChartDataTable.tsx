// SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
// Copyright 2026 Serverless Ventures LLC
import { tableCaption, tableColumns, tableRows, type ChartModel } from "../../lib/chart/model";
import type { OverlayId } from "../../lib/chart/overlays";

type Props = { model: ChartModel; visible: ReadonlySet<OverlayId> };

/** DESIGN 6.2: the chart as a real table, newest session first, with each visible overlay. */
export function ChartDataTable({ model, visible }: Props) {
  const columns = tableColumns(visible);
  const rows = tableRows(model, visible);
  return (
    <div className="chart-table" tabIndex={0} role="group" aria-label="Chart data table, scrollable">
      <table className="ticker-table">
        <caption>{tableCaption(model)}</caption>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} scope="col" className={c.numeric ? "num" : undefined}>
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row["date"]}>
              {columns.map((c) =>
                c.key === "date" ? (
                  <th key={c.key} scope="row" className="mono">
                    {row[c.key]}
                  </th>
                ) : (
                  <td key={c.key} className={c.numeric ? "num mono" : undefined}>
                    {row[c.key]}
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
