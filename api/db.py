"""Storage: PostgreSQL in production (e.g. a free Neon/Supabase database via
DATABASE_URL), SQLite file locally so the app runs with zero setup."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from sqlalchemy import (JSON, Column, DateTime, Float, Integer, LargeBinary, MetaData, String, Table, Text,
                        and_, create_engine, insert, select, update)

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./route_optimizer.db")
if DATABASE_URL.startswith("postgres://"):  # Heroku/Render style URLs
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

engine = create_engine(DATABASE_URL, pool_pre_ping=True, future=True)
meta = MetaData()

runs = Table(
    "runs", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("created_at", DateTime(timezone=True)),
    Column("name", String(200)),
    Column("algorithm", String(100)),
    Column("distance", Float),
    Column("vehicles", Integer),
    Column("feasible", Integer),
    Column("request", JSON),    # the plan as the user sent it (orders, depot, ...)
    Column("instance", JSON),   # the solver instance built from it
    Column("solution", JSON),   # solver output
    Column("parent_id", Integer, nullable=True),  # re-optimisation chain
)

location_cache = Table(
    "location_cache", meta,
    Column("key", String(300), primary_key=True),  # normalised address
    Column("lat", Float), Column("lon", Float),
    Column("display", Text),
    Column("confirmed", Integer, default=0),
    Column("created_at", DateTime(timezone=True)),
)


locality_aliases = Table(
    "locality_aliases", meta,
    Column("spelling", String(200), primary_key=True),  # normalised spelling users typed
    Column("locality", String(200)),                     # canonical locality it means
    Column("created_at", DateTime(timezone=True)),
)


road_events = Table(
    "road_events", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("u", Integer), Column("v", Integer),          # edge in the map it was marked on
    Column("kind", String(20)),                          # closed | slow
    Column("factor", Float),                             # slow: travel time multiplier
    Column("both_directions", Integer, default=1),
    Column("source", String(20)),                        # dispatcher | driver
    Column("note", Text),
    Column("line", JSON),                                # [[lat, lon], [lat, lon]]: where the road is
    Column("active", Integer, default=1),
    Column("created_at", DateTime(timezone=True)),
)

road_speeds = Table(  # by position, so that they fit every downloaded map
    "road_speeds", meta,
    *(Column(c, Float, primary_key=True) for c in ("lat1", "lon1", "lat2", "lon2")),
    Column("hour", Integer, primary_key=True),  # hour of day the speed was observed (-1 = any)
    Column("factor", Float), Column("samples", Integer),
    Column("updated_at", DateTime(timezone=True)),
)


# Downloaded street maps, gzipped. Free hosts (Render) wipe the disk on every restart, so the
# maps are also kept here and written back to disk at start-up instead of downloading again.
map_files = Table(
    "map_files", meta,
    Column("name", String(200), primary_key=True),  # e.g. "3f2a9c01b7de/graph.json"
    Column("data", LargeBinary),
    Column("updated_at", DateTime(timezone=True)),
)


def init_db() -> None:
    meta.create_all(engine)


def save_map_file(name: str, raw: bytes) -> None:
    import gzip
    row = dict(name=name, data=gzip.compress(raw), updated_at=datetime.now(timezone.utc))
    with engine.begin() as c:
        if c.execute(select(map_files.c.name).where(map_files.c.name == name)).first():
            c.execute(update(map_files).where(map_files.c.name == name).values(**row))
        else:
            c.execute(insert(map_files).values(**row))


def restore_map_files(folder) -> int:
    """Write every stored map file that is missing on disk. Returns how many were written."""
    import gzip
    from pathlib import Path
    n = 0
    with engine.connect() as c:
        names = [r[0] for r in c.execute(select(map_files.c.name))]
        for name in names:
            out = Path(folder) / name
            if out.exists():
                continue
            raw = c.execute(select(map_files.c.data).where(map_files.c.name == name)).scalar()
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(gzip.decompress(raw))
            n += 1
    return n


def save_run(name, request, instance, solution, parent_id=None) -> int:
    row = dict(created_at=datetime.now(timezone.utc), name=name, algorithm=solution.get("algorithm"),
               distance=solution.get("distance"), vehicles=solution.get("vehicles"),
               feasible=int(bool(solution.get("feasible"))), request=request,
               instance=instance, solution=solution, parent_id=parent_id)
    with engine.begin() as c:
        return c.execute(insert(runs).values(**row)).inserted_primary_key[0]


def get_run(run_id: int) -> dict | None:
    with engine.begin() as c:
        r = c.execute(select(runs).where(runs.c.id == run_id)).mappings().first()
    return _jsonify(dict(r)) if r else None


def list_runs(limit: int = 50) -> list[dict]:
    cols = [runs.c.id, runs.c.created_at, runs.c.name, runs.c.algorithm, runs.c.distance,
            runs.c.vehicles, runs.c.feasible, runs.c.parent_id]
    with engine.begin() as c:
        rows = c.execute(select(*cols).order_by(runs.c.id.desc()).limit(limit)).mappings().all()
    return [_jsonify(dict(r)) for r in rows]


def cache_get(key: str) -> dict | None:
    with engine.begin() as c:
        r = c.execute(select(location_cache).where(location_cache.c.key == key)).mappings().first()
    return _jsonify(dict(r)) if r else None


def cache_put(key: str, lat: float, lon: float, display: str, confirmed: bool = False) -> None:
    with engine.begin() as c:
        exists = c.execute(select(location_cache.c.key).where(location_cache.c.key == key)).first()
        vals = dict(lat=lat, lon=lon, display=display, confirmed=int(confirmed),
                    created_at=datetime.now(timezone.utc))
        if exists:
            c.execute(update(location_cache).where(location_cache.c.key == key).values(**vals))
        else:
            c.execute(insert(location_cache).values(key=key, **vals))


def _jsonify(d: dict) -> dict:
    for k, v in list(d.items()):
        if isinstance(v, datetime):
            d[k] = v.isoformat()
        elif isinstance(v, str) and k in ("request", "instance", "solution"):
            d[k] = json.loads(v)
    return d


def save_alias(spelling: str, locality: str) -> None:
    with engine.begin() as c:
        exists = c.execute(select(locality_aliases.c.spelling)
                           .where(locality_aliases.c.spelling == spelling)).first()
        if exists:
            c.execute(update(locality_aliases).where(locality_aliases.c.spelling == spelling)
                      .values(locality=locality))
        else:
            c.execute(insert(locality_aliases).values(spelling=spelling, locality=locality,
                                                      created_at=datetime.now(timezone.utc)))


def load_aliases() -> list[tuple[str, str]]:
    with engine.begin() as c:
        return [(r.spelling, r.locality) for r in c.execute(select(locality_aliases))]


def add_road_event(**ev) -> int:
    ev.setdefault("created_at", datetime.now(timezone.utc))
    ev.setdefault("active", 1)
    with engine.begin() as c:
        return c.execute(insert(road_events).values(**ev)).inserted_primary_key[0]


def list_road_events(active_only: bool = True) -> list[dict]:
    q = select(road_events)
    if active_only:
        q = q.where(road_events.c.active == 1)
    with engine.begin() as c:
        return [_jsonify(dict(r)) for r in c.execute(q.order_by(road_events.c.id)).mappings()]


def deactivate_road_event(event_id: int) -> None:
    with engine.begin() as c:
        c.execute(update(road_events).where(road_events.c.id == event_id).values(active=0))


def learned_speeds() -> list[dict]:
    with engine.begin() as c:
        return [dict(r) for r in c.execute(select(road_speeds)).mappings()]


def save_speeds(updates: dict, hour: int = -1) -> None:
    """updates: ((lat1, lon1), (lat2, lon2)) -> factor."""
    now = datetime.now(timezone.utc)
    with engine.begin() as c:
        for (a, b), f in updates.items():
            key = dict(zip(("lat1", "lon1", "lat2", "lon2"), (*a, *b)), hour=hour)
            cond = and_(*(road_speeds.c[k] == v for k, v in key.items()))
            row = c.execute(select(road_speeds).where(cond)).first()
            if row:
                c.execute(update(road_speeds).where(cond).values(factor=f, samples=row.samples + 1, updated_at=now))
            else:
                c.execute(insert(road_speeds).values(**key, factor=f, samples=1, updated_at=now))
