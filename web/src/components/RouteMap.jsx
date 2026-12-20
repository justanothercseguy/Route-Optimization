import { memo, useEffect, useMemo } from "react";
import L from "leaflet";
import { CircleMarker, MapContainer, Marker, Polyline, Popup, TileLayer, useMap, useMapEvents } from "react-leaflet";
import { colorOf, located } from "../lib/orders.js";

// Leaflet can ask for one more redraw after the map was closed, when its canvas is already gone.
const redraw = L.Canvas.prototype._redraw;
L.Canvas.include({ _redraw() { if (this._ctx) redraw.call(this); } });

function homeIcon(label) {
  const el = document.createElement("div"); // textContent, so a kitchen's name can't inject HTML
  el.className = "kitchen";
  el.textContent = label;
  return L.divIcon({ className: "", html: el, iconSize: [0, 0] });
}
const pinIcon = L.divIcon({
  className: "", iconSize: [30, 38], iconAnchor: [15, 36],
  html: '<svg width="30" height="38" viewBox="0 0 24 30"><path d="M12 29s10-10 10-17A10 10 0 0 0 2 12c0 7 10 17 10 17z" fill="#ff8a2a" stroke="#fff" stroke-width="2"/><circle cx="12" cy="12" r="3.5" fill="#fff"/></svg>',
});
const scooterIcon = (color, n) => L.divIcon({
  className: "", iconSize: [30, 30], iconAnchor: [15, 15],
  html: `<div class="scooter" style="background:${color};box-shadow:0 0 0 6px ${color}44,0 0 22px ${color}">${n}</div>`,
});

// A clear sign on a blocked (red, no-entry) or slow (amber, "!") road, at the middle of the street piece.
const roadIcon = (closed) => L.divIcon({
  className: "", iconSize: [26, 26], iconAnchor: [13, 13],
  html: `<div style="width:26px;height:26px;border-radius:50%;background:${closed ? "#e02424" : "#f5b83d"};border:3px solid #fff;box-shadow:0 1px 6px #0008;display:grid;place-items:center;color:${closed ? "#fff" : "#000"};font:700 15px/1 sans-serif">${closed ? "&#8212;" : "!"}</div>`,
});

function Clicks({ onClick }) {
  useMapEvents({ click: (e) => onClick(e.latlng) });
  return null;
}
function Fit({ points }) {
  const map = useMap();
  useEffect(() => {
    if (points.length > 1) map.fitBounds(points, { padding: [30, 30] });
  }, [JSON.stringify(points)]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { // the card can change size (phone layout, panels opening)
    const ro = new ResizeObserver(() => map.invalidateSize());
    ro.observe(map.getContainer());
    return () => ro.disconnect();
  }, [map]);
  return null;
}

// Drawn separately and memoised: with 1000 orders it must not re-render on every animation frame.
const Lines = memo(function Lines({ result, focus, colors }) {
  return result?.routes.map((r, k) => {
    const dim = focus != null && focus !== k;
    const color = colors?.[k] ?? colorOf(k);
    const dashArray = r.geometry === "straight" ? "6 6" : null;
    return [
      !dim && <Polyline key={`g${k}`} positions={r.legs} pathOptions={{ color, weight: 11, opacity: 0.18 }} interactive={false} />,
      <Polyline key={`l${k}`} positions={r.legs} pathOptions={{ color, weight: 3.5, opacity: dim ? 0.15 : 0.95, dashArray }} interactive={false} />,
    ];
  });
});

const Stops = memo(function Stops({ orders, stops, delivered, left, focus, colors, vehicle, onStop }) {
  return orders.filter(located).map((o) => {
    const at = stops.get(o.id);
    const gone = delivered.has(o.id);
    const dim = focus != null && at?.k !== focus;
    const out = left.has(o.id);
    const color = at ? colors?.[at.k] ?? colorOf(at.k) : out ? "#ff6b6b" : "#8f8c87";
    const style = gone
      ? { color, weight: 1.5, fillColor: "#8f8c87", fillOpacity: dim ? 0.1 : 0.35, opacity: dim ? 0.15 : 0.6 }
      : { color: out ? "#ff6b6b" : "#fff", weight: out ? 3 : 1.5, fillColor: color, fillOpacity: out ? 0 : dim ? 0.15 : 1, opacity: dim ? 0.2 : 1 };
    return (
      <CircleMarker key={o.id} center={[o.lat, o.lon]} radius={gone ? 4 : 6} pathOptions={style}>
        <Popup>
          <b>{o.name}</b>{o.address && <><br />{o.address}</>}<br />
          {o.window_start || o.window_end ? `Deliver ${o.window_start ?? "any time"} to ${o.window_end ?? "any time"}` : "Deliver any time"}<br />
          {at ? `${vehicle} ${at.k + 1}, trip ${at.s.trip}, arrives ${at.s.arrival}` : out ? "Doesn't fit today's plan" : "Not planned yet"}
          {onStop && <><br /><button className="link" onClick={() => onStop(o.id)}>Change this customer</button></>}
        </Popup>
      </CircleMarker>
    );
  });
});

// homes: kitchens as [{name, lat, lon}]. fitHomes={false} zooms to the stops only.
export default function RouteMap({ homes, fitHomes = true, colors, vehicle = "Scooter", onStop, orders, result, stops, delivered, left, focus, onMapClick, pending, onPendingMove, scooters, roadEvents }) {
  const points = [...(fitHomes ? homes : []), ...orders.filter(located)].map((o) => [o.lat, o.lon]);
  const names = homes.map((h) => h.name).join("\n");
  const icons = useMemo(() => names.split("\n").map(homeIcon), [names]);
  return (
    <MapContainer center={[homes[0].lat, homes[0].lon]} zoom={13} scrollWheelZoom preferCanvas>
      <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' />
      <Fit points={points} />
      {onMapClick && <Clicks onClick={onMapClick} />}
      <Lines result={result} focus={focus} colors={colors} />
      {roadEvents?.map((ev) => (
        <Polyline key={ev.id} positions={ev.line} pathOptions={{ color: ev.kind === "closed" ? "#ff4d4d" : "#f5b83d", weight: 9, opacity: 0.9 }}>
          <Popup>{ev.kind === "closed" ? "Road blocked" : `Slow road (${ev.factor}× slower)`}</Popup>
        </Polyline>
      ))}
      {roadEvents?.filter((ev) => !ev.note?.startsWith("pair:")).map((ev) => (
        <Marker key={`sign${ev.id}`} zIndexOffset={1200} icon={roadIcon(ev.kind === "closed")}
          position={[(ev.line[0][0] + ev.line[ev.line.length - 1][0]) / 2, (ev.line[0][1] + ev.line[ev.line.length - 1][1]) / 2]}>
          <Popup>{ev.kind === "closed" ? "Road blocked" : `Slow road (${ev.factor}× slower)`}</Popup>
        </Marker>
      ))}
      <Stops orders={orders} stops={stops} delivered={delivered} left={left} focus={focus} colors={colors} vehicle={vehicle} onStop={onStop} />
      {homes.map((h, i) => <Marker key={`${i}${h.name}`} position={[h.lat, h.lon]} icon={icons[i]} zIndexOffset={500} />)}
      {pending && (
        <Marker position={[pending.lat, pending.lon]} icon={pinIcon} draggable zIndexOffset={1500}
          eventHandlers={{ dragend: (e) => { const p = e.target.getLatLng(); onPendingMove({ lat: p.lat, lon: p.lng }); } }} />
      )}
      {scooters.map((s, k) => (focus == null || focus === k) && (
        <Marker key={k} position={s.pos} icon={scooterIcon(colors?.[k] ?? colorOf(k), k + 1)} zIndexOffset={1000}>
          <Popup><b>{vehicle} {k + 1}</b><br />{s.status}</Popup>
        </Marker>
      ))}
    </MapContainer>
  );
}
