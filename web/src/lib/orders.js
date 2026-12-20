// CSV format (header required):
// id,name,lat,lon,demand,window_start,window_end,service_min,address
export function parseCsv(text) {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (lines.length < 2) return [];
  const header = lines[0].split(",").map((h) => h.trim().toLowerCase());
  const col = (name) => header.indexOf(name);
  const hasCoords = col("lat") >= 0 && col("lon") >= 0;
  if (!hasCoords && col("address") < 0) throw new Error('CSV needs "lat" and "lon" columns, or an "address" column');
  return lines.slice(1).map((line, i) => {
    const c = line.split(",").map((x) => x.trim());
    const get = (n) => (col(n) >= 0 ? c[col(n)] : "");
    const o = {
      id: get("id") || `o${i + 1}`,
      name: get("name") || `Order ${i + 1}`,
      address: get("address"),
      lat: get("lat") === "" ? null : Number(get("lat")),
      lon: get("lon") === "" ? null : Number(get("lon")),
      demand: Number(get("demand") || 1),
      window_start: get("window_start") || null,
      window_end: get("window_end") || null,
      service_min: Number(get("service_min") || 3),
    };
    if (Number.isNaN(o.lat) || Number.isNaN(o.lon)) throw new Error(`row ${i + 2}: bad coordinates`);
    if (o.lat == null && !o.address) throw new Error(`row ${i + 2}: needs coordinates or an address`);
    return o;
  });
}

// One customer per line. Either just an address, or (also pasted from Excel):
//   name | address | boxes | 12:00-13:00
export function parseLines(text) {
  const stamp = Date.now() % 100000000;
  return text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean).map((line, i) => {
    const c = line.split(/\t|\|/).map((x) => x.trim());
    const [name, address, boxes, slot] = c.length === 1 ? ["", c[0]] : c;
    if (!address) throw new Error(`Line ${i + 1} has no address: "${line}"`);
    const pad = (x) => x.padStart(5, "0");
    const time = slot ? slot.match(/^(\d{1,2}:\d{2})\s*(?:-|to|–)\s*(\d{1,2}:\d{2})$/) : null;
    if (slot && !time) throw new Error(`Line ${i + 1}: write the time like 12:00-13:00, not "${slot}"`);
    return {
      id: `P${stamp}-${i + 1}`, name: name || `Customer ${i + 1}`, address, lat: null, lon: null,
      demand: Math.max(1, Math.round(+boxes) || 1), window_start: time ? pad(time[1]) : null,
      window_end: time ? pad(time[2]) : null, service_min: 3,
    };
  });
}

export const isSample = (orders) => orders.some((o) => /^T\d{3}$/.test(o.id));

export function toCsv(orders) {
  const head = "id,name,lat,lon,demand,window_start,window_end,service_min,address";
  return [head, ...orders.map((o) =>
    [o.id, o.name, o.lat ?? "", o.lon ?? "", o.demand, o.window_start ?? "", o.window_end ?? "", o.service_min,
      (o.address ?? "").replaceAll(",", " ")].join(",")
  )].join("\n");
}

// SIMULATED sample: 60 tiffin orders within about 2.5 km of the kitchen, in whatever city it is. Their one-hour
// delivery slots start in the first 45 minutes of the shift (dayStart, "HH:MM").
export function sampleOrders(home, dayStart = "12:00", n = 60, seed = 7) {
  // 0.05° of latitude is about 5.5 km; the same ground width in longitude shrinks with cos(latitude).
  const wide = 0.05 / Math.max(0.05, Math.cos((home.lat * Math.PI) / 180));
  let s = seed;
  const rnd = () => ((s = (s * 1103515245 + 12345) % 2147483648) / 2147483648);
  const add = (hhmm, m) => {
    const [h, mm] = hhmm.split(":").map(Number);
    const t = Math.min(h * 60 + mm + m, 23 * 60 + 59);
    return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
  };
  const starts = [0, 0, 15, 30, 45].map((m) => add(dayStart, m));
  return Array.from({ length: n }, (_, i) => {
    const st = starts[Math.floor(rnd() * starts.length)];
    return {
      id: `T${String(i + 1).padStart(3, "0")}`,
      name: `Tiffin customer ${i + 1}`,
      address: "",
      lat: +(home.lat + (rnd() - 0.5) * 0.05).toFixed(6),
      lon: +(home.lon + (rnd() - 0.5) * wide).toFixed(6),
      demand: rnd() < 0.8 ? 1 : 2,
      window_start: st,
      window_end: add(st, 60),
      service_min: 3,
    };
  });
}

// Vehicle types. The numbers are only typical STARTING values (assumed, not measured): the owner
// changes boxes per trip, speed and km per litre to match their own vehicles.
export const VEHICLES = {
  scooter: { one: "Scooter", many: "scooters", capacity: 25, speed_kmh: 20, mileage: 45, fuel: true },
  motorbike: { one: "Motorbike", many: "motorbikes", capacity: 30, speed_kmh: 22, mileage: 40, fuel: true },
  bicycle: { one: "Bicycle", many: "bicycles", capacity: 10, speed_kmh: 12, mileage: 0, fuel: false },
  auto: { one: "Auto", many: "autos", capacity: 60, speed_kmh: 18, mileage: 25, fuel: true },
  car: { one: "Car", many: "cars", capacity: 60, speed_kmh: 22, mileage: 15, fuel: true },
  van: { one: "Van", many: "vans", capacity: 150, speed_kmh: 20, mileage: 10, fuel: true },
  truck: { one: "Truck", many: "trucks", capacity: 400, speed_kmh: 18, mileage: 6, fuel: true },
  other: { one: "Vehicle", many: "vehicles", capacity: 25, speed_kmh: 20, mileage: 20, fuel: true },
};
export const vehicleOf = (type) => VEHICLES[type] ?? VEHICLES.scooter;
// The vehicle a saved plan was made with (plans from before vehicle types were scooters).
export const vehicleOfPlan = (plan) => Object.values(VEHICLES).find((v) => v.one.toLowerCase() === (plan?.vehicle_name ?? "scooter").toLowerCase()) ?? VEHICLES.other;

// Vehicle colours, in fixed order (checked for colour-blind separation on dark and light).
// The scooter number is always shown next to the colour.
export const ROUTE_COLORS = ["#e8711a", "#3987e5", "#199e70", "#9085e9", "#c98500", "#d55181", "#008300", "#e66767"];
export const colorOf = (k) => ROUTE_COLORS[k % ROUTE_COLORS.length];

export const located = (o) => o.lat != null && o.lon != null;

// ---- animation helpers -------------------------------------------------------------
const R = 6371000;
export function haversine(a, b) {
  const toRad = (d) => (d * Math.PI) / 180;
  const dLat = toRad(b[0] - a[0]);
  const dLon = toRad(b[1] - a[1]);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(a[0])) * Math.cos(toRad(b[0])) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
}

// Point at fraction f (0..1) of the way along a polyline, by distance.
export function pointAlong(line, f) {
  if (line.length === 1 || f <= 0) return line[0];
  const seg = [];
  let total = 0;
  for (let i = 0; i + 1 < line.length; i++) {
    const d = haversine(line[i], line[i + 1]);
    seg.push(d);
    total += d;
  }
  if (f >= 1 || total === 0) return line[line.length - 1];
  let target = f * total;
  for (let i = 0; i < seg.length; i++) {
    if (target <= seg[i]) {
      const t = seg[i] ? target / seg[i] : 0;
      return [line[i][0] + (line[i + 1][0] - line[i][0]) * t, line[i][1] + (line[i + 1][1] - line[i][1]) * t];
    }
    target -= seg[i];
  }
  return line[line.length - 1];
}

// Where is this route's scooter at minute t (minutes after day start), and what is it doing?
// kind: driving | waiting | delivering | loading | finished
export function scooterState(route, t) {
  const { stops, legs, reloads = [] } = route;
  let free = 0; // when the scooter is done at the previous point
  let here = legs[0][0];
  let trip = 1;
  const drive = (line, from, to, status, done) =>
    ({ pos: pointAlong(line, (t - from) / Math.max(1e-9, to - from)), kind: "driving", status, trip, done });
  for (let k = 0; k <= stops.length; k++) {
    const s = stops[k];
    let line = legs[k];
    if (k > 0 && t < free) {
      const p = stops[k - 1];
      const waiting = t < p.start_min;
      return { pos: here, kind: waiting ? "waiting" : "delivering", trip, done: k - 1,
        status: waiting ? `Waiting at ${p.name}` : `Delivering to ${p.name}` };
    }
    const r = reloads.find((x) => x.before_stop === k);
    if (r) {
      if (t < r.arrival_min) return drive(line.slice(0, r.split + 1), free, r.arrival_min, "Going back to reload", k);
      trip += 1;
      if (t < r.leave_min) return { pos: line[r.split], kind: "loading", status: `Loading trip ${trip}`, trip, done: k };
      free = r.leave_min;
      line = line.slice(r.split);
    }
    const arrive = s ? s.arrival_min : route.return_min;
    const h = route.here; // re-planned on the way: old road up to this point, new road after it
    if (h?.before_stop === k) {
      const cut = h.split - (r ? r.split : 0);
      if (t < h.at) return drive(line.slice(0, cut + 1), free, h.at, `On the way to ${s.name}`, k);
      free = h.at;
      line = line.slice(cut);
    }
    if (t < arrive) return drive(line, free, arrive, s ? `On the way to ${s.name}` : "Going back to the kitchen", k);
    here = line[line.length - 1];
    if (s) free = s.start_min + s.service_min;
  }
  return { pos: here, kind: "finished", status: "Finished for the day", trip, done: stops.length };
}

// Minutes of driving left after time `now`, over all scooters.
export function drivingLeft(result, now) {
  let total = 0;
  for (const route of result.routes) {
    let free = 0;
    const add = (arrive) => { total += Math.max(0, arrive - Math.max(free, now)); };
    route.stops.forEach((s, i) => {
      const r = route.reloads.find((x) => x.before_stop === i);
      if (r) { add(r.arrival_min); free = r.leave_min; }
      add(s.arrival_min);
      free = s.start_min + s.service_min;
    });
    add(route.return_min);
  }
  return total;
}

// order id -> { k: scooter, i: position, s: stop, leave: when its trip leaves the kitchen }
export function indexStops(result) {
  const m = new Map();
  result?.routes.forEach((r, k) => r.stops.forEach((s, i) => {
    const started = (r.reloads ?? []).filter((x) => x.before_stop <= i);
    m.set(s.id, { k, i, s, leave: started.length ? started[started.length - 1].leave_min : 0 });
  }));
  return m;
}

export const isDelivered = (s, t) => t >= s.start_min + s.service_min;

export const clockToMinutes = (dayStart, hhmm) => {
  const f = (x) => { const [h, m] = x.split(":").map(Number); return h * 60 + m; };
  return f(hhmm) - f(dayStart);
};

export function minutesToClock(dayStart, m) {
  const [h, mm] = dayStart.split(":").map(Number);
  const t = Math.floor(h * 60 + mm + m);
  return `${String(Math.floor(t / 60) % 24).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
}
