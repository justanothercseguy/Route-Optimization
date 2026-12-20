const BASE = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

async function call(path, options = {}) {
  const res = await fetch(BASE + path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const text = await res.text();
  const body = text ? JSON.parse(text) : null;
  if (!res.ok) {
    const detail = body?.detail;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail ?? body));
  }
  return body;
}

export const api = {
  health: () => call("/health"),
  plan: (plan) => call("/plan", { method: "POST", body: JSON.stringify(plan) }),
  compare: (plan, algos) => call("/compare", { method: "POST", body: JSON.stringify({ plan, algos }) }),
  reoptimize: (runId, body) =>
    call(`/runs/${runId}/reoptimize`, { method: "POST", body: JSON.stringify(body) }),
  amazonRoutes: () => call("/amazon/routes"),
  amazonSummary: () => call("/amazon/summary"),
  amazonCompare: (id) => call(`/amazon/routes/${id}/compare`),
  runs: () => call("/runs"),
  run: (id) => call(`/runs/${id}`),
  // near: the kitchens as [[lat, lon], ...]; addresses are looked for around them first
  localities: (q, near) => call(`/localities?q=${encodeURIComponent(q)}${near?.[0] ? `&lat=${near[0][0]}&lon=${near[0][1]}` : ""}`),
  geocode: (address, near = [], anywhere = false) => call("/geocode", { method: "POST", body: JSON.stringify({ address, near, anywhere }) }),
  prepareArea: (kitchens, orders) => call("/areas/prepare", { method: "POST", body: JSON.stringify({ kitchens, orders }) }),
  snapToRoads: (points) => call("/roads/snap", { method: "POST", body: JSON.stringify({ points }) }),
  nearestRoad: (lat, lon) => call(`/roads/nearest?lat=${lat}&lon=${lon}`),
  addRoadEvent: (body) => call("/roads/events", { method: "POST", body: JSON.stringify(body) }),
  roadEvents: () => call("/roads/events"),
  removeRoadEvent: (id) => call(`/roads/events/${id}`, { method: "DELETE" }),
  replanLive: (runId, body) => call(`/runs/${runId}/replan_live`, { method: "POST", body: JSON.stringify(body) }),
  actuals: (runId, body) => call(`/runs/${runId}/actuals`, { method: "POST", body: JSON.stringify(body) }),
  confirmLocation: (body) => call("/geocode/confirm", { method: "POST", body: JSON.stringify(body) }),
};
