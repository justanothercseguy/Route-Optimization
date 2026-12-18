// Per-route prefix/suffix segment arrays (see segment.hpp).
//
// For a route  depot, c1, ..., cm, depot  we store, for every position p in 0..m+1:
//   prefix[p] = summary of positions 0..p   (starts at the depot)
//   suffix[p] = summary of positions p..m+1 (ends at the depot)
// Building is O(m). After that, inserting stop u between positions p and p+1 is
//   prefix[p] ⊕ u ⊕ suffix[p+1]   -> O(1) feasibility + cost.
#pragma once

#include <algorithm>
#include <limits>
#include <vector>

#include "vrp/segment.hpp"
#include "vrp/solution.hpp"

namespace vrp {

struct RouteCache {
    std::vector<int> seq;  // depot, customers..., depot
    std::vector<Segment> prefix, suffix;
    // Time-dependent (traffic) checks — the same forward/backward idea with clock times:
    //   fwd_start[p] service start at seq[p] when the route leaves the depot at its ready time
    //   fwd_ok[p]    no lateness at positions 0..p
    //   latest[p]    latest service start at seq[p] that keeps p..end on time (-inf = impossible)
    // A candidate "prefix up to a + few stops + suffix from b" is then checked by
    // simulating only the few stops and comparing with latest[b]. FIFO makes this exact.
    std::vector<double> fwd_start, latest;
    std::vector<char> fwd_ok;

    void build(const Instance& inst, const Route& r) {
        seq.clear();
        seq.push_back(0);
        seq.insert(seq.end(), r.begin(), r.end());
        seq.push_back(0);
        const size_t m = seq.size();
        prefix.assign(m, {});
        suffix.assign(m, {});
        prefix[0] = Segment::single(inst, 0);
        for (size_t p = 1; p < m; ++p)
            prefix[p] = concat(inst, prefix[p - 1], Segment::single(inst, seq[p]));
        suffix[m - 1] = Segment::single(inst, 0);
        for (size_t p = m - 1; p-- > 0;)
            suffix[p] = concat(inst, Segment::single(inst, seq[p]), suffix[p + 1]);
        if (inst.time_dependent()) build_td(inst);
    }

    void build_td(const Instance& inst) {
        const size_t m = seq.size();
        constexpr double NEG = -std::numeric_limits<double>::infinity();
        fwd_start.assign(m, 0);
        fwd_ok.assign(m, 1);
        latest.assign(m, NEG);
        fwd_start[0] = inst.nodes[0].ready;
        for (size_t p = 1; p < m; ++p) {
            const int a = seq[p - 1], b = seq[p];
            const double svc = p == 1 ? 0.0 : inst.nodes[a].service;
            const double st = std::max(inst.arrive(a, b, fwd_start[p - 1] + svc), inst.nodes[b].ready);
            fwd_start[p] = st;
            fwd_ok[p] = fwd_ok[p - 1] && st <= inst.nodes[b].due + 1e-6;
        }
        latest[m - 1] = inst.nodes[0].due;
        for (size_t p = m - 1; p-- > 0;) {
            const int a = seq[p], b = seq[p + 1];
            if (latest[p + 1] == NEG) break;
            const double svc = p == 0 ? 0.0 : inst.nodes[a].service;
            const double lat = std::min(inst.nodes[a].due, inst.latest_departure(a, b, latest[p + 1]) - svc);
            latest[p] = lat + 1e-9 >= inst.nodes[a].ready ? lat : NEG;
        }
    }

    // Summary of positions a..b (inclusive). O(1) for prefixes/suffixes,
    // O(b - a) otherwise.
    Segment range(const Instance& inst, int a, int b) const {
        if (a > b) return {};
        if (a == 0) return prefix[b];
        if (b == static_cast<int>(seq.size()) - 1) return suffix[a];
        Segment s = Segment::single(inst, seq[a]);
        for (int p = a + 1; p <= b; ++p) s = concat(inst, s, Segment::single(inst, seq[p]));
        return s;
    }

    // Summary of positions a..b visited in reverse order (b first). O(b - a).
    Segment reversed(const Instance& inst, int a, int b) const {
        if (a > b) return {};
        Segment s = Segment::single(inst, seq[b]);
        for (int p = b - 1; p >= a; --p) s = concat(inst, s, Segment::single(inst, seq[p]));
        return s;
    }
};

}  // namespace vrp
