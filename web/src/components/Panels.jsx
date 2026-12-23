import { money } from "../lib/money.js";
import { memo, useMemo, useState } from "react";
import { colorOf, isDelivered, minutesToClock } from "../lib/orders.js";


export function FleetStatus({ veh, result, states, vehicles, focus, setFocus }) {
  const n = (...kinds) => states.filter((s) => kinds.includes(s.kind)).length;
  const facts = [["Out delivering", n("driving", "waiting", "delivering")], ["Loading", n("loading")], ["Finished", n("finished")],
    ["Not needed", Math.max(0, vehicles - result.routes.length)]];
  return (
    <section className="card">
      <div className="row between wrap"><h2>{veh.one === "Vehicle" ? "Vehicles" : veh.many.replace(/^./, (c) => c.toUpperCase())}</h2>
        <div className="row wrap small muted" style={{ gap: 16 }}>{facts.filter(([l, v]) => v || l !== "Not needed").map(([l, v]) =>
          <span key={l}>{l} <b className="num" style={{ color: "var(--ink)" }}>{v}</b></span>)}</div></div>
      <FleetReason veh={veh} result={result} vehicles={vehicles} />
      <div className="fleet" style={{ marginTop: 10 }}>
        {result.routes.map((r, k) => (
          <button key={k} className={focus === k ? "on" : ""} onClick={() => setFocus(focus === k ? null : k)}>
            <span className="badge" style={{ background: colorOf(k) }}>{k + 1}</span>
            <span><b>{states[k].status}</b><br /><span className="muted small">{r.trips > 1 ? `Trip ${states[k].trip} of ${r.trips}, ` : ""}back at {r.return}</span></span>
            <span className="track"><i style={{ width: `${(100 * states[k].done) / Math.max(1, r.stops.length)}%`, background: colorOf(k) }} /></span>
            <span className="num small" style={{ textAlign: "right" }}>{states[k].done}/{r.stops.length}<br /><span className="muted">{r.distance_km} km</span></span>
          </button>
        ))}
      </div>
    </section>
  );
}

// Why this many vehicles: the plan uses at most the number available, and only as many as it needs.
function FleetReason({ veh, result, vehicles }) {
  const used = result.routes.length, spare = vehicles - used;
  const total = result.routes.reduce((a, r) => a + r.stops.length, 0);
  const word = (n) => (n === 1 ? veh.one.toLowerCase() : veh.many);
  if (spare <= 0) return null;
  if (result.unassigned.length === 0)
    return <p className="muted small" style={{ marginTop: 6 }}>{used} of {vehicles} {veh.many} used: {used} {used === 1 ? "was" : "were"} enough to deliver all {total} orders inside their time slots, so the other {spare} {spare === 1 ? "stays" : "stay"} at the kitchen. The plan looks for the shortest total distance that gets every order there on time, and here that needed only {used} (less fuel and fewer drivers).</p>;
  return <p className="muted small" style={{ marginTop: 6 }}>{used} of {vehicles} {veh.many} used. The {spare} spare {word(spare)} could not take the {result.unassigned.length} orders that don't fit either: see the reasons next to those orders.</p>;
}

export function Overview({ veh, result, delivered, lateSoFar, clock }) {
  const total = result.routes.reduce((a, r) => a + r.stops.length, 0);
  const onTime = delivered ? Math.round((100 * (delivered - lateSoFar)) / delivered) : null;
  const finish = result.routes.reduce((a, r) => (r.return_min > a.return_min ? r : a), result.routes[0]);
  const left = [["Deliveries", total], ["Trips", result.trips], [veh.one === "Vehicle" ? "Vehicles" : veh.many.replace(/^./, (c) => c.toUpperCase()), result.routes.length], ["Distance", `${result.total_km} km`]];
  const right = [["Delivered", delivered], ["On time", onTime == null ? "–" : `${onTime}%`], ["Still to go", total - delivered], ["All back", finish.return]];
  return (
    <section className="card">
      <h2>Today's overview</h2>
      <div className="two small" style={{ marginTop: 10 }}>
        <div><b>Planned</b>{left.map(([k, v]) => <div className="kv" key={k}><span className="muted">{k}</span><b className="num">{v}</b></div>)}</div>
        <div><b>By {clock}</b>{right.map(([k, v]) => <div className="kv" key={k}><span className="muted">{k}</span><b className="num">{v}</b></div>)}</div>
      </div>
      {result.unassigned.length > 0 && <p className="bad small" style={{ marginTop: 8 }}>{result.unassigned.length} orders don't fit today</p>}
    </section>
  );
}

// Deliveries completed through the day (from the plan), with a crosshair on hover.
const DayCurve = memo(function DayCurve({ result, t, dayStart }) {
  const [hover, setHover] = useState(null);
  const W = 250, H = 84;
  const { times, end, path } = useMemo(() => {
    const times = result.routes.flatMap((r) => r.stops.map((s) => s.start_min + s.service_min)).sort((a, b) => a - b);
    const end = Math.max(...result.routes.map((r) => r.return_min), 1);
    const pts = times.map((x, i) => `${((x / end) * W).toFixed(1)},${(H - ((i + 1) / times.length) * (H - 8)).toFixed(1)}`);
    return { times, end, path: `M0,${H} L${pts.join(" L")} L${W},8` };
  }, [result]);
  const x = hover ?? t;
  const done = times.filter((v) => v <= x).length;
  const cx = (Math.min(x, end) / end) * W, cy = H - (done / times.length) * (H - 8);
  return (
    <div>
      <div className="row between small"><span className="muted">Deliveries done</span><b className="num">{done} by {minutesToClock(dayStart, Math.min(x, end))}</b></div>
      <svg viewBox={`0 0 ${W} ${H + 4}`} width="100%" role="img" aria-label={`${done} of ${times.length} deliveries done`} style={{ display: "block", marginTop: 6, touchAction: "none" }}
        onPointerMove={(e) => { const b = e.currentTarget.getBoundingClientRect(); setHover(Math.max(0, ((e.clientX - b.left) / b.width) * end)); }}
        onPointerLeave={() => setHover(null)}>
        <path d={`${path} L${W},${H} Z`} fill="var(--accent)" opacity=".12" />
        <path d={path} fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinejoin="round" />
        <line x1="0" x2={W} y1={H} y2={H} stroke="var(--line)" />
        <line x1={cx} x2={cx} y1="0" y2={H} stroke="var(--muted)" strokeWidth="1" />
        <circle cx={cx} cy={cy} r="4.5" fill="var(--accent)" stroke="var(--panel)" strokeWidth="2" />
      </svg>
      <div className="row between muted small num"><span>{dayStart}</span><span>{minutesToClock(dayStart, end)}</span></div>
    </div>
  );
});

export function Efficiency({ result, baseline, ortools, t, dayStart }) {
  // The comparisons keep every promised time, so they are measured against this plan before
  // any late extra trips were added (on_time_plan); the late trips are reported separately.
  const mine = result.on_time_plan ?? { total_km: result.total_km, undelivered: result.unassigned.length };
  const lateTrips = !result.live && result.late_stops > 0 && mine.total_km !== result.total_km;
  const same = baseline && baseline.undelivered === mine.undelivered;
  const orOk = ortools && !ortools.failed;
  const max = baseline ? Math.max(baseline.total_km, mine.total_km, orOk ? ortools.total_km : 0) : 1;
  const saved = same ? baseline.total_km - mine.total_km : 0;
  const bars = baseline && [[lateTrips ? "This plan, on-time deliveries only" : "This plan", mine.total_km, "var(--accent)"], ["Always going to the nearest stop", baseline.total_km, "var(--muted)"],
    ...(orOk ? [["Google OR-Tools, same orders and time limit", ortools.total_km, "var(--muted)"]] : [])];
  const orDiff = orOk ? ortools.total_km - mine.total_km : 0;
  const c = result.checks;
  return (
    <section className="card">
      <h2 style={{ marginBottom: 10 }}>Route efficiency</h2>
      {c && <p className={`small ${c.engine_errors.length || c.python_errors.length ? "bad" : "good"}`} style={{ marginBottom: 8 }}>
        {c.engine_errors.length || c.python_errors.length
          ? `Plan check found problems: ${[...c.engine_errors, ...c.python_errors].slice(0, 2).join("; ")}`
          : `Checked twice: the route engine's own checker${c.python_ran ? " and a separate Python checker" : ""} replayed every vehicle's day (times, boxes, reloads, shift end). No problems.`}</p>}
      <DayCurve result={result} t={t} dayStart={dayStart} />
      <div className="rule" />
      {!baseline ? <p className="muted small">Comparing with the usual way of driving…</p> : (
        <>
          {bars.map(([l, km, c]) => (
            <div key={l} style={{ marginBottom: 9 }}>
              <div className="row between small"><span className="muted">{l}</span><b className="num">{km} km</b></div>
              <div style={{ height: 8, width: `${(100 * km) / max}%`, background: c, borderRadius: "0 4px 4px 0", marginTop: 3 }} />
            </div>
          ))}
          {saved > 0.05 && <b className="good small">{saved.toFixed(1)} km shorter ({Math.round((100 * saved) / baseline.total_km)}%)</b>}
          {!same && <p className="muted small">The nearest-stop way leaves out {baseline.undelivered} orders and this plan leaves out {mine.undelivered}, so the distances can't be compared directly.</p>}
          {lateTrips && <p className="muted small">All three keep every promised time. This plan then adds extra trips for the {result.late_stops} late order{result.late_stops > 1 ? "s" : ""} ({(result.total_km - mine.total_km).toFixed(1)} km more, {result.total_km} km in all), which the other two would simply leave out.</p>}
          {result.road_events?.length > 0 && <p className="muted small">With {result.road_events.length} road change{result.road_events.length > 1 ? "s" : ""} on the map. A blocked road changes these distances only if a route used it; a slow road changes driving time, not distance, so the km stay the same unless a route switches streets.{result.live ? " The two comparisons plan the whole day again knowing the road changes from the start, while this plan was changed mid-day." : ""}</p>}
          {!ortools && <p className="muted small">Asking Google OR-Tools for its plan…</p>}
          {ortools?.failed && <p className="muted small">The OR-Tools comparison didn't run.</p>}
          {orOk && (ortools.undelivered !== mine.undelivered
            ? <p className="muted small">On time, OR-Tools leaves out {ortools.undelivered} orders and this plan {mine.undelivered}, so compare delivered orders first.</p>
            : <p className="small">{Math.abs(orDiff) < 0.05 ? "Same distance as OR-Tools." : orDiff > 0 ? `${orDiff.toFixed(1)} km shorter than OR-Tools.` : `OR-Tools found a plan ${(-orDiff).toFixed(1)} km shorter.`}</p>)}
        </>
      )}
    </section>
  );
}

// rates: what the owner filled in for this currency. Prices differ per country, so there is no
// made-up petrol price: without one the panel asks for it.
export function Costs({ veh, result, baseline, rates, setRates, currency }) {
  const deliveries = result.routes.reduce((a, r) => a + r.stops.length, 0);
  const perKm = veh.fuel ? rates.petrol / Math.max(1, rates.mileage) : 0;
  const fuel = result.total_km * perKm;
  const pay = rates.pay * result.routes.length;
  const same = baseline && baseline.undelivered === result.unassigned.length;
  const saved = same ? (baseline.total_km - result.total_km) * perKm : 0;
  const set = (k) => (e) => setRates({ ...rates, [k]: Math.max(0, +e.target.value || 0) });
  const show = (x) => money(x, currency, x < 20 && currency !== "INR" ? undefined : 0);
  const inputs = (
    <div className="two" style={{ gap: "8px 10px", marginTop: 8 }}>
      <label className="field">Petrol ({currency}/litre)<input className="input" type="number" min="0" step="any" value={rates.petrol || ""} onChange={set("petrol")} /></label>
      <label className="field">{veh.one} km/litre<input className="input" type="number" min="1" value={rates.mileage} onChange={set("mileage")} /></label>
      <label className="field">Pay per driver ({currency}/day)<input className="input" type="number" min="0" value={rates.pay} onChange={set("pay")} /></label>
    </div>
  );
  return (
    <section className="card">
      <h2>Daily costs</h2>
      {rates.petrol > 0 || rates.pay > 0 ? (
        <>
          <div className="lines" style={{ marginTop: 6 }}>
            {rates.petrol > 0 && <div className="kv"><span className="muted">Petrol</span><b className="num">{show(fuel)}</b></div>}
            {rates.pay > 0 && <div className="kv"><span className="muted">Driver pay</span><b className="num">{show(pay)}</b></div>}
            <div className="kv"><span className="muted">Per delivery</span><b className="num">{money((fuel + pay) / Math.max(1, deliveries), currency)}</b></div>
            {saved > 0 && rates.petrol > 0 && <div className="kv"><span className="muted">Petrol saved by planning</span><b className="num good">{show(saved)}</b></div>}
          </div>
          <details style={{ marginTop: 8 }}>
            <summary className="muted small" style={{ cursor: "pointer" }}>Estimated with {money(rates.petrol, currency)}/litre and {rates.mileage} km/litre. Change</summary>
            {inputs}
          </details>
        </>
      ) : <><p className="muted small">Fill in your petrol price to see what the day costs.</p>{inputs}</>}
    </section>
  );
}

export const deliveredIds = (result, t) => {
  const out = new Set();
  result?.routes.forEach((r) => r.stops.forEach((s) => isDelivered(s, t) && out.add(s.id)));
  return out;
};
