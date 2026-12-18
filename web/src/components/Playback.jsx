import { useEffect, useRef } from "react";
import Icon from "./Icons.jsx";
import { minutesToClock } from "../lib/orders.js";

// Play / pause / speed / scrub through the planned day.
export default function Playback({ dayStart, end, t, setT, playing, setPlaying, speed, setSpeed, children }) {
  const last = useRef(null);
  useEffect(() => {
    if (!playing) return;
    let raf;
    const step = (now) => {
      if (last.current == null) last.current = now;
      const dt = (now - last.current) / 1000;
      if (dt >= 0.04) { // ~25 updates a second is smooth enough and cheap
        last.current = now;
        setT((x) => Math.min(end, x + dt * speed));
      }
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => { cancelAnimationFrame(raf); last.current = null; };
  }, [playing, speed, end, setT]);
  useEffect(() => { if (playing && t >= end) setPlaying(false); }, [playing, t, end, setPlaying]);

  return (
    <div style={{ marginTop: 12 }}>
      <div className="row">
        <button className="btn go" onClick={() => { if (t >= end) setT(0); setPlaying(!playing); }}>
          <Icon name={playing ? "pause" : "play"} size={16} />{playing ? "Pause" : t >= end ? "Replay the day" : t > 0 ? "Continue" : "Play the day"}
        </button>
        <b className="num" style={{ fontSize: 20 }}>{minutesToClock(dayStart, t)}</b>
        <input className="slider" type="range" min="0" max={end} step="0.5" value={t} aria-label="Time of day"
          onChange={(e) => { setPlaying(false); setT(+e.target.value); }} />
        <select className="btn sm" value={speed} aria-label="Playback speed" onChange={(e) => setSpeed(+e.target.value)}>
          <option value={2}>Slow</option><option value={6}>Normal</option><option value={15}>Fast</option><option value={40}>Very fast</option>
        </select>
      </div>
      {children}
    </div>
  );
}
