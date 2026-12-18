import { useState } from "react";
import { api } from "../lib/api.js";
import AddressField from "./AddressField.jsx";

// Add a new order, or change one (when `order` is given). The pin on the map is `pending`
// and can be dragged. Saving remembers the exact spot and the spelling for next time.
export default function OrderForm({ order, pending, setPending, onSave, saveLabel, busy, near }) {
  const [f, setF] = useState(() => ({
    name: order?.name ?? "", address: order?.address ?? "", demand: order?.demand ?? 1,
    window_start: order?.window_start ?? "", window_end: order?.window_end ?? "", service_min: order?.service_min ?? 3,
  }));
  const [found, setFound] = useState(null);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  // A new address was typed but not looked up, and the pin is still at the old place.
  const unplaced = order && f.address !== (order.address ?? "") && !found && pending?.lat === order.lat && pending?.lon === order.lon;
  const badTime = f.window_start && f.window_end && f.window_start >= f.window_end;

  const onFound = (r) => {
    setFound(r);
    if (r) { setPending({ lat: r.lat, lon: r.lon }); setF((x) => ({ ...x, address: r.corrected_address })); }
    else if (!order) setPending(null); // while changing an order its old pin stays until a new one is found
  };
  const save = () => {
    const id = order?.id ?? `O${Date.now() % 100000000}`;
    const at = { lat: +pending.lat.toFixed(6), lon: +pending.lon.toFixed(6) };
    if (f.address && (found || !order || at.lat !== order.lat || at.lon !== order.lon))
      api.confirmLocation({ address: f.address, ...at, locality: found?.locality || null }).catch(() => {});
    onSave({ id, ...at, name: f.name || `Order ${id}`, address: f.address, demand: Math.max(1, +f.demand || 1),
      window_start: f.window_start || null, window_end: f.window_end || null, service_min: Math.max(0, +f.service_min || 0) });
  };
  const input = (label, k, type, min) => (
    <label className="field">{label}<input className="input" type={type} min={min} value={f[k]} onChange={set(k)} /></label>);
  return (
    <>
      <AddressField label="Delivery address" near={near} value={f.address} onChange={(address) => setF((x) => ({ ...x, address }))} onFound={onFound} />
      {pending && (
        <>
          <div className="two" style={{ gap: "10px 12px" }}>
            {input("Customer", "name", "text")}{input("Boxes", "demand", "number", 1)}
            {input("Not before", "window_start", "time")}{input("Not after", "window_end", "time")}
            {input("Minutes at the door", "service_min", "number", 0)}
          </div>
          {badTime && <p className="bad small" style={{ marginTop: 8 }}>"Not after" must be later than "Not before".</p>}
          {unplaced && <p className="warn small" style={{ marginTop: 8 }}>Press "Find on map" first, or move the pin to the new address.</p>}
          <button onClick={save} disabled={busy || badTime || unplaced} className="btn go big" style={{ marginTop: 12 }}>{saveLabel}</button>
        </>
      )}
    </>
  );
}
