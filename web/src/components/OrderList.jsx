import { memo, useMemo, useState } from "react";
import Icon from "./Icons.jsx";
import { colorOf, isDelivered } from "../lib/orders.js";

const FILTERS = [["all", "All"], ["move", "On the way"], ["plan", "Scheduled"], ["ok", "Delivered"], ["no", "Doesn't fit"]];
const REASON = {
  no_time: "No vehicle has time for it before the shift ends", too_big: "More boxes than one vehicle carries",
  unreachable: "Can't be reached inside its time slot",
  outside_shift: "Its delivery time is outside the shift",
};

// Where each order is at plan time t. "On the way" = its trip has left the kitchen.
function statusOf(at, t) {
  if (!at) return { key: "no", label: "Doesn't fit", pct: 0 };
  if (isDelivered(at.s, t)) return { key: "ok", label: at.s.late ? "Delivered late" : "Delivered", pct: 100 };
  if (t > at.leave) return { key: "move", label: "On the way", pct: Math.min(100, (100 * (t - at.leave)) / Math.max(1, at.s.arrival_min - at.leave)) };
  return { key: "plan", label: "Scheduled", pct: 0 };
}

export default memo(function OrderList({ result, orders, stops, t, onEdit }) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [limit, setLimit] = useState(40);
  const reasons = useMemo(() => new Map(result.unassigned.map((u) => [u.id, u.reason])), [result]);
  const rows = orders.filter((o) => stops.has(o.id) || reasons.has(o.id)).map((o) => {
    const at = stops.get(o.id);
    return { o, at, st: statusOf(at, t) };
  });
  const count = (k) => (k === "all" ? rows.length : rows.filter((r) => r.st.key === k).length);
  const rank = { no: 0, move: 1, plan: 2, ok: 3 };
  const q = query.trim().toLowerCase();
  const shown = rows
    .filter((r) => (filter === "all" || r.st.key === filter) && (!q || `${r.o.id} ${r.o.name} ${r.o.address}`.toLowerCase().includes(q)))
    .sort((a, b) => rank[a.st.key] - rank[b.st.key] || (a.at?.s.arrival_min ?? 0) - (b.at?.s.arrival_min ?? 0));
  return (
    <>
      <h2>Order tracking</h2>
      <p className="muted small">Click a customer to change the name, address, boxes or time.</p>
      <div className="relative" style={{ margin: "10px 0" }}>
        <span className="muted" style={{ position: "absolute", left: 10, top: 14 }}><Icon name="search" size={16} /></span>
        <input className="input" style={{ paddingLeft: 34 }} placeholder="Search name, address or number" aria-label="Search orders"
          value={query} onChange={(e) => setQuery(e.target.value)} />
      </div>
      <div className="chips">
        {FILTERS.filter(([k]) => k === "all" || count(k)).map(([k, l]) => (
          <button key={k} className={`chip ${filter === k ? "on" : ""}`} onClick={() => setFilter(k)}>{l} <span className="num">{count(k)}</span></button>
        ))}
      </div>
      <div className="orders">
        {shown.slice(0, limit).map(({ o, at, st }) => (
          <button key={o.id} className="order" title="Click to change this customer" onClick={() => onEdit(o.id)}>
            <div className="row between"><b>{o.name}</b><span className={`tag ${st.key}`}>{st.label}</span></div>
            {at ? (
              <>
                <div className="muted small" style={{ margin: "3px 0 9px" }}>
                  {o.window_start ? `Promised ${o.window_start} to ${o.window_end ?? "any time"}` : "Any time"}, arrives <b className="num" style={{ color: "var(--ink)" }}>{at.s.service_start}</b>
                </div>
                {o.address && <div className="small" style={{ margin: "-6px 0 9px" }}>{o.address}</div>}
                <div className="row"><span className="badge" style={{ background: colorOf(at.k), width: 20, height: 20, fontSize: 11 }}>{at.k + 1}</span>
                  <span className="track"><i style={{ width: `${st.pct}%`, background: st.key === "ok" ? "var(--muted)" : undefined }} /></span>
                  <span className="muted small">trip {at.s.trip}</span></div>
              </>
            ) : <div className="muted small" style={{ marginTop: 3 }}>{REASON[reasons.get(o.id)]}{o.window_start ? ` (promised ${o.window_start} to ${o.window_end ?? "any time"})` : ""}</div>}
          </button>
        ))}
        {shown.length > limit && <button className="btn" onClick={() => setLimit(limit + 100)}>Show more ({shown.length - limit})</button>}
        {shown.length === 0 && <p className="muted">No orders match.</p>}
      </div>
    </>
  );
});
