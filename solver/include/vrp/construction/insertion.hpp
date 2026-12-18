// Cheapest feasible insertion of one stop into one route. Shared by the construction
// heuristics and the fleet-limit search.
#pragma once

#include <algorithm>
#include <limits>

#include "vrp/route_cache.hpp"
#include "vrp/segment.hpp"

namespace vrp {

struct Insertion {
    double cost = std::numeric_limits<double>::infinity();  // added distance
    int pos = -1;            // insert after seq[pos]
    enum { None, Before, After } reload = None;  // also add a depot reload next to the stop
};

// Can nodes[0..count) be inserted between positions p and p+1?
// O(count) static; O(count * slots crossed) with traffic.
inline bool insertion_feasible(const Instance& inst, const RouteCache& rc, int p, const int* nodes, int count) {
    Segment s = rc.prefix[p];
    for (int i = 0; i < count; ++i) s = concat(inst, s, Segment::single(inst, nodes[i]));
    if (!inst.time_dependent()) return concat(inst, s, rc.suffix[p + 1]).feasible(inst);
    if (joined_load(s, rc.suffix[p + 1]) > inst.capacity + 1e-6 || !rc.fwd_ok[p]) return false;
    int cur = rc.seq[p];
    double start = rc.fwd_start[p], service = p == 0 ? 0.0 : inst.nodes[cur].service;
    for (int i = 0; i < count; ++i) {
        const Node& nd = inst.nodes[nodes[i]];
        start = std::max(inst.arrive(cur, nodes[i], start + service), nd.ready);
        if (start > nd.due + 1e-6) return false;
        cur = nodes[i];
        service = nd.service;
    }
    const int b = rc.seq[p + 1];
    return std::max(inst.arrive(cur, b, start + service), inst.nodes[b].ready) <= rc.latest[p + 1] + 1e-6;
}

// Cheapest feasible position for u in the route summarised by `rc`. O(L).
// With a reload node, also tries starting a new trip at u or ending one after it.
inline Insertion best_insertion(const Instance& inst, const RouteCache& rc, int u, int reload_node = -1) {
    Insertion best;
    for (int p = 0; p + 1 < static_cast<int>(rc.seq.size()); ++p) {
        const int a = rc.seq[p], b = rc.seq[p + 1];
        const double removed = inst.dist(a, b);
        const double delta = inst.dist(a, u) + inst.dist(u, b) - removed;
        // O(1) cost filter before each feasibility check.
        if (delta < best.cost && insertion_feasible(inst, rc, p, &u, 1)) best = {delta, p, Insertion::None};
        if (reload_node < 0 || rc.seq.size() <= 2) continue;
        const int before[2] = {reload_node, u}, after[2] = {u, reload_node};
        const double d_before = inst.dist(a, 0) + inst.dist(0, u) + inst.dist(u, b) - removed;
        if (p > 0 && d_before < best.cost && insertion_feasible(inst, rc, p, before, 2))
            best = {d_before, p, Insertion::Before};
        const double d_after = inst.dist(a, u) + inst.dist(u, 0) + inst.dist(0, b) - removed;
        if (b != 0 && d_after < best.cost && insertion_feasible(inst, rc, p, after, 2))
            best = {d_after, p, Insertion::After};
    }
    return best;
}

inline void apply_insertion(Route& r, const Insertion& ins, int u, int reload_node = -1) {
    auto at = r.insert(r.begin() + ins.pos, u);
    if (ins.reload == Insertion::Before) r.insert(at, reload_node);
    if (ins.reload == Insertion::After) r.insert(at + 1, reload_node);
}

}  // namespace vrp
