import { useState } from "react";
import Icon from "./Icons.jsx";
import { colorOf, vehicleOfPlan } from "../lib/orders.js";

const clockNow = () => new Date().toTimeString().slice(0, 5);
const mapsLink = (s) => `https://www.google.com/maps/dir/?api=1&destination=${s.lat},${s.lon}`;
const slot = (s) => (s.window[0] || s.window[1] ? `Promised ${s.window[0] ?? "any time"} to ${s.window[1] ?? "any time"}` : "Any time");

// The phone screen for one driver: the next stop in big type, then the whole day by trip.
export default function DriverView({ result, driver, setDriver, onCancel, onReportBlocked, onSendTimes }) {
  const [done, setDone] = useState({}); // order id -> "HH:MM" tapped by the driver
  if (!result) return <section className="card driver"><h2>No routes yet</h2><p className="muted">Plan the day on the dashboard first. Each driver's stops then show up here.</p></section>;
  const k = Math.min(driver, result.routes.length - 1);
  const r = result.routes[k];
  if (!r) return <section className="card driver"><p className="muted">No stops were planned.</p></section>;
  const nextIndex = r.stops.findIndex((s) => !done[s.id]);
  const next = r.stops[nextIndex];
  const finished = r.stops.filter((s) => done[s.id]).length;
  const reloadNow = next && finished > 0 && r.reloads?.find((x) => x.before_stop === nextIndex);
  const mark = (s) => setDone((d) => { const n = { ...d }; if (n[s.id]) delete n[s.id]; else n[s.id] = clockNow(); return n; });
  return (
    <div className="driver stack">
      <div className="chips no-print">
        {result.routes.map((x, i) => (
          <button key={i} className={`chip ${i === k ? "on" : ""}`} onClick={() => setDriver(i)}>
            <span className="badge" style={{ background: colorOf(i), width: 20, height: 20, fontSize: 11 }}>{i + 1}</span>{x.stops.length} stops
          </button>
        ))}
      </div>
      {next ? (
        <section className="next no-print">
          {reloadNow && <p className="warn" style={{ marginBottom: 10 }}><b>First go back to the kitchen</b> and load trip {next.trip}. Leave at {reloadNow.leave}.</p>}
          <div className="muted">Next stop, {nextIndex + 1} of {r.stops.length}</div>
          <h2>{next.name}</h2>
          {next.address && <p>{next.address}</p>}
          <p className="muted">Arrive {next.arrival}. {slot(next)}. {next.demand} {next.demand === 1 ? "box" : "boxes"}.</p>
          <div className="row" style={{ marginTop: 14 }}>
            <a className="btn big" target="_blank" rel="noreferrer" href={mapsLink(next)}><Icon name="pin" size={18} />Navigate</a>
            <button className="btn go big" onClick={() => mark(next)}><Icon name="check" size={18} />Delivered</button>
          </div>
        </section>
      ) : <section className="next no-print"><h2>All done</h2><p>Every stop is delivered. Head back to the kitchen.</p></section>}
      <div className="row wrap no-print">
        <button className="btn" onClick={() => onReportBlocked(k)}><Icon name="block" size={18} />Road is blocked here</button>
        <button className="btn" onClick={() => window.print()}>Print this list</button>
        {finished > 0 && <button className="btn" onClick={() => onSendTimes(k, done)}>Send my {finished} delivery times</button>}
      </div>
      <section className="card">
        <div className="row between wrap"><h2>{vehicleOfPlan(result.plan).one} {k + 1}{result.kitchens?.length > 1 ? `, ${r.kitchen_name}` : ""}</h2>
          <span className="muted small">Leave {r.start}, back {r.return}. {r.trips} {r.trips === 1 ? "trip" : "trips"}, {r.distance_km} km</span></div>
        {r.stops.map((s, i) => {
          const reload = r.reloads?.find((x) => x.before_stop === i);
          return (
            <div key={s.id}>
              {reload && <div className="row" style={{ padding: "14px 0 6px", color: "var(--accent)" }}><Icon name="kitchen" size={18} />
                <b>Reload at the kitchen, {reload.arrival} to {reload.leave}. Trip {s.trip}</b></div>}
              <div className={`stop ${done[s.id] ? "past" : ""}`}>
                <span className="badge" style={{ background: colorOf(k) }}>{i + 1}</span>
                <div style={{ flex: 1, minWidth: 0 }}><b>{s.name}</b> {s.late && <span className="tag no">Will be late</span>}
                  {s.address && <div className="small">{s.address}</div>}
                  <div className="muted small">Arrive {s.arrival}{s.service_start !== s.arrival ? `, wait until ${s.service_start}` : ""}. {slot(s)}. {s.demand} {s.demand === 1 ? "box" : "boxes"}</div></div>
                <div className="stack no-print" style={{ gap: 4, alignItems: "flex-end" }}>
                  <button className="btn sm" onClick={() => mark(s)}>{done[s.id] ? `Done ${done[s.id]}` : "Delivered"}</button>
                  {!done[s.id] && <button className="small muted" onClick={() => window.confirm(`Cancel the order for ${s.name}?`) && onCancel(s.id)}>Cancel order</button>}
                </div>
              </div>
            </div>
          );
        })}
      </section>
    </div>
  );
}
