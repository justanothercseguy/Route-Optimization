import { money } from "../lib/money.js";
import { memo, useMemo, useState } from "react";
import { colorOf, isDelivered, minutesToClock } from "../lib/orders.js";


export function FleetStatus({ result, states, vehicles, focus, setFocus }) {
  const n = (...kinds) => states.filter((s) => kinds.includes(s.kind)).length;
  const facts = [["Out delivering", n("driving", "waiting", "delivering")], ["Loading", n("loading")], ["Finished", n("finished")],
    ["Not needed", Math.max(0, vehicles - result.routes.length)]];
  return (
    <section className="card">
      <div className="row between wrap"><h2>Scooters</h2>
        <div className="row wrap small muted" style={{ gap: 16 }}>{facts.filter(([l, v]) => v || l !== "Not needed").map(([l, v]) =>
          <span key={l}>{l} <b className="num" style={{ color: "var(--ink)" }}>{v}</b></span>)}</div></div>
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

export function Overview({ result, delivered, lateSoFar, clock }) {
  const total = result.routes.reduce((a, r) => a + r.stops.length, 0);
  const onTime = delivered ? Math.round((100 * (delivered - lateSoFar)) / delivered) : null;
  const finish = result.routes.reduce((a, r) => (r.return_min > a.return_min ? r : a), result.routes[0]);
  const left = [["Deliveries", total], ["Trips", result.trips], ["Scooters", result.routes.length], ["Distance", `${result.total_km} km`]];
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

export function Efficiency({ result, baseline, t, dayStart }) {
  const same = baseline && baseline.undelivered === result.unassigned.length;
  const max = baseline ? Math.max(baseline.total_km, result.total_km) : 1;
  const saved = same ? baseline.total_km - result.total_km : 0;
  const bars = baseline && [["This plan", result.total_km, "var(--accent)"], ["Always going to the nearest stop", baseline.total_km, "var(--muted)"]];
  return (
    <section className="card">
      <h2 style={{ marginBottom: 10 }}>Route efficiency</h2>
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
          {!same && <p className="muted small">The nearest-stop way leaves out {baseline.undelivered} orders and this plan leaves out {result.unassigned.length}, so the distances can't be compared directly.</p>}
        </>
      )}
    </section>
  );
}

// rates: what the owner filled in for this currency. Prices differ per country, so there is no
// made-up petrol price: without one the panel asks for it.
export function Costs({ result, baseline, rates, setRates, currency }) {
  const deliveries = result.routes.reduce((a, r) => a + r.stops.length, 0);
  const perKm = rates.petrol / Math.max(1, rates.mileage);
  const fuel = result.total_km * perKm;
  const pay = rates.pay * result.routes.length;
  const same = baseline && baseline.undelivered === result.unassigned.length;
  const saved = same ? (baseline.total_km - result.total_km) * perKm : 0;
  const set = (k) => (e) => setRates({ ...rates, [k]: Math.max(0, +e.target.value || 0) });
  const show = (x) => money(x, currency, x < 20 && currency !== "INR" ? undefined : 0);
  const inputs = (
    <div className="two" style={{ gap: "8px 10px", marginTop: 8 }}>
      <label className="field">Petrol ({currency}/litre)<input className="input" type="number" min="0" step="any" value={rates.petrol || ""} onChange={set("petrol")} /></label>
      <label className="field">Scooter km/litre<input className="input" type="number" min="1" value={rates.mileage} onChange={set("mileage")} /></label>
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
