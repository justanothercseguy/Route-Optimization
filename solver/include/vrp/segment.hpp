// Route segments with O(1) concatenation — the key trick behind O(1)
// feasibility checks in local search.
//
// Idea (Kindervater & Savelsbergh 1997; Vidal et al. 2013): summarise any
// sub-sequence of stops by a handful of numbers. Two summaries can be glued
// together in O(1), giving the summary of the joined sequence. If we precompute
// the summary of every prefix and every suffix of a route (O(n) once per route),
// then any move that rebuilds a route as  prefix + (a few stops) + suffix  can be
// checked for time windows and capacity in O(1), with no re-simulation.
//
// Summary of a segment (service-start times):
//   duration   minimum total time from starting service at the first stop to
//              finishing service at the last stop (travel + service + waiting)
//   time_warp  how much we would have to "go back in time" to be on time;
//              0 means the segment is time-feasible
//   earliest   earliest time service can start at the first stop
//   latest     latest time service can start at the first stop without lateness
//   load       demand carried on the heaviest trip inside the segment (one trip = total demand)
//   head, tail demand before the first / after the last reload (only with multi-trip).
//              Glueing a and b joins a's tail and b's head into one trip, so capacity
//              stays an O(1) check even when a route reloads at the depot.
//   distance   total travel distance inside the segment
#pragma once

#include <algorithm>

#include "vrp/instance.hpp"

namespace vrp {

struct Segment {
    int first = -1, last = -1;
    double duration = 0, time_warp = 0, earliest = 0, latest = 0, load = 0, distance = 0;
    double head = 0, tail = 0;
    bool reload = false;  // contains a reload

    static Segment single(const Instance& inst, int v) {
        const Node& n = inst.nodes[v];
        Segment s;
        s.first = s.last = v;
        s.duration = n.service;
        s.earliest = n.ready;
        s.latest = n.due;
        s.load = s.head = s.tail = n.demand;
        s.reload = n.reload;
        return s;
    }

    bool feasible(const Instance& inst, double eps = 1e-6) const {
        return time_warp <= eps && load <= inst.capacity + eps;
    }
};

// Heaviest trip when a is followed by b.
inline double joined_load(const Segment& a, const Segment& b) {
    return std::max({a.load, b.load, a.tail + b.head});
}

// Glue a then b (travel from a.last to b.first). O(1).
inline Segment concat(const Instance& inst, const Segment& a, const Segment& b) {
    if (a.first < 0) return b;
    if (b.first < 0) return a;
    const double t = inst.time(a.last, b.first);
    const double delta = a.duration - a.time_warp + t;          // offset of b's start
    const double wait = std::max(b.earliest - delta - a.latest, 0.0);
    const double warp = std::max(a.earliest + delta - b.latest, 0.0);
    Segment r;
    r.first = a.first;
    r.last = b.last;
    r.duration = a.duration + b.duration + t + wait;
    r.time_warp = a.time_warp + b.time_warp + warp;
    r.earliest = std::max(b.earliest - delta, a.earliest) - wait;
    r.latest = std::min(b.latest - delta, a.latest) + warp;
    r.load = joined_load(a, b);
    r.head = a.reload ? a.head : a.head + b.head;
    r.tail = b.reload ? b.tail : a.tail + b.tail;
    r.reload = a.reload || b.reload;
    r.distance = a.distance + b.distance + inst.dist(a.last, b.first);
    return r;
}

// Depot copy whose service time is 0 (depot "service" is not counted twice).
inline Segment depot_segment(const Instance& inst) { return Segment::single(inst, 0); }

}  // namespace vrp
