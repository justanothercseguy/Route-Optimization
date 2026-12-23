import { useState } from "react";
import AddressField from "./AddressField.jsx";
import OrderForm from "./OrderForm.jsx";
import { isSample, located, parseLines, VEHICLES, vehicleOf } from "../lib/orders.js";

const ALGOS = [
  ["savings+ls+rr", "Best routes (recommended)"], ["savings+ls+sa", "Annealing (older search)"],
  ["savings+ls", "Quick"], ["savings", "Savings only"],
  ["regret3", "Regret insertion only"], ["sweep", "Sweep only"], ["nn", "Nearest stop first"],
];

function Counter({ label, hint, value, min = 0, step = 1, onChange }) {
  const set = (v) => onChange(Math.max(min, v));
  return (
    <div className="counter">
      <div><b>{label}</b><div className="muted small">{hint}</div></div>
      <div className="box">
        <button onClick={() => set(value - step)} aria-label={`Fewer: ${label}`}>−</button>
        <input type="number" min={min} value={value} aria-label={label} onChange={(e) => set(Math.round(+e.target.value) || min)} />
        <button onClick={() => set(value + step)} aria-label={`More: ${label}`}>+</button>
      </div>
    </div>
  );
}

// One kitchen: name, address (typed or picked on the map) and, with several kitchens, its scooters.
function Kitchen({ kitchen, change, onMap, onRemove, scooters, setScooters, veh }) {
  const [address, setAddress] = useState(kitchen.address ?? "");
  return (
    <div style={{ borderTop: "1px solid var(--line)", padding: "12px 0 4px" }}>
      <label className="field">Kitchen name
        <input className="input" value={kitchen.name} onChange={(e) => change({ name: e.target.value })} /></label>
      <div style={{ marginTop: 10 }}>
        <AddressField label="Kitchen address" anywhere near={[[kitchen.lat, kitchen.lon]]} value={address} onChange={setAddress}
          onFound={(r) => { if (r) { setAddress(r.corrected_address); change({ lat: r.lat, lon: r.lon, address: r.corrected_address }); } }} /></div>
      <div className="row" style={{ marginBottom: 6 }}>
        <button className="link small" onClick={onMap}>Pick the spot on the map</button>
        {onRemove && <button className="link small" onClick={onRemove}>Remove this kitchen</button>}</div>
      {setScooters && <Counter label={veh.one === "Vehicle" ? "Vehicles" : veh.many[0].toUpperCase() + veh.many.slice(1)} hint={`at ${kitchen.name || "this kitchen"} (the most the plan may use)`} min={1} value={scooters} onChange={setScooters} />}
    </div>
  );
}

export function FleetPanel({ settings, setSettings, veh, onVehicleType, depot, setDepot, extra, setExtra, onMoveKitchen, onNext }) {
  const set = (k) => (v) => setSettings((s) => ({ ...s, [k]: v }));
  const onInput = (k) => (e) => set(k)(e.target.value);
  return (
    <>
      <h2>Your vehicles</h2>
      <label className="field">What do you deliver with?
        <select className="input" value={settings.vehicle_type} onChange={(e) => onVehicleType(e.target.value)}>
          {Object.entries(VEHICLES).map(([k, v]) => <option key={k} value={k}>{v.one === "Vehicle" ? "Something else" : v.one}</option>)}</select></label>
      <p className="muted small">Picking one fills in typical boxes per trip and speed. They are only starting values: change them to match your own {veh.many}.</p>
      <p className="muted small">You set how many you have; there is no other limit. The plan uses only as many as it needs, never more. A {veh.one.toLowerCase()} that runs out of boxes comes back, reloads and goes out again.</p>
      {extra.length === 0 && <Counter label={`${veh.one === "Vehicle" ? "Vehicles" : veh.many[0].toUpperCase() + veh.many.slice(1)} you have`} hint="the most the plan may use today" min={1} value={settings.vehicles} onChange={set("vehicles")} />}
      <Counter label="Boxes per trip" hint={`what one ${veh.one.toLowerCase()} carries`} min={1} value={settings.capacity} onChange={set("capacity")} />
      <Counter label="Reload time" hint="minutes at the kitchen" step={5} value={settings.reload_min} onChange={set("reload_min")} />
      <div className="two" style={{ marginTop: 6 }}>
        <label className="field">Start<input className="input" type="time" value={settings.day_start} onChange={onInput("day_start")} /></label>
        <label className="field">Back by<input className="input" type="time" value={settings.day_end} onChange={onInput("day_end")} /></label>
      </div>
      <label className="row small" style={{ marginTop: 10, alignItems: "flex-start", gap: 8 }}>
        <input type="checkbox" checked={settings.late_ok} onChange={(e) => set("late_ok")(e.target.checked)} />
        <span>If an order can't make its promised time, still deliver it late: a {veh.one.toLowerCase()} comes back, reloads and takes it on a later trip before the shift ends. Orders that can be on time stay on time.</span>
      </label>
      <h2 style={{ margin: "18px 0 10px" }}>{extra.length ? "Your kitchens" : "Your kitchen"}</h2>
      <Kitchen kitchen={depot} change={(c) => setDepot((d) => ({ ...d, ...c }))} onMap={() => onMoveKitchen(0)}
        scooters={settings.vehicles} setScooters={extra.length ? set("vehicles") : null} veh={veh} />
      {extra.map((k, i) => (
        <Kitchen key={k.key} veh={veh} kitchen={k} onMap={() => onMoveKitchen(i + 1)} scooters={k.vehicles} setScooters={(vehicles) => setExtra((x) => x.map((y, j) => (j === i ? { ...y, vehicles } : y)))}
          change={(c) => setExtra((x) => x.map((y, j) => (j === i ? { ...y, ...c } : y)))} onRemove={() => setExtra((x) => x.filter((_, j) => j !== i))} />
      ))}
      <button className="btn sm" onClick={() => { setExtra((x) => [...x, { key: Date.now(), name: `Kitchen ${x.length + 2}`, lat: depot.lat + 0.012 * (x.length + 1), lon: depot.lon, vehicles: 2 }]); onMoveKitchen(extra.length + 1); }}>+ Add another kitchen</button>
      {extra.length > 0 && <p className="muted small" style={{ marginTop: 8 }}>Each order goes to its nearest kitchen. If that one is full, the next kitchen takes it.</p>}
      <details style={{ margin: "14px 0" }}>
        <summary className="muted" style={{ cursor: "pointer" }}>More options</summary>
        <div className="two" style={{ marginTop: 10 }}>
          <label className="field">Average speed (km/h)<input className="input" type="number" min="1" value={settings.speed_kmh}
            onChange={(e) => set("speed_kmh")(Math.max(1, +e.target.value || 1))} /></label>
          <label className="field">Thinking time (s)<input className="input" type="number" min="1" max="60" value={settings.time_limit}
            onChange={(e) => set("time_limit")(Math.min(60, Math.max(1, +e.target.value || 1)))} /></label>
        </div>
        <label className="field" style={{ marginTop: 10 }}>Planning method
          <select className="input" value={settings.algo} onChange={onInput("algo")}>{ALGOS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        <label className="row small" style={{ marginTop: 10 }}>
          <input type="checkbox" checked={settings.traffic_aware} onChange={(e) => set("traffic_aware")(e.target.checked)} />
          Allow for rush hour (assumed: 8:30 to 11, and 5 to 9 pm)
        </label>
      </details>
      <button className="btn go big" onClick={onNext}>Next: orders</button>
    </>
  );
}

// Many customers at once: one line each. They are spell-checked and put on the map right away.
function PasteMany({ sample, onAddMany, busy, count }) {
  const [text, setText] = useState("");
  const [replace, setReplace] = useState(true);
  const [error, setError] = useState("");
  const lines = text.split("\n").filter((l) => l.trim()).length;
  const add = () => {
    try { onAddMany(parseLines(text), sample && replace); setText(""); setError(""); } catch (e) { setError(e.message); }
  };
  return (
    <>
      <label className="field">One customer per line
        <textarea className="input" style={{ height: 150 }} value={text} onChange={(e) => setText(e.target.value)}
          placeholder={"45 Station Road, Old Town\nMaya | 12 Park Street | 2 | 12:00-13:00"} /></label>
      <p className="muted small" style={{ margin: "6px 0" }}>Just the address is enough. You can also write: name | address | boxes | time. Copying rows from Excel works too.</p>
      {sample && <label className="row small" style={{ margin: "8px 0" }}><input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} />Replace the {count} orders already here (they include samples)</label>}
      {error && <p className="bad small" style={{ margin: "6px 0" }}>{error}</p>}
      <button className="btn go big" disabled={!lines || busy} onClick={add}>{busy ? "Finding addresses…" : lines ? `Add ${lines} and find them on the map` : "Add customers"}</button>
      {lines > 20 && <p className="muted small" style={{ marginTop: 6 }}>The free address service finds about one a second, so this takes about {Math.ceil(lines / 50)} min.</p>}
    </>
  );
}

export function OrdersPanel({ orders, onAdd, onAddMany, onEdit, onRemove, pending, setPending, csv, setCsv, onUseCsv, onSample, onClear, onFind, progress, busy, onNext, near }) {
  const [many, setMany] = useState(false);
  const missing = orders.filter((o) => !located(o)).length;
  return (
    <>
      <h2>Add customers</h2>
      <div className="chips" style={{ margin: "10px 0 12px" }}>
        {[["One at a time", false], ["Paste many", true]].map(([l, v]) => <button key={l} className={`chip ${many === v ? "on" : ""}`} onClick={() => setMany(v)}>{l}</button>)}</div>
      {many && !pending ? <PasteMany sample={isSample(orders)} count={orders.length} onAddMany={onAddMany} busy={busy} />
        : <OrderForm key={orders.length} near={near} pending={pending} setPending={setPending} onSave={onAdd} saveLabel="Add this order" busy={busy} />}
      <div className="rule" />
      <div className="row between"><h2>{orders.length} orders</h2>
        <div className="row small"><button className="link" onClick={onSample}>Load sample</button><button className="link" onClick={onClear}>Remove all</button></div>
      </div>
      {missing > 0 && (
        <button className="btn go" style={{ marginTop: 10 }} disabled={busy} onClick={onFind}>Find the {missing} missing again</button>
      )}
      {progress && <p className="muted small" style={{ marginTop: 8 }}>{progress}</p>}
      <div className="orders" style={{ maxHeight: 250, gap: 0 }}>
        {orders.slice(0, 200).map((o) => (
          <div key={o.id} className="row between" style={{ padding: "8px 0", borderBottom: "1px solid var(--line)" }}>
            <button style={{ minWidth: 0, textAlign: "left" }} title="Click to change" onClick={() => onEdit(o.id)}><b>{o.name}</b>
              <div className="muted small">{o.window_start || o.window_end ? `${o.window_start ?? "any time"} to ${o.window_end ?? "any time"}` : "Any time"}
                {o.address ? `, ${o.address}` : ""}{o.approximate && <span className="warn"> (pin is approximate)</span>}</div></button>
            <div className="row small">{!located(o) && <span className="bad">not found</span>}
              <button className="muted" aria-label={`Remove ${o.name}`} onClick={() => onRemove(o.id)}>✕</button></div>
          </div>
        ))}
        {orders.length > 200 && <p className="muted small" style={{ paddingTop: 8 }}>and {orders.length - 200} more</p>}
        {orders.length === 0 && <p className="muted" style={{ paddingTop: 8 }}>No orders yet. Type an address above, or paste a list below.</p>}
      </div>
      <details style={{ margin: "14px 0" }}>
        <summary className="muted" style={{ cursor: "pointer" }}>Use a CSV file</summary>
        <textarea className="input num" style={{ height: 130, fontSize: 12 }} value={csv} onChange={(e) => setCsv(e.target.value)} />
        <p className="muted small" style={{ margin: "6px 0" }}>First line: id,name,lat,lon,demand,window_start,window_end,service_min,address. With an address you can leave lat and lon empty.</p>
        <div className="row">
          <button className="btn sm" onClick={onUseCsv}>Use this list</button>
          <label className="btn sm" style={{ cursor: "pointer" }}>Upload CSV
            <input type="file" accept=".csv,text/csv" hidden onChange={(e) => e.target.files[0]?.text().then(setCsv)} /></label>
        </div>
      </details>
      <button className="btn go big" disabled={!orders.length} onClick={onNext}>Next: plan the day</button>
    </>
  );
}

export function PlanPanel({ settings, extra, orders, busy, mapLoading, onPlan, setStep }) {
  const boxes = orders.reduce((a, o) => a + (+o.demand || 0), 0);
  const lines = [
    [`${vehicleOf(settings.vehicle_type).one === "Vehicle" ? "Vehicles" : vehicleOf(settings.vehicle_type).many.replace(/^./, (c) => c.toUpperCase())} available`, settings.vehicles + extra.reduce((a, k) => a + k.vehicles, 0), 1], ...(extra.length ? [["Kitchens", extra.length + 1, 1]] : []), ["Boxes per trip", settings.capacity, 1], ["Shift", `${settings.day_start} to ${settings.day_end}`, 1],
    ["Orders", orders.length, 2], ["Boxes to deliver", boxes, 2],
  ];
  return (
    <>
      <h2>Ready to plan?</h2>
      <div className="lines" style={{ margin: "10px 0 16px" }}>
        {lines.map(([k, v, step]) => <div className="kv" key={k}><span className="muted">{k}</span>
          <span><b>{v}</b> <button className="link small" onClick={() => setStep(step)}>change</button></span></div>)}
      </div>
      <button className="btn go big" disabled={busy || !orders.length} onClick={onPlan}>{busy ? (mapLoading ? "Waiting for the street map…" : "Finding the best routes…") : "Plan my routes"}</button>
      {busy && orders.length > 300 && <p className="muted small" style={{ marginTop: 8 }}>With this many orders it can take about half a minute.</p>}
    </>
  );
}
