import type { ForecastSeries } from "./types";

export interface SeriesRow {
  week: string;
  units: number | null;
  yhat: number | null;
  range: [number, number] | null;
}
/** History and forecast on one time axis. The two are never joined by a line: the gap is the point where data ends. */
export function joinSeries(d: ForecastSeries): SeriesRow[] {
  return [
    ...d.history.map((h) => ({ week: h.week, units: h.units, yhat: null, range: null })),
    ...d.forecast.map((f): SeriesRow => ({ week: f.week, units: null, yhat: f.yhat, range: [f.yhat_lower, f.yhat_upper] })),
  ];
}
