const REPORT_URL =
  "https://gist.githubusercontent.com/bhoy-troy/4f588062cf7b7086db1a3b53f7b1ab68/raw/report-cache.json";

let _cached = null;

export async function fetchReport() {
  if (_cached) return _cached;
  const resp = await fetch(REPORT_URL);
  if (!resp.ok) throw new Error(`Report failed: ${resp.status}`);
  _cached = await resp.json();
  return _cached;
}

export function clearCache() {
  _cached = null;
}
