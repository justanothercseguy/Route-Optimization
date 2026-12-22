import { useEffect, useMemo, useState } from "react";
import Icon from "./Icons.jsx";
import Playback from "./Playback.jsx";
import RouteMap from "./RouteMap.jsx";
import { deliveredIds } from "./Panels.jsx";
import { api } from "../lib/api.js";
import { indexStops, scooterState } from "../lib/orders.js";

const DRIVER = ["#3987e5"], OURS = ["#e8711a"];
const NONE = new Set();
const day = (d) => new Date(`${d}T12:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
const hm = (min) => { const m = Math.round(min); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`; };

// One figure for both routes. `less` = how much smaller ours is.
function Figure({ title, driver, ours, less, good }) {
  return (
    <section className="card">
      <div className="muted small">{title}</div>
      <div className="kv"><span className="row" style={{ gap: 7 }}><i className="dot" style={{ color: DRIVER[0] }} />Driver</span><b className="num">{driver}</b></div>
      <div className="kv"><span className="row" style={{ gap: 7 }}><i className="dot" style={{ color: OURS[0] }} />Our plan</span><b className="num">{ours}</b></div>
      <b className={good == null ? "muted" : good ? "good" : "bad"}>{less}</b>
    </section>
  );
}

function VanMap({ title, color, route, data, orders, t }) {
  const result = useMemo(() => ({ routes: [route] }), [route]);
  const stops = useMemo(() => indexStops(result), [result]);
  const done = useMemo(() => deliveredIds(result, t), [result, t]);
  const homes = useMemo(() => [{ ...data.station, name: "Amazon station" }], [data]);
  const state = scooterState(route, t);
  return (
    <section className="card">
      <div className="row between wrap" style={{ marginBottom: 10 }}>
        <h2 className="row" style={{ gap: 8 }}><i className="dot" style={{ color: color[0] }} />{title}</h2>
        <span className="muted small num">{done.size} of {orders.length} delivered</span></div>
      <div className="mapbox" style={{ height: 430 }}>
        <RouteMap homes={homes} fitHomes={false} orders={orders} result={result} stops={stops} delivered={done} left={NONE}
          colors={color} vehicle="Van" scooters={[state]} /></div>
    </section>
  );
}

// The fair test on all held-out routes (read from results/ by the API), shown even with no routes to open.
function Summary({ summary }) {
  const all = summary.at(-1);
  if (!all) return null;
  return (
    <section className="card">
      <h2>All {all.routes} routes in the test</h2>
      <p className="muted small">Each route was planned from scratch by our planner and by Google OR-Tools, each with one CPU thread and 2 seconds, and compared with what the driver actually drove. These {all.routes} routes were held back: the planner was tuned on other routes, never on these.</p>
      <div style={{ overflowX: "auto" }}><table className="data num">
        <thead><tr><th>City</th><th>Routes</th><th>Average stops</th><th>Less driving than OR-Tools</th><th>Better than OR-Tools on</th><th>Less driving than the driver</th><th>OR-Tools vs the driver</th><th>Shorter whole day</th><th>Late: driver / OR-Tools / ours</th></tr></thead>
        <tbody>{summary.map((r) => <tr key={r.city} style={r === all ? { fontWeight: 600 } : undefined}><td>{r.city}</td><td>{r.routes}</td><td>{r.stops}</td><td>{r.ours_vs_ortools_pct}%</td><td>{r.better_than_ortools} of {r.routes}</td><td>{r.ours_vs_driver_pct}%</td><td>{r.ortools_vs_driver_pct}%</td><td>{r.shorter_day_pct}%</td><td>{r.driver_late} / {r.ortools_late} / {r.ours_late}</td></tr>)}</tbody>
      </table></div>
      <p className="muted small" style={{ marginTop: 12 }}>
        To be fair to the drivers: "less driving" is on paper. Driving times are Amazon's estimates, and drivers also think about parking, building entrances, safety and customer habits, which the data doesn't show. The comparison with OR-Tools is the like-for-like one: same data, same rules, same time.
        Source: {all.source}.
        The whole day shrinks less than the driving does, because most of it is spent handing over packages. The routes you can open here are simply the first three per city in Amazon's file, not our best ones.
        Amazon moved the locations slightly for privacy. Data: 2021 Amazon Last Mile Routing Research Challenge, CC BY-NC 4.0.</p>
    </section>
  );
}

// Real Amazon routes: what the driver drove, next to what our planner would have done.
export default function AmazonView() {
  const [routes, setRoutes] = useState(null);
  const [summary, setSummary] = useState([]);
  const [city, setCity] = useState("Seattle");
  const [id, setId] = useState(null);
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(15);

  useEffect(() => {
    api.amazonRoutes().then((r) => { setRoutes(r); setId((r.find((x) => x.city === "Seattle") ?? r[0])?.id ?? null); })
      .catch((e) => setError(e.message === "Failed to fetch" ? "Couldn't reach the planning server. On the free plan it sleeps when nobody uses it and takes about a minute to wake up, so please refresh in a minute." : e.message));
    api.amazonSummary().then(setSummary).catch(() => {});
  }, []);
  useEffect(() => {
    if (!id) return;
    let stale = false;
    setData(null); setPlaying(false); setT(0); setError("");
    api.amazonCompare(id).then((d) => !stale && setData(d)).catch((e) => !stale && setError(e.message));
    return () => { stale = true; };
  }, [id]);
  const orders = useMemo(() => (data?.stops ?? []).map((s) => ({
    id: s.id, name: `Stop ${s.id}`, address: `${s.packages} ${s.packages === 1 ? "package" : "packages"}`, lat: s.lat, lon: s.lon,
    window_start: s.window?.[0], window_end: s.window?.[1] })), [data]);

  if (error) return <div className="alert red" role="alert"><Icon name="alert" />{error}</div>;
  if (!routes) return <p className="muted">Loading…</p>;
  if (!routes.length) return <div className="stack"><Summary summary={summary} /></div>;

  const cities = [...new Set(routes.map((r) => r.city))];
  const pickCity = (c) => { setCity(c); setId(routes.find((r) => r.city === c).id); };
  const all = summary.at(-1);
  const d = data?.driver, o = data?.ours;
  const pct = (a, b) => Math.round((100 * (a - b)) / a);
  const change = (a, b, unit) => (a === b ? "Same" : `${unit(Math.abs(a - b))} ${a > b ? "less" : "more"}${a ? ` (${Math.abs(pct(a, b))}%)` : ""}`);
  return (
    <div className="stack">
      <section className="card">
        <div className="row between wrap" style={{ gap: 16 }}>
          <div style={{ maxWidth: 620 }}>
            <h2>Can we beat a real Amazon driver?</h2>
            <p className="muted">These are real delivery days from 2018. Our planner gets the same stops, packages, time slots and driving times the driver had, and builds its route from scratch: it never sees the order the driver chose.</p></div>
          {all && <div><b className="num good" style={{ fontSize: 30, lineHeight: 1.1 }}>{all.ours_vs_ortools_pct}%</b>
            <div className="muted small">less driving than Google OR-Tools<br />(same stops, same 2 s), better on {all.better_than_ortools} of {all.routes} routes</div></div>}
        </div>
        <div className="chips" style={{ marginTop: 14 }}>{cities.map((c) => <button key={c} className={`chip ${c === city ? "on" : ""}`} onClick={() => pickCity(c)}>{c}</button>)}</div>
        <div className="chips" style={{ marginTop: 8 }}>{routes.filter((r) => r.city === city).map((r) => (
          <button key={r.id} className={`chip ${r.id === id ? "on" : ""}`} onClick={() => setId(r.id)}>{day(r.date)}, {r.stops} stops, {r.packages} packages</button>))}</div>
      </section>
      {!data ? <section className="card"><p className="muted">Planning this route from scratch. This takes about 6 seconds…</p></section> : (
        <>
          <div className="figures">
            <Figure title="Driving time" driver={hm(d.drive_min)} ours={hm(o.drive_min)} less={change(d.drive_min, o.drive_min, hm)} good={o.drive_min <= d.drive_min} />
            {d.distance_km != null && o.distance_km != null &&
              <Figure title="Distance (estimated on real streets)" driver={`${d.distance_km} km`} ours={`${o.distance_km} km`} less={change(d.distance_km, o.distance_km, (x) => `${x.toFixed(1)} km`)} good={o.distance_km <= d.distance_km} />}
            <Figure title={`Back at the station (left ${data.start})`} driver={d.return} ours={o.return}
              less={Math.round(d.return_min) === Math.round(o.return_min) ? "Same" : `${hm(Math.abs(d.return_min - o.return_min))} ${o.return_min < d.return_min ? "earlier" : "later"}`} good={o.return_min <= d.return_min} />
            <Figure title="Late deliveries" driver={d.late_stops} ours={o.late_stops} good={d.late_stops === o.late_stops ? null : o.late_stops < d.late_stops}
              less={d.late_stops === o.late_stops ? (d.late_stops ? "Same" : "Both on time") : `${Math.abs(d.late_stops - o.late_stops)} ${o.late_stops < d.late_stops ? "fewer" : "more"}`} />
          </div>
          <section className="card" style={{ paddingTop: 4 }}>
            <Playback dayStart={data.start} end={Math.max(d.return_min, o.return_min)} t={t} setT={setT} playing={playing} setPlaying={setPlaying} speed={speed} setSpeed={setSpeed} /></section>
          <div className="pair">
            <VanMap title="What the driver did" color={DRIVER} route={d} data={data} orders={orders} t={t} />
            <VanMap title="Our plan" color={OURS} route={o} data={data} orders={orders} t={t} />
          </div>
        </>
      )}
      <Summary summary={summary} />
    </div>
  );
}
