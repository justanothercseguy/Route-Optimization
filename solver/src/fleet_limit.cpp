#include "vrp/fleet_limit.hpp"

#include <algorithm>
#include <cmath>
#include <numeric>
#include <random>

#include "vrp/construction/insertion.hpp"

namespace vrp {

namespace {

// The vehicles' days (one or more trips each) plus their prefix/suffix caches. There are always exactly
// num_vehicles routes; unused vehicles are empty routes.
struct Fleet {
    const Instance& inst;
    int reload_node;  // index of the reload node, or -1 (it may appear many times)
    std::vector<Route> routes;
    std::vector<RouteCache> caches;

    Fleet(const Instance& i, int reload, std::vector<Route> r) : inst(i), reload_node(reload), routes(std::move(r)) {
        routes.resize(std::max(1, inst.num_vehicles));
        caches.resize(routes.size());
        for (size_t k = 0; k < routes.size(); ++k) rebuild(k);
    }
    void rebuild(size_t k) { caches[k].build(inst, routes[k]); }

    // Cheapest feasible position over all routes. With skip > 0 each route is ignored with
    // that probability, which stops the greedy rebuild from repeating itself.
    bool insert(int u, std::mt19937_64* rng = nullptr, double skip = 0) {
        std::uniform_real_distribution<double> unif(0, 1);
        Insertion best;
        size_t where = 0;
        bool tried_empty = false;
        for (size_t k = 0; k < routes.size(); ++k) {
            if (routes[k].empty()) {  // all empty vehicles are the same
                if (tried_empty) continue;
                tried_empty = true;
            }
            if (rng && unif(*rng) < skip) continue;
            const Insertion ins = best_insertion(inst, caches[k], u, reload_node);
            if (ins.pos >= 0 && ins.cost < best.cost) best = ins, where = k;
        }
        if (best.pos < 0) return false;
        apply_insertion(routes[where], best, u, reload_node);
        rebuild(where);
        return true;
    }

    double distance() const {
        double d = 0;
        for (const auto& r : routes) d += route_distance(inst, r);
        return d;
    }
};

// Drops reloads that do nothing: at either end of the day, or two in a row.
void tidy(const Instance& inst, Route& r) {
    Route out;
    for (int c : r)
        if (!inst.nodes[c].reload || (!out.empty() && !inst.nodes[out.back()].reload)) out.push_back(c);
    while (!out.empty() && inst.nodes[out.back()].reload) out.pop_back();
    r = out;
}

bool route_feasible(const Instance& inst, const RouteCache& rc) {
    if (inst.time_dependent()) return rc.fwd_ok.back() && rc.prefix.back().load <= inst.capacity + 1e-6;
    return rc.prefix.back().feasible(inst);
}

// Assigns whole trips to vehicles: longest trip first, each to the least busy vehicle that
// can fit it before, between or after the trips it already has (the LPT rule from machine
// scheduling). Trips that fit nowhere are returned.
std::vector<Route> chain_trips(const Instance& inst, int reload_node, std::vector<Route> trips,
                               std::vector<Route>& vehicles) {
    auto duration = [&](const Route& r) {
        RouteCache rc;
        rc.build(inst, r);
        return rc.prefix.back().duration;
    };
    std::vector<std::pair<double, size_t>> order;
    for (size_t i = 0; i < trips.size(); ++i) order.emplace_back(-duration(trips[i]), i);
    std::sort(order.begin(), order.end());
    std::vector<double> busy(vehicles.size(), 0);
    std::vector<Route> left;
    for (auto& [neg, i] : order) {
        const Route& trip = trips[i];
        std::vector<size_t> by_load(vehicles.size());
        std::iota(by_load.begin(), by_load.end(), 0);
        std::stable_sort(by_load.begin(), by_load.end(), [&](size_t a, size_t b) { return busy[a] < busy[b]; });
        bool placed = false;
        for (size_t k : by_load) {
            const Route& v = vehicles[k];
            for (size_t p = 0; p <= v.size() && !placed; ++p) {
                const bool boundary = p == 0 || p == v.size() || v[p] == reload_node;
                if (!boundary || (!v.empty() && reload_node < 0)) continue;
                Route cand(v.begin(), v.begin() + p);
                if (p > 0) cand.push_back(reload_node);
                cand.insert(cand.end(), trip.begin(), trip.end());
                if (p == 0 && !v.empty()) cand.push_back(reload_node);
                cand.insert(cand.end(), v.begin() + p, v.end());
                RouteCache rc;
                rc.build(inst, cand);
                if (!route_feasible(inst, rc)) continue;
                vehicles[k] = cand;
                busy[k] -= neg;
                placed = true;
            }
            if (placed) break;
        }
        if (!placed) left.push_back(trip);
    }
    return left;
}

bool servable_alone(const Instance& inst, int u) {
    RouteCache empty;
    empty.build(inst, {});
    return best_insertion(inst, empty, u).pos >= 0;
}

double due_sum(const Instance& inst, const std::vector<int>& pool) {
    double s = 0;
    for (int c : pool) s += std::min(inst.nodes[c].due, inst.nodes[0].due);
    return s;
}

// Swap a left-out stop with a planned one that has a later deadline, while that works.
// Every swap raises the total deadline of the pool, so this terminates.
void prefer_early_deadlines(Fleet& f, std::vector<int>& pool) {
    const auto& nodes = f.inst.nodes;
    for (bool changed = true; changed;) {
        changed = false;
        std::sort(pool.begin(), pool.end(), [&](int a, int b) { return nodes[a].due < nodes[b].due; });
        for (int& p : pool) {
            for (size_t k = 0; k < f.routes.size() && !changed; ++k) {
                for (size_t i = 0; i < f.routes[k].size(); ++i) {
                    const int c = f.routes[k][i];
                    if (nodes[c].reload || nodes[c].due <= nodes[p].due + 1e-6) continue;
                    Route r = f.routes[k];
                    r.erase(r.begin() + i);
                    RouteCache rc;
                    rc.build(f.inst, r);
                    const Insertion ins = best_insertion(f.inst, rc, p);
                    if (ins.pos < 0) continue;
                    apply_insertion(r, ins, p);
                    tidy(f.inst, r);
                    f.routes[k] = r;
                    f.rebuild(k);
                    p = c;
                    changed = true;
                    break;
                }
            }
            if (changed) break;
        }
    }
}

}  // namespace

FleetFit fit_to_fleet(const Instance& base, const Solution& start, Clock::time_point deadline,
                      unsigned long long seed) {
    const int n = base.size();  // customers are 1..n-1; n is the reload node when trips are allowed
    const Instance expanded = base.multi_trip ? base.with_reloads(1) : Instance{};
    const Instance& inst = base.multi_trip ? expanded : base;
    const int reload_node = base.multi_trip ? n : -1;

    std::vector<Route> routes = start.routes;
    for (auto& r : routes)
        for (int& c : r)
            if (c == 0) c = reload_node;
    bool ok = start.vehicles_used() <= base.num_vehicles;
    std::vector<char> routed(inst.size(), 0);
    for (const auto& r : routes) {
        RouteCache rc;
        rc.build(inst, r);
        ok = ok && route_feasible(inst, rc);
        for (int c : r) routed[c] = 1;
    }
    ok = ok && std::count(routed.begin() + 1, routed.begin() + n, 0) == 0;
    if (ok) return {start, {}};

    // Stops no vehicle could serve even on its own can never be placed.
    std::vector<int> impossible, pool;
    std::vector<char> servable(inst.size(), 1);
    for (int c = 1; c < n; ++c)
        if (!servable_alone(inst, c)) servable[c] = 0, impossible.push_back(c);
    for (auto& r : routes) {
        r.erase(std::remove_if(r.begin(), r.end(), [&](int c) { return !servable[c]; }), r.end());
        tidy(inst, r);
        RouteCache rc;
        rc.build(inst, r);
        if (route_feasible(inst, rc)) continue;
        Route rebuilt;  // a late route (e.g. roads got slower): keep the stops that still fit
        rc.build(inst, rebuilt);
        for (int c : r) {
            if (c == reload_node) continue;
            const Insertion ins = best_insertion(inst, rc, c, reload_node);
            if (ins.pos < 0) continue;
            apply_insertion(rebuilt, ins, c, reload_node);
            rc.build(inst, rebuilt);
        }
        r = rebuilt;
    }

    const size_t m = static_cast<size_t>(std::max(1, base.num_vehicles));
    routes.erase(std::remove_if(routes.begin(), routes.end(), [](const Route& r) { return r.empty(); }), routes.end());
    if (routes.size() > m) {  // too many routes: turn them into second, third... trips
        std::vector<Route> trips;
        for (const auto& r : routes) {
            trips.emplace_back();
            for (int c : r) {
                if (c == reload_node) trips.emplace_back();
                else trips.back().push_back(c);
            }
        }
        // First give every vehicle one of the fullest trips when reloading is not allowed.
        std::stable_sort(trips.begin(), trips.end(),
                         [](const Route& a, const Route& b) { return a.size() > b.size(); });
        routes.assign(m, {});
        if (reload_node < 0) std::copy(trips.begin(), trips.begin() + m, routes.begin());
        else chain_trips(inst, reload_node, trips, routes);
    }
    std::fill(routed.begin(), routed.end(), 0);
    for (const auto& r : routes)
        for (int c : r) routed[c] = 1;
    for (int c = 1; c < n; ++c)
        if (!routed[c] && servable[c]) pool.push_back(c);

    Fleet cur(inst, reload_node, routes);
    std::mt19937_64 rng(seed);
    std::uniform_real_distribution<double> unif(0, 1);
    std::vector<int> still_out;
    for (int c : pool)
        if (!cur.insert(c)) still_out.push_back(c);
    pool = still_out;

    std::vector<Route> best = cur.routes;
    std::vector<int> best_pool = pool;
    double best_dist = cur.distance(), cur_dist = best_dist, best_due = due_sum(inst, pool);

    // related[u]: all stops, the ones closest to u in space and time first (built on demand).
    std::vector<std::vector<int>> related(n);
    const double horizon = std::max(1e-9, inst.nodes[0].due - inst.nodes[0].ready);
    double max_dist = 1e-9;
    for (int c = 1; c < n; ++c) max_dist = std::max(max_dist, inst.dist(0, c));
    auto middle = [&](int c) {
        return (std::max(inst.nodes[c].ready, inst.nodes[0].ready) + std::min(inst.nodes[c].due, inst.nodes[0].due)) / 2;
    };
    auto related_to = [&](int u) -> const std::vector<int>& {
        auto& v = related[u];
        if (v.empty()) {
            std::vector<double> score(n);
            for (int c = 1; c < n; ++c) {
                score[c] = inst.dist(u, c) / max_dist + std::abs(middle(u) - middle(c)) / horizon;
                if (c != u) v.push_back(c);
            }
            std::sort(v.begin(), v.end(), [&](int a, int b) { return score[a] < score[b]; });
        }
        return v;
    };

    std::vector<double> absence(n, 1.0);
    auto absence_sum = [&](const std::vector<int>& p) {
        double s = 0;
        for (int c : p) s += absence[c];
        return s;
    };
    const double temperature = 0.02 * best_dist / std::max(1, n);  // small detours are fine

    while (!best_pool.empty() && Clock::now() < deadline) {
        const int u = pool[rng() % pool.size()];
        const auto& rel = related_to(u);
        if (rel.empty()) break;

        // Ruin.
        std::vector<char> remove(inst.size(), 0);  // the reload node is never marked
        std::vector<int> pending = pool;
        const int q = 1 + static_cast<int>(rng() % std::min<size_t>(20, rel.size()));
        for (int tries = 0, taken = 0; tries < 4 * q && taken < q; ++tries) {
            const int c = rel[static_cast<size_t>(std::pow(unif(rng), 3.0) * rel.size())];
            if (remove[c] || std::find(pool.begin(), pool.end(), c) != pool.end()) continue;
            remove[c] = 1;
            pending.push_back(c);
            ++taken;
        }
        const std::vector<Route> before = cur.routes;
        for (size_t k = 0; k < cur.routes.size(); ++k) {
            auto& r = cur.routes[k];
            const size_t len = r.size();
            r.erase(std::remove_if(r.begin(), r.end(), [&](int c) { return remove[c]; }), r.end());
            if (r.size() != len) tidy(inst, r), cur.rebuild(k);
        }

        // Recreate, in one of several orders.
        std::shuffle(pending.begin(), pending.end(), rng);
        const auto& nd = inst.nodes;
        switch (rng() % 5) {
            case 0: break;
            case 1: std::stable_sort(pending.begin(), pending.end(), [&](int a, int b) { return nd[a].due < nd[b].due; }); break;
            case 2: std::stable_sort(pending.begin(), pending.end(), [&](int a, int b) { return nd[a].due - nd[a].ready < nd[b].due - nd[b].ready; }); break;
            case 3: std::stable_sort(pending.begin(), pending.end(), [&](int a, int b) { return nd[a].demand > nd[b].demand; }); break;
            default: std::stable_sort(pending.begin(), pending.end(), [&](int a, int b) { return absence[a] > absence[b]; });
        }
        std::vector<int> out;
        for (int c : pending)
            if (!cur.insert(c, &rng, 0.1)) out.push_back(c);

        // Accept fewer / easier left-out stops, or a similar distance with no more of them.
        const double d = cur.distance();
        const bool accept = absence_sum(out) < absence_sum(pool) ||
                            (out.size() <= pool.size() && d < cur_dist - temperature * std::log(1.0 - unif(rng)));
        for (int c : out) absence[c] += 1;
        if (!accept) {
            for (size_t k = 0; k < before.size(); ++k)
                if (cur.routes[k] != before[k]) cur.routes[k] = before[k], cur.rebuild(k);
            continue;
        }
        pool = out;
        cur_dist = d;
        const double due = due_sum(inst, pool);
        if (pool.size() < best_pool.size() ||
            (pool.size() == best_pool.size() && (due > best_due + 1e-6 || (due > best_due - 1e-6 && d < best_dist)))) {
            best = cur.routes;
            best_pool = pool;
            best_dist = d;
            best_due = due;
        }
        if (pool.empty()) break;
    }

    Fleet result(inst, reload_node, best);
    prefer_early_deadlines(result, best_pool);
    FleetFit fit{{result.routes}, best_pool};
    fit.solution.remove_empty_routes();
    for (auto& r : fit.solution.routes)
        for (int& c : r)
            if (c == reload_node) c = 0;
    fit.unassigned.insert(fit.unassigned.end(), impossible.begin(), impossible.end());
    std::sort(fit.unassigned.begin(), fit.unassigned.end());
    return fit;
}

void insert_leftovers(const Instance& base, Solution& sol, std::vector<int>& left) {
    const Instance expanded = base.multi_trip ? base.with_reloads(1) : Instance{};
    const Instance& inst = base.multi_trip ? expanded : base;
    const int reload_node = base.multi_trip ? base.size() : -1;
    std::sort(left.begin(), left.end(), [&](int a, int b) { return inst.nodes[a].due < inst.nodes[b].due; });
    sol.remove_empty_routes();
    for (auto& r : sol.routes)
        for (int& c : r)
            if (c == 0) c = reload_node;
    Fleet f(inst, reload_node, sol.routes);
    std::vector<int> still_out;
    for (int c : left)
        if (!f.insert(c)) still_out.push_back(c);
    sol.routes = f.routes;
    for (auto& r : sol.routes)
        for (int& c : r)
            if (c == reload_node) c = 0;
    left = still_out;
}

}  // namespace vrp
