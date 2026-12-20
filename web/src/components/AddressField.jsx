import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api.js";

// Address box with area autocomplete, spelling correction and "Find on map".
// near: the kitchens as [[lat, lon], ...]. anywhere: look in the whole world (a kitchen's own address).
// onFound gets the geocoder's answer ({lat, lon, corrected_address, approximate, locality}),
// or null when the address is edited or can't be found.
export default function AddressField({ label, value, onChange, onFound, near, anywhere = false }) {
  const [suggest, setSuggest] = useState({ suggestions: [], did_you_mean: null });
  const [found, setFound] = useState(true); // no suggestions until the person types
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const timer = useRef(null);

  // Autocomplete with the street and area names around the kitchen.
  useEffect(() => {
    clearTimeout(timer.current);
    // A kitchen can be in any city, so the area names around the old kitchen don't help there.
    if (found || anywhere || value.trim().length < 2) { setSuggest({ suggestions: [], did_you_mean: null }); return; }
    timer.current = setTimeout(() => api.localities(value, near).then(setSuggest).catch(() => {}), 250);
    return () => clearTimeout(timer.current);
  }, [value, found]);

  const type = (text) => { onChange(text); setFound(false); setMsg(""); onFound(null); };
  const apply = (name) => { // put the name in place of the words it stands for
    const old = name === suggest.did_you_mean ? suggest.instead_of : suggest.replaces;
    const words = (old ?? "").split(/\s+/).filter(Boolean).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    const all = words.length ? [...value.matchAll(new RegExp(words.join("[\\s,.]+"), "gi"))] : [];
    const at = all.at(-1);
    type(at ? value.slice(0, at.index) + name + value.slice(at.index + at[0].length) : `${value.trim()}, ${name}`);
  };
  async function find() {
    setBusy(true); setMsg("");
    try {
      const r = await api.geocode(value, near, anywhere);
      setFound(true);
      const notes = [];
      if (r.corrected_address !== value) notes.push(`Corrected to "${r.corrected_address}".`);
      if (r.approximate) notes.push(`The exact house was not found, so the pin is in the middle of ${r.locality}. Drag it to the right spot.`);
      setMsg(notes.join(" ") || "Found. Drag the pin if it's a little off.");
      onFound(r);
    } catch (e) {
      setMsg(`Not found. Check the spelling, or click the map instead. (${e.message.slice(0, 80)})`);
      onFound(null);
    } finally { setBusy(false); }
  }

  const options = [...new Set([suggest.did_you_mean, ...suggest.suggestions].filter(Boolean))].slice(0, 6);
  return (
    <div>
      <div className="relative">
        <label className="field">{label}
          <input className="input" placeholder="House number, street, area" value={value} autoComplete="off"
            onChange={(e) => type(e.target.value)} onKeyDown={(e) => e.key === "Enter" && value && find()} /></label>
        {options.length > 0 && (
          <div className="card" style={{ position: "absolute", zIndex: 50, left: 0, right: 0, padding: 6, marginTop: 4 }}>
            {options.map((x) => (
              <button key={x} style={{ display: "block", width: "100%", textAlign: "left", padding: "6px 10px", color: x === suggest.did_you_mean ? "var(--accent)" : undefined }}
                onClick={() => apply(x)}>{x === suggest.did_you_mean ? `Did you mean ${x}?` : x}</button>
            ))}
          </div>
        )}
      </div>
      <button disabled={!value || busy} onClick={find} className="btn sm" style={{ margin: "8px 0" }}>{busy ? "Finding…" : "Find on map"}</button>
      {msg && <p className="small warn" style={{ marginBottom: 8 }}>{msg}</p>}
    </div>
  );
}
