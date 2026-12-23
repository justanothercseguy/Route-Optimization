import { useCallback, useEffect, useMemo, useState } from "react";
import AmazonView from "./components/AmazonView.jsx";
import DriverView from "./components/DriverView.jsx";
import Icon from "./components/Icons.jsx";
import OrderForm from "./components/OrderForm.jsx";
import OrderList from "./components/OrderList.jsx";
import { Costs, deliveredIds, Efficiency, FleetStatus, Overview } from "./components/Panels.jsx";
import Playback from "./components/Playback.jsx";
import RouteMap from "./components/RouteMap.jsx";
import { FleetPanel, OrdersPanel, PlanPanel } from "./components/Setup.jsx";
import { api } from "./lib/api.js";
import { currencyOf } from "./lib/money.js";
import { clockToMinutes, colorOf, drivingLeft, haversine, indexStops, isSample, located, minutesToClock, parseCsv, sampleOrders, scooterState, toCsv, vehicleOf, vehicleOfPlan } from "./lib/orders.js";

// Only the first example kitchen is in Jaipur. Move it (address or map click) and the street map,
// area names, sample customers, currency and all routes follow the new place.
const DEFAULT_DEPOT = { name: "Kitchen (Malviya Nagar)", lat: 26.853, lon: 75.805 };
const DEFAULTS = {
  vehicle_type: "scooter", vehicles: 4, capacity: 25, reload_min: 10, speed_kmh: 20, day_start: "11:00", day_end: "15:00",
  algo: "savings+ls+rr", time_limit: 4, traffic_aware: true, late_ok: true,
};
const NO_RATES = { petrol: 0, mileage: 45, pay: 0 };
const EXAMPLE_RATES = { INR: { petrol: 105, mileage: 45, pay: 0 } }; // currency -> rates, editable on the page
const STEP_TEXT = { waiting: "Waiting for another map to finish", area: "Finding out which city this is", names: "Getting the street and area names", streets: "Getting the streets", building: "Building the road map" };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const spot = (p) => [p.lat, p.lon];
const NAV = [["home", "My orders", "home"], ["driver", "Drivers", "scooter"], ["compare", "Compare", "chart"], ["history", "History", "history"]];
const STEPS = (veh) => [veh.one === "Vehicle" ? "Vehicles" : veh.many[0].toUpperCase() + veh.many.slice(1), "Orders", "Plan", "Watch"];
const NO_IDS = new Set();

// useState that survives a page refresh.
function useStored(key, initial) {
  const [value, setValue] = useState(() => {
    try { const v = JSON.parse(localStorage.getItem(key)); if (v != null) return v; } catch { /* first visit */ }
    return typeof initial === "function" ? initial() : initial;
  });
  useEffect(() => { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage full or off */ } }, [key, value]);
  return [value, setValue];
}
// Where every scooter is at minute m, in the form the live re-plan wants.
const positionsAt = (r, m) => Object.fromEntries(r.routes.map((x, k) => [k + 1, scooterState(x, m).pos]));

export default function App() {
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme || "dark");
  const [page, setPage] = useState("home");
  const [step, setStep] = useState(1);
  const [depot, setDepot] = useStored("depot", DEFAULT_DEPOT);
  const [extra, setExtra] = useStored("kitchens", []); // more kitchens, each with its own scooters
  const [orders, setOrders] = useStored("orders", () => sampleOrders(depot, DEFAULTS.day_start));
  const [saved, setSettings] = useStored("settings", DEFAULTS);
  const [allRates, setAllRates] = useStored("ratesByCurrency", EXAMPLE_RATES);
  const [area, setArea] = useState(null); // the street map of this place: {status, step, city, country, far_orders}
  const settings = useMemo(() => ({ ...DEFAULTS, ...saved }), [saved]);
  const veh = vehicleOf(settings.vehicle_type);
  const [csv, setCsv] = useState(() => toCsv(orders));
  const [result, setResult] = useState(null);     // what is on the map now (changes with live re-plans)
  const [baseline, setBaseline] = useState(null); // same orders, always driving to the nearest stop
  const [ortools, setOrtools] = useState(null);   // same orders, solved by Google OR-Tools
  const [history, setHistory] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [progress, setProgress] = useState("");
  const [health, setHealth] = useState(null);
  const [mode, setMode] = useState("none"); // what a click on the map does: none | depot | order | closed | slow
  const [moving, setMoving] = useState(0); // which kitchen a "depot" click moves
  const [editing, setEditing] = useState(null); // id of the customer being changed
  const [slowFactor, setSlowFactor] = useState(2);
  const [pending, setPending] = useState(null); // pin of the order being added
  const [focus, setFocus] = useState(null); // highlighted scooter
  const [driver, setDriver] = useState(0);
  const [t, setT] = useState(0); // plan clock, minutes after the start of the day
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(6);
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("theme", theme);
  }, [theme]);
  useEffect(() => { const id = setInterval(() => setNow(new Date()), 15000); return () => clearInterval(id); }, []);
  // The free server sleeps when idle and takes up to a minute to wake: keep asking until it answers.
  useEffect(() => {
    let stop = false, tries = 0;
    const ask = () => api.health().then((h) => !stop && setHealth(h)).catch(() => {
      if (stop) return;
      tries += 1;
      setHealth({ ok: false, waking: tries < 12 });
      if (tries < 12) setTimeout(ask, 7000);
    });
    ask();
    return () => { stop = true; };
  }, []);

  // ---- things worked out from the plan and the clock ----
  const dayStart = result?.plan?.day_start ?? settings.day_start;
  const end = result ? Math.max(...result.routes.map((r) => r.return_min), 1) : 1;
  const states = useMemo(() => (result ? result.routes.map((r) => scooterState(r, t)) : []), [result, t]);
  const stops = useMemo(() => indexStops(result), [result]);
  const left = useMemo(() => (result?.unassigned.length ? new Set(result.unassigned.map((u) => u.id)) : NO_IDS), [result]);
  const minute = Math.floor(t);
  const fresh = useMemo(() => deliveredIds(result, minute), [result, minute]);
  const deliveredKey = `${result?.run_id}:${fresh.size}`;
  const delivered = useMemo(() => fresh, [deliveredKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const lateSoFar = useMemo(() => [...delivered].filter((id) => stops.get(id)?.s.late).length, [delivered, stops]);
  const clock = minutesToClock(dayStart, t);
  // Blocked / slow roads: shown on the map as soon as they are marked, with or without a plan.
  const [savedEvents, setSavedEvents] = useState([]);
  const loadEvents = useCallback(() => api.roadEvents().then(setSavedEvents).catch(() => {}), []);
  useEffect(() => { loadEvents(); }, [loadEvents, result]);
  const events = useMemo(() => {
    const byId = new Map(savedEvents.map((e) => [e.id, e]));
    for (const e of result?.road_events ?? []) byId.set(e.id, { ...byId.get(e.id), ...e });
    return [...byId.values()].filter((e) => e.line);
  }, [savedEvents, result]);
  // Did the scooters, shift or orders change since this plan was made?
  const outdated = useMemo(() => {
    const p = result?.plan;
    if (!p) return false;
    const places = (d, more) => JSON.stringify([[d.lat, d.lon], ...(more ?? []).map((k) => [k.lat, k.lon, k.vehicles])]);
    const list = (os) => os.map((o) => [o.id, o.lat, o.lon, +o.demand, o.window_start || null, o.window_end || null, +o.service_min].join()).sort().join(";");
    return Object.keys(DEFAULTS).some((k) => k !== "vehicle_type" && p[k] !== settings[k]) || (p.vehicle_name ?? "scooter") !== veh.one.toLowerCase() || places(p.depot, p.extra_kitchens) !== places(depot, extra) || list(p.orders) !== list(orders);
  }, [result, settings, veh, depot, extra, orders]);
  const homes = useMemo(() => [depot, ...extra], [depot, extra]);
  const near = useMemo(() => homes.map(spot), [homes]);
  const currency = currencyOf(area?.country) ?? "INR";
  const rates = allRates[currency] ?? NO_RATES;

  // Get the street map and names for wherever the kitchens and orders are. Returns when they
  // are there, or when the map servers don't answer (then distances are estimates).
  const prepare = useCallback(async (kitchens, list, current = () => true) => {
    for (;;) {
      const a = await api.prepareArea(kitchens.map(spot), list.filter(located).map(spot));
      if (!current()) return a;
      setArea((old) => ({ ...a, country: a.country ?? old?.country }));
      if (a.status !== "loading") return a;
      await sleep(1500);
    }
  }, []);
  // Start as soon as a kitchen or an order has moved, so the map is usually there before planning.
  const places = JSON.stringify([near, orders.filter(located).map(spot)]);
  useEffect(() => {
    let on = true;
    const id = setTimeout(() => prepare(homes, orders, () => on).catch(() => {}), 800);
    return () => { on = false; clearTimeout(id); };
  }, [places, prepare]); // eslint-disable-line react-hooks/exhaustive-deps

  // Sample customers move along when the kitchen goes to another city.
  useEffect(() => {
    if (!orders.length || !orders.every((o) => /^T\d{3}$/.test(o.id) && located(o))) return;
    if (Math.min(...homes.map((h) => haversine(spot(h), spot(orders[0])))) < 30000) return;
    if (depot.name === DEFAULT_DEPOT.name) setDepot((d) => ({ ...d, name: "My kitchen" }));
    replaceOrders(sampleOrders(depot, settings.day_start)); setResult(null); setStep((s) => Math.min(s, 3));
    setNotice("The sample customers moved along to your new kitchen. They are made up, so replace them with your own.");
  }, [homes]); // eslint-disable-line react-hooks/exhaustive-deps

  // Sample customers are random points, so near a coast or a lake some land in the water. Once the
  // street map is there, keep only the ones within 200 m of a street and move them onto it.
  useEffect(() => {
    if (area?.status !== "ready" || !orders.length || !orders.every((o) => /^T\d{3}$/.test(o.id) && located(o))) return;
    let on = true;
    (async () => {
      const now = await api.snapToRoads(orders.map(spot));
      if (!on || now.points.every((p) => p.distance_m <= 200)) return;
      const pool = sampleOrders(depot, settings.day_start, orders.length * 4);
      const snapped = (await api.snapToRoads(pool.map(spot))).points;
      if (!on) return;
      const kept = pool.map((o, i) => ({ o, p: snapped[i] })).filter(({ p }) => p.distance_m <= 200).slice(0, orders.length);
      replaceOrders(kept.map(({ o, p }, i) => ({ ...o, id: `T${String(i + 1).padStart(3, "0")}`, name: `Tiffin customer ${i + 1}`, lat: +p.lat.toFixed(6), lon: +p.lon.toFixed(6) })));
      setResult(null);
      setNotice(`Some sample customers were in the water or far from any street, so they were moved onto streets near your kitchen${kept.length < orders.length ? ` (${kept.length} fit)` : ""}.`);
    })().catch(() => {});
    return () => { on = false; };
  }, [area?.status, places]); // eslint-disable-line react-hooks/exhaustive-deps

  // Sample customers follow the shift: their delivery slots start when the scooters do.
  useEffect(() => {
    if (!orders.length || !orders.every((o) => /^T\d{3}$/.test(o.id))) return;
    if (orders.every((o) => !o.window_start || (o.window_start >= settings.day_start && o.window_start < settings.day_end))) return;
    replaceOrders(sampleOrders(depot, settings.day_start)); setResult(null);
    setNotice(`The sample customers' delivery times moved to your shift (${settings.day_start} to ${settings.day_end}).`);
  }, [settings.day_start, settings.day_end]); // eslint-disable-line react-hooks/exhaustive-deps

  // For comparison: the same orders and roads, (1) always driving to the nearest stop and
  // (2) solved by Google OR-Tools with the same time limit. Both are computed live for this plan.
  const runId = result?.run_id;
  useEffect(() => {
    setBaseline(null); setOrtools(null);
    if (!runId) return;
    let stale = false;
    api.compare(result.plan, ["nn"]).then((rows) => !stale && setBaseline(rows[0])).catch(() => {});
    api.compare(result.plan, ["ortools"]).then((rows) => !stale && setOrtools(rows[0])).catch(() => !stale && setOrtools({ failed: true }));
    return () => { stale = true; };
  }, [runId]); // eslint-disable-line react-hooks/exhaustive-deps

  async function run(fn) {
    setBusy(true); setError("");
    try { await fn(); } catch (e) {
      setError(e.message === "Failed to fetch" ? "Couldn't reach the planning server. On the free plan it sleeps when nobody uses it and takes about a minute to wake up, so please try again in a minute." : e.message);
    } finally { setBusy(false); }
  }
  const body = () => {
    const { vehicle_type, ...rest } = settings; // eslint-disable-line no-unused-vars
    return { name: "Deliveries", depot, extra_kitchens: extra, orders, ...rest, vehicle_name: veh.one.toLowerCase() };
  };

  const show = (r) => { setResult(r); setFocus(null); setEditing(null); setPending(null); setStep(4); };
  const solve = () => run(async () => {
    const missing = orders.filter((o) => !located(o)).length;
    if (missing) { setStep(2); throw new Error(`${missing} orders have no place on the map yet. Press "Find addresses" first.`); }
    const plan = body();
    await prepare(homes, orders);
    const r = await api.plan(plan);
    setPlaying(false); setT(0); setNotice(""); setPage("home"); show(r);
  });
  // Changes to a running plan. After the day has started, delivered stops stay as they are;
  // with `again` the whole day is planned from the morning.
  const reoptimize = (change, message, again = false) => run(async () => {
    const live = t >= 1 && !again;
    if (change.add) await prepare(homes, [...orders, ...change.add]);
    const r = await api.reoptimize(result.run_id, { mode: "minimal", ...change,
      ...(live ? { now: clock, positions: positionsAt(result, clockToMinutes(dayStart, clock)) } : {}) });
    if (!live) { setPlaying(false); setT(0); }
    setOrders(r.plan.orders); show(r);
    const added = change.add?.[0];
    const out = added && r.unassigned.some((u) => u.id === added.id);
    setNotice(out ? `${added.name} is saved, but doesn't fit in the day any more.` : message);
  });

  // ---- orders ----
  const addOrder = (o) => (result && !outdated ? reoptimize({ add: [o] }, `Added ${o.name} and updated the routes.`) : (setOrders((x) => [...x, o]), setPending(null)));
  const removeOrder = (id) => (result && !outdated && (stops.has(id) || left.has(id)) && orders.length > 1
    ? reoptimize({ cancel: [id] }, "Order cancelled and routes updated.", delivered.has(id)) : (setOrders((x) => x.filter((o) => o.id !== id)), closeEdit()));
  const openEdit = useCallback((id) => {
    const o = orders.find((x) => x.id === id);
    if (!o) return;
    setPlaying(false); setEditing(id); setPending(located(o) ? { lat: o.lat, lon: o.lon } : null);
    document.querySelector(".main")?.scrollIntoView({ behavior: "smooth" });
  }, [orders]);
  function closeEdit() { setEditing(null); setPending(null); }
  const saveEdit = (o) => {
    if (result && !outdated && (stops.has(o.id) || left.has(o.id)))
      return reoptimize({ cancel: [o.id], add: [o] }, `Saved ${o.name} and updated the routes.`, delivered.has(o.id));
    setOrders((x) => x.map((y) => (y.id === o.id ? o : y)));
    closeEdit();
  };
  const replaceOrders = (list) => { setOrders(list); setCsv(toCsv(list)); setProgress(""); };
  const addMany = (list, replace) => { setNotice(""); const all = replace ? list : [...orders, ...list]; replaceOrders(all); findMissing(all); };
  const findMissing = (list) => run(async () => {
    const todo = list.filter((o) => !located(o));
    const updated = [...list];
    let ok = 0;
    for (let i = 0; i < todo.length; i++) { // the free address service allows about one a second
      setProgress(`Finding ${i + 1} of ${todo.length}: ${todo[i].address}`);
      try {
        const r = await api.geocode(todo[i].address, near);
        const at = updated.findIndex((o) => o.id === todo[i].id);
        updated[at] = { ...updated[at], lat: r.lat, lon: r.lon, address: r.corrected_address, approximate: r.approximate };
        ok++;
      } catch { /* stays without a location, shown in the list */ }
    }
    replaceOrders(updated);
    setProgress(`Found ${ok} of ${todo.length} addresses.${ok < todo.length ? " Click the others in the list to correct them." : ""}`);
  });

  // ---- roads: everything happens at the time shown on the plan clock ----
  const markRoad = (latlng, kind, source = "dispatcher", at = clock, gps = {}) => run(async () => {
    await api.addRoadEvent({ lat: latlng.lat, lon: latlng.lng, kind, factor: slowFactor, source });
    await loadEvents();
    if (!result) { setNotice(`${kind === "closed" ? "Road blocked" : "Slow road"}. It is marked on the map and every plan from now on avoids it${kind === "closed" ? "" : " where that is quicker"}.`); return; }
    const m = clockToMinutes(dayStart, at);
    const r = await api.replanLive(result.run_id, { now: at, positions: { ...positionsAt(result, m), ...gps } });
    const more = Math.round(drivingLeft(r, m) - drivingLeft(result, m));
    const order = (x) => JSON.stringify(x.routes.map((y) => y.stops.map((s) => s.id)));
    const sameStops = order(r) === order(result), km = r.total_km - result.total_km;
    setResult(r);
    const late = r.late_stops ? ` ${r.late_stops} deliveries will be late.` : " Everyone is still on time.";
    const what = kind === "closed" ? "Road blocked" : "Slow road";
    if (sameStops && Math.abs(km) < 0.01 && more === 0)
      setNotice(`${what} at ${at}. No route still to drive uses this road, so the plan didn't change.`);
    else
      setNotice(`${what} at ${at}. ${sameStops ? "Same order of stops" : "Stops re-ordered"}, ${Math.abs(km) >= 0.01 ? `${km > 0 ? "+" : ""}${km.toFixed(2)} km` : "same distance"}, ${more > 0 ? `${more} min more driving` : more < 0 ? `${-more} min less driving` : "same driving time"}.${late}`);
  });
  const removeEvent = (id) => run(async () => {
    await api.removeRoadEvent(id);
    await loadEvents();
    if (!result) { setNotice("The road is open again."); return; }
    setResult(await api.replanLive(result.run_id, { now: clock, positions: positionsAt(result, clockToMinutes(dayStart, clock)) }));
    setNotice("The road is open again and the routes are updated.");
  });
  const reportBlocked = (k) => {
    const real = new Date().toTimeString().slice(0, 5);
    const m = clockToMinutes(dayStart, real);
    const at = m >= 0 && m <= end ? real : clock; // outside the shift: use the plan clock
    const pickOnMap = () => { setPage("home"); setMode("closed"); };
    if (!navigator.geolocation) return pickOnMap();
    navigator.geolocation.getCurrentPosition(
      (p) => markRoad({ lat: p.coords.latitude, lng: p.coords.longitude }, "closed", "driver", at,
        { [k + 1]: [p.coords.latitude, p.coords.longitude] }),
      pickOnMap, { enableHighAccuracy: true, timeout: 8000 });
  };
  const sendTimes = (k, arrivals) => run(async () => {
    const r = await api.actuals(result.run_id, { driver: k + 1, arrivals });
    setNotice(`Thanks! Road speeds updated from ${r.legs_used} drives.`);
  });

  const onMapClick = (p) => {
    if (mode === "depot") {
      const at = { lat: +p.lat.toFixed(6), lon: +p.lng.toFixed(6), address: "" };
      if (moving === 0) setDepot((d) => ({ ...d, ...at }));
      else setExtra((x) => x.map((k, i) => (i === moving - 1 ? { ...k, ...at } : k)));
    } else if (mode === "closed" || mode === "slow") markRoad(p, mode);
    else if (mode === "order") { setEditing(null); setPending({ lat: p.lat, lon: p.lng }); setStep(2); }
    else if (editing) setPending({ lat: p.lat, lon: p.lng });
    setMode("none");
  };
  const openRun = (id) => run(async () => {
    const r = await api.run(id);
    const { depot: d, extra_kitchens: more, orders: o, ...s } = r.plan;
    setDepot(d); setExtra((more ?? []).map((k, i) => ({ ...k, key: `${id}-${i}` }))); replaceOrders(o); setSettings(Object.fromEntries(Object.keys(DEFAULTS).map((k) => [k, s[k]])));
    setPlaying(false); setT(0); setNotice(""); setPage("home"); show(r);
  });
  const go = (p) => { setPage(p); setError(""); if (p === "history") run(async () => setHistory(await api.runs())); };
  const focusScooter = useCallback((k) => setFocus((f) => (f === k ? null : k)), []);

  const HINT = { depot: `Click where ${homes[moving]?.name || "the kitchen"} is`, order: "Click where the order goes", closed: "Click the blocked road", slow: "Click the slow road" };
  const tool = (m, icon, label) => (
    <button className={`btn sm ${mode === m ? "on" : ""}`} disabled={busy} onClick={() => setMode(mode === m ? "none" : m)}><Icon name={icon} size={16} />{label}</button>);

  return (
    <div className="shell">
      <nav className="side no-print" aria-label="Pages">
        <span className="logo"><Icon name="logo" size={34} /></span>
        {NAV.map(([k, l, icon]) => <button key={k} className={page === k ? "on" : ""} aria-current={page === k ? "page" : undefined} onClick={() => go(k)}><Icon name={icon} size={22} />{l}</button>)}
        <span className="gap" />
        <button onClick={() => setTheme(theme === "dark" ? "light" : "dark")}><Icon name={theme === "dark" ? "sun" : "moon"} size={22} />{theme === "dark" ? "Light" : "Dark"}</button>
      </nav>

      <main className="main">
        <header className="top no-print">
          <h1>{{ home: "My deliveries", driver: "Driver view", compare: "Compare with real Amazon drivers", history: "Past plans" }[page]}</h1>
          {health && !health.ok && (health.waking
            ? <span className="pill" style={{ color: "var(--accent)" }}><span className="dot" />Waking the planning server (up to a minute)…</span>
            : <span className="pill bad"><span className="dot" />Planning server is off</span>)}
          {page === "home" && isSample(orders) && <span className="pill" style={{ color: "var(--warn, var(--accent))" }}>Sample customers (simulated)</span>}
          {busy && <span className="pill" style={{ color: "var(--accent)" }}><span className="dot" />Working…</span>}
          <span className="pill num" style={{ marginLeft: "auto" }}>{now.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}
            <span className="muted">{now.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "long" })}</span></span>
        </header>
        <div className="stack no-print" style={{ gap: 10, marginBottom: error || notice ? 16 : 0 }}>
          {error && <div className="alert red" role="alert"><Icon name="alert" /><span style={{ flex: 1 }}>{error}</span><button aria-label="Close" onClick={() => setError("")}>✕</button></div>}
          {notice && page === "home" && <div className="alert" role="status"><Icon name="alert" /><span style={{ flex: 1 }}>{notice}</span><button aria-label="Close" onClick={() => setNotice("")}>✕</button></div>}
        </div>

        {page === "compare" && <AmazonView />}

        {page === "home" && (
          <div className={`board ${step === 4 ? "watching" : ""}`}>
            <section className="card">
              <div className="steps">
                {STEPS(veh).map((l, i) => {
                  const done = i === 0 ? step > 1 : i === 1 ? step > 2 && orders.length > 0 : i === 2 ? !!result && !outdated : false;
                  return <button key={l} className={`${step === i + 1 ? "on" : ""} ${done ? "done" : ""}`} disabled={i === 3 && !result} onClick={() => { closeEdit(); setStep(i + 1); }}><b>{done ? "✓" : i + 1}</b>{l}</button>;
                })}
              </div>
              {editing && (
                <>
                  <div className="row between" style={{ marginBottom: 10 }}><h2>Change this customer</h2><button className="link small" onClick={closeEdit}>Close</button></div>
                  <OrderForm key={editing} order={orders.find((o) => o.id === editing)} pending={pending} setPending={setPending} onSave={saveEdit} busy={busy} near={near}
                    saveLabel={busy ? "Updating routes…" : !result || outdated ? "Save" : delivered.has(editing) ? "Save and plan the day again" : "Save and update the routes"} />
                  <p className="muted small" style={{ marginTop: 10 }}>{delivered.has(editing) && !outdated ? "This one is already delivered in the playback, so saving starts the day again. " : ""}You can also drag the orange pin, or click the right spot on the map.</p>
                  <button className="link small bad" style={{ marginTop: 10 }} disabled={busy} onClick={() => removeOrder(editing)}>Remove this customer</button>
                </>
              )}
              {!editing && <>
              {step === 1 && <FleetPanel settings={settings} setSettings={setSettings} veh={veh} onVehicleType={(type) => { const v = vehicleOf(type); setSettings((x) => ({ ...x, vehicle_type: type, capacity: v.capacity, speed_kmh: v.speed_kmh })); setAllRates((x) => ({ ...x, [currency]: { ...(x[currency] ?? NO_RATES), mileage: v.mileage || (x[currency] ?? NO_RATES).mileage } })); }} depot={depot} setDepot={setDepot} extra={extra} setExtra={setExtra} onMoveKitchen={(i) => { setMoving(i); setMode("depot"); }} onNext={() => setStep(2)} />}
              {step === 2 && <OrdersPanel near={near} orders={orders} onAdd={addOrder} onAddMany={addMany} onEdit={openEdit} onRemove={removeOrder} pending={pending} setPending={setPending} csv={csv} setCsv={setCsv}
                onUseCsv={() => run(async () => replaceOrders(parseCsv(csv)))} onSample={() => replaceOrders(sampleOrders(depot, settings.day_start))} onClear={() => replaceOrders([])}
                onFind={() => findMissing(orders)} progress={progress} busy={busy} onNext={() => setStep(3)} />}
              {step === 3 && <PlanPanel mapLoading={area?.status === "loading"} settings={settings} extra={extra} orders={orders} busy={busy} onPlan={solve} setStep={setStep} />}
              {step === 4 && result && <OrderList result={result} orders={result.plan?.orders ?? orders} stops={stops} t={minute} onEdit={openEdit} />}
              </>}
            </section>

            <div className="stack">
              {area?.status === "loading" && (
                <div className="alert calm" role="status"><Icon name="pin" /><span style={{ flex: 1 }}>
                  <b>{STEP_TEXT[area.step] ?? "Getting the street map"}{area.city && area.step !== "area" ? ` for ${area.city}` : ""}…</b>
                  <div className="small muted">The first time in a new place this takes about a minute. After that it's instant.</div></span></div>
              )}
              {area?.status === "failed" && (
                <div className="alert"><Icon name="alert" /><span style={{ flex: 1 }}>The street map for this place couldn't be loaded, so distances are estimates for now.
                  <div className="small muted">{area.error}</div></span>
                  <button className="btn sm" disabled={busy} onClick={() => run(() => prepare(homes, orders))}>Try again</button></div>
              )}
              {area?.far_orders?.length > 0 && (
                <div className="alert red"><Icon name="alert" /><span style={{ flex: 1 }}>{area.far_orders.length === 1 ? "1 customer is" : `${area.far_orders.length} customers are`} more than 80 km from your kitchen: {area.far_orders.slice(0, 3).map((i) => orders.filter(located)[i]?.name).filter(Boolean).join(", ")}{area.far_orders.length > 3 ? " and more" : ""}. Check the address.</span></div>
              )}
              {result && outdated && (
                <div className="alert"><Icon name="alert" /><span style={{ flex: 1 }}>You changed something since this plan was made.</span>
                  <button className="btn go sm" disabled={busy} onClick={solve}>Plan again</button></div>
              )}
              {result && !outdated && result.unassigned.length > 0 && (
                <div className="alert red"><Icon name="alert" /><div style={{ flex: 1 }}>
                  {(() => {
                    const outside = result.unassigned.filter((u) => u.reason === "outside_shift").length;
                    const p = result.plan;
                    return <>
                      <b>{result.unassigned.length} order{result.unassigned.length > 1 ? "s" : ""} can't be delivered in this plan.</b>
                      {outside > 0 && <div className="small">{outside} of them must be delivered outside your shift ({p.day_start} to {p.day_end}). Change their delivery times on the Orders step, or change the shift.</div>}
                      {outside < result.unassigned.length && <div className="small">{result.suggestions.length ? `To deliver the others: ${result.suggestions.join(", or ")}.`
                        : "Open the list on the left to see why for each one."}</div>}
                    </>;
                  })()}</div>
                  <button className="btn sm" onClick={() => setStep(1)}>Change {veh.many}</button></div>
              )}
              {result && !outdated && !result.live && result.late_stops > 0 && (
                <div className="alert"><Icon name="alert" /><div style={{ flex: 1 }}>
                  <b>{result.late_stops} order{result.late_stops > 1 ? "s" : ""} will arrive late.</b>
                  <div className="small">{result.late_stops > 1 ? "They" : "It"} couldn't make the promised time, so instead of leaving {result.late_stops > 1 ? "them" : "it"} out, a {veh.one.toLowerCase()} comes back to the kitchen, reloads and takes {result.late_stops > 1 ? "them" : "it"} on a later trip. Every other order is on time.
                    {result.late_suggestions?.length ? ` To get ${result.late_stops > 1 ? "them" : "it"} there on time too: ${result.late_suggestions.join(", or ")}.` : ""}</div>
                </div></div>
              )}
              <section className="card">
                <div className="row between wrap" style={{ marginBottom: 12 }}>
                  <h2>{result ? "Routes" : "Orders on the map"}</h2>
                  <div className="row wrap" style={{ gap: 6 }}>
                    {tool("order", "pin", "Add order")}
                    {result && tool("closed", "block", "Block a road")}
                    {result && tool("slow", "slow", "Slow road")}
                  </div>
                </div>
                <div className="mapbox" style={{ cursor: mode === "none" ? undefined : "crosshair" }}>
                  {mode !== "none" && <div className="maphint">{HINT[mode]}
                    {mode === "slow" && <select value={slowFactor} onChange={(e) => setSlowFactor(+e.target.value)} aria-label="How slow">
                      <option value={1.5}>1.5× slower</option><option value={2}>2× slower</option><option value={3}>3× slower</option></select>}
                    <button aria-label="Cancel" onClick={() => setMode("none")}>✕</button></div>}
                  <RouteMap vehicle={vehicleOfPlan(result?.plan ?? { vehicle_name: veh.one })?.one} homes={homes} onStop={openEdit} orders={orders} result={result} stops={stops} delivered={delivered} left={left} focus={focus}
                    onMapClick={onMapClick} pending={pending} onPendingMove={setPending} scooters={states} roadEvents={events} />
                </div>
                {result && (
                  <>
                    <div className="chips" style={{ marginTop: 12 }}>
                      {result.routes.map((r, k) => (
                        <button key={k} className={`chip ${focus === k ? "on" : ""}`} onClick={() => focusScooter(k)}>
                          <span className="badge" style={{ background: colorOf(k), width: 18, height: 18, fontSize: 10.5 }}>{k + 1}</span>{vehicleOfPlan(result.plan).one} {k + 1}</button>
                      ))}
                      {focus != null && <button className="chip" onClick={() => setFocus(null)}>Show all</button>}
                    </div>
                    <Playback dayStart={dayStart} end={end} t={t} setT={setT} playing={playing} setPlaying={setPlaying} speed={speed} setSpeed={setSpeed} />
                    {result.routes[0]?.geometry === "straight" && <p className="muted small" style={{ marginTop: 8 }}>Dashed lines are straight because there is no street map for this place yet.</p>}
                    {(() => {
                      const far = result.routes.flatMap((r) => r.far_from_road ?? []);
                      if (!far.length) return null;
                      const names = far.map((id) => orders.find((o) => o.id === id)?.name ?? id);
                      return <div className="alert red" style={{ marginTop: 8 }}><Icon name="alert" /><span style={{ flex: 1 }}>{far.length === 1 ? "1 customer is" : `${far.length} customers are`} more than 300 m from any street on the map ({names.slice(0, 3).join(", ")}{far.length > 3 ? " and more" : ""}). The last stretch to them is drawn as a straight line and its distance is a guess. Check the address or the pin.</span></div>;
                    })()}
                  </>
                )}
              </section>
              {events.filter((e) => !e.note?.startsWith("pair:")).map((e) => (
                <div key={e.id} className="alert calm"><Icon name={e.kind === "closed" ? "block" : "slow"} />
                  <span style={{ flex: 1 }}>{e.kind === "closed" ? "A road is blocked" : `A road is ${e.factor}× slower`}{e.source === "driver" ? " (reported by a driver)" : ""}</span>
                  <button className="btn sm" disabled={busy} onClick={() => removeEvent(e.id)}>Road is open again</button></div>
              ))}
              {result && <FleetStatus veh={vehicleOfPlan(result.plan)} result={result} states={states} vehicles={settings.vehicles + extra.reduce((a, k) => a + k.vehicles, 0)} focus={focus} setFocus={setFocus} />}
            </div>

            <div className="stack right">
              {result ? (
                <>
                  <Overview veh={vehicleOfPlan(result.plan)} result={result} delivered={delivered.size} lateSoFar={lateSoFar} clock={clock} />
                  <Efficiency result={result} baseline={baseline} ortools={ortools} t={minute} dayStart={dayStart} />
                  <Costs veh={vehicleOfPlan(result.plan)} result={result} baseline={baseline} rates={rates} setRates={(r) => setAllRates((x) => ({ ...x, [currency]: r }))} currency={currency} />
                </>
              ) : (
                <section className="card"><h2>How it works</h2>
                  <ol className="muted" style={{ paddingLeft: 18, listStyle: "decimal", marginTop: 8 }}>
                    <li>Pick your vehicles and how many you have.</li><li>Add today's orders.</li><li>Plan the routes.</li><li>Press play to watch the day.</li></ol>
                  <p className="muted small" style={{ marginTop: 12 }}>The first 60 orders are made-up examples, so you can try it right away. It works in any city: type your own kitchen address and the map follows.</p></section>
              )}
            </div>
          </div>
        )}

        {page === "driver" && <DriverView result={result} driver={driver} setDriver={setDriver} onCancel={removeOrder} onReportBlocked={reportBlocked} onSendTimes={sendTimes} />}

        {page === "history" && (
          <section className="card" style={{ maxWidth: 820 }}>
            {history.length === 0 ? <p className="muted">{busy ? "Loading…" : "No plans yet. Plan your first day on the Home page."}</p> : (
              <div style={{ overflowX: "auto" }}><table className="data num">
                <thead><tr><th>Made</th><th>Type</th><th>Distance</th><th>Vehicles</th><th /></tr></thead>
                <tbody>{history.map((h) => (
                  <tr key={h.id}><td>{h.created_at ? new Date(/Z|[+]/.test(h.created_at) ? h.created_at : `${h.created_at}Z`).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : `#${h.id}`}</td>
                    <td>{h.algorithm === "live-replan" ? "Changed during the day" : h.parent_id ? "Order added or cancelled" : "Day plan"}</td>
                    <td>{(h.distance / 1000).toFixed(1)} km</td><td>{h.vehicles}</td>
                    <td><button className="btn sm" disabled={busy} onClick={() => openRun(h.id)}>Open</button></td></tr>))}</tbody>
              </table></div>
            )}
          </section>
        )}
        {page !== "compare" && <footer className="muted small no-print" style={{ marginTop: 20 }}>Sample orders are simulated. Map data © OpenStreetMap contributors.</footer>}
      </main>
    </div>
  );
}
