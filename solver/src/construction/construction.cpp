#include "vrp/construction/construction.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <numeric>

#include "vrp/construction/insertion.hpp"
#include "vrp/route_cache.hpp"
#include "vrp/segment.hpp"

namespace vrp {

namespace {
constexpr double INF = std::numeric_limits<double>::infinity();
constexpr double kOverFleetPenalty = 1e7;  // discourages using more vehicles than exist
}  // namespace

Solution nearest_neighbor(const Instance& inst) {
    const int n = inst.size();
    std::vector<bool> done(n, false);
    done[0] = true;
    int remaining = n - 1;
    Solution sol;
    while (remaining > 0) {
        Route r;
        int prev = 0;
        double t = inst.nodes[0].ready, load = 0;
        while (true) {
            int best = -1;
            double best_d = INF, best_start = 0;
            for (int c = 1; c < n; ++c) {
                if (done[c] || load + inst.nodes[c].demand > inst.capacity) continue;
                const double arrive = inst.arrive(prev, c, t + (prev == 0 ? 0.0 : inst.nodes[prev].service));
                const double start = std::max(arrive, inst.nodes[c].ready);
                if (start > inst.nodes[c].due) continue;
                if (inst.arrive(c, 0, start + inst.nodes[c].service) > inst.nodes[0].due) continue;
                if (inst.dist(prev, c) < best_d) {
                    best_d = inst.dist(prev, c);
                    best = c;
                    best_start = start;
                }
            }
            if (best < 0) break;
            r.push_back(best);
            done[best] = true;
            --remaining;
            load += inst.nodes[best].demand;
            t = best_start;
            prev = best;
        }
        if (r.empty()) {  // some customer cannot be served even alone: serve it anyway
            for (int c = 1; c < n; ++c)
                if (!done[c]) {
                    r.push_back(c);
                    done[c] = true;
                    --remaining;
                    break;
                }
        }
        sol.routes.push_back(r);
    }
    return sol;
}

Solution clarke_wright(const Instance& inst) {
    const int n = inst.size();
    std::vector<Route> routes(n);
    std::vector<int> route_of(n, -1);
    std::vector<Segment> core(n);  // summary of the customers of each route (no depot)
    for (int c = 1; c < n; ++c) {
        routes[c] = {c};
        route_of[c] = c;
        core[c] = Segment::single(inst, c);
    }
    struct Saving {
        double value;
        int i, j;
    };
    std::vector<Saving> savings;
    savings.reserve(static_cast<size_t>(n) * n);
    for (int i = 1; i < n; ++i)
        for (int j = 1; j < n; ++j)
            if (i != j) savings.push_back({inst.dist(i, 0) + inst.dist(0, j) - inst.dist(i, j), i, j});
    std::sort(savings.begin(), savings.end(),
              [](const Saving& a, const Saving& b) { return a.value > b.value; });

    const Segment depot = Segment::single(inst, 0);
    const bool td = inst.time_dependent();
    std::vector<RouteCache> caches(td ? n : 0);  // traffic mode: per-route clock times
    if (td)
        for (int c = 1; c < n; ++c) caches[c].build(inst, routes[c]);
    for (const auto& s : savings) {
        if (s.value <= 0) break;  // no further merge can shorten the solution
        const int ra = route_of[s.i], rb = route_of[s.j];
        if (ra == rb) continue;
        if (routes[ra].back() != s.i || routes[rb].front() != s.j) continue;  // must be route ends
        const Segment merged = concat(inst, core[ra], core[rb]);
        if (!td) {
            if (!concat(inst, concat(inst, depot, merged), depot).feasible(inst)) continue;
        } else {
            // leave A's last stop when A's own schedule says, arrive at B's first stop in time?
            const RouteCache& A = caches[ra];
            const RouteCache& B = caches[rb];
            const int la = static_cast<int>(A.seq.size()) - 2;  // position of A's last customer
            if (merged.load > inst.capacity + 1e-6 || !A.fwd_ok[la]) continue;
            const double st = std::max(inst.arrive(s.i, s.j, A.fwd_start[la] + inst.nodes[s.i].service),
                                       inst.nodes[s.j].ready);
            if (st > B.latest[1] + 1e-6) continue;
        }
        // Splice rb onto the end of ra.
        for (int c : routes[rb]) route_of[c] = ra;
        routes[ra].insert(routes[ra].end(), routes[rb].begin(), routes[rb].end());
        routes[rb].clear();
        core[ra] = merged;
        if (td) caches[ra].build(inst, routes[ra]);
    }
    Solution sol;
    for (auto& r : routes)
        if (!r.empty()) sol.routes.push_back(std::move(r));
    return sol;
}

Solution sweep(const Instance& inst) {
    const int n = inst.size();
    std::vector<int> order(n - 1);
    std::iota(order.begin(), order.end(), 1);
    auto angle = [&](int c) {
        return std::atan2(inst.nodes[c].y - inst.nodes[0].y, inst.nodes[c].x - inst.nodes[0].x);
    };
    std::sort(order.begin(), order.end(), [&](int a, int b) { return angle(a) < angle(b); });

    Solution sol;
    Route cur;
    RouteCache rc;
    rc.build(inst, cur);
    for (int u : order) {
        Insertion ins = best_insertion(inst, rc, u);
        if (ins.pos < 0) {  // does not fit: close this route, start a new one
            if (!cur.empty()) sol.routes.push_back(cur);
            cur.clear();
            rc.build(inst, cur);
            ins = best_insertion(inst, rc, u);
            if (ins.pos < 0) ins.pos = 0;  // infeasible even alone; validator will say so
        }
        cur.insert(cur.begin() + ins.pos, u);
        rc.build(inst, cur);
    }
    if (!cur.empty()) sol.routes.push_back(cur);
    return sol;
}

void regret_insert_into(const Instance& inst, Solution& sol, std::vector<int> pending, int k) {
    k = std::max(1, k);
    std::vector<RouteCache> caches(sol.routes.size());
    for (size_t r = 0; r < sol.routes.size(); ++r) caches[r].build(inst, sol.routes[r]);
    // best[u][r]: cheapest insertion of customer u into route r (cached).
    std::vector<std::vector<Insertion>> best(inst.size());
    for (int u : pending) {
        best[u].resize(sol.routes.size());
        for (size_t r = 0; r < sol.routes.size(); ++r) best[u][r] = best_insertion(inst, caches[r], u);
    }

    while (!pending.empty()) {
        double top_regret = -INF, top_c1 = INF;
        size_t top_idx = 0;
        int top_route = -1, top_pos = -1;
        for (size_t idx = 0; idx < pending.size(); ++idx) {
            const int u = pending[idx];
            // Collect option costs: existing routes + opening a new route.
            std::vector<std::pair<double, int>> opts;  // (cost, route or -1 for new)
            for (size_t r = 0; r < sol.routes.size(); ++r)
                if (best[u][r].pos >= 0) opts.emplace_back(best[u][r].cost, static_cast<int>(r));
            double new_cost = inst.dist(0, u) + inst.dist(u, 0);
            RouteCache empty;
            empty.build(inst, {});
            const bool alone_ok = insertion_feasible(inst, empty, 0, &u, 1);
            if (sol.vehicles_used() >= inst.num_vehicles || !alone_ok) new_cost += kOverFleetPenalty;
            opts.emplace_back(new_cost, -1);
            const int kk = std::min<int>(k, static_cast<int>(opts.size()));
            std::partial_sort(opts.begin(), opts.begin() + kk, opts.end());
            double regret = 0;
            for (int q = 1; q < kk; ++q) regret += opts[q].first - opts[0].first;
            regret += (k - kk) * 1e9;  // few options left -> urgent
            if (regret > top_regret || (regret == top_regret && opts[0].first < top_c1)) {
                top_regret = regret;
                top_c1 = opts[0].first;
                top_idx = idx;
                top_route = opts[0].second;
                top_pos = top_route >= 0 ? best[u][top_route].pos : 0;
            }
        }
        const int u = pending[top_idx];
        pending[top_idx] = pending.back();
        pending.pop_back();
        if (top_route < 0) {  // open a new route
            sol.routes.push_back({u});
            caches.emplace_back();
            top_route = static_cast<int>(sol.routes.size()) - 1;
            for (int v : pending) best[v].emplace_back();
        } else {
            sol.routes[top_route].insert(sol.routes[top_route].begin() + top_pos, u);
        }
        caches[top_route].build(inst, sol.routes[top_route]);
        for (int v : pending) best[v][top_route] = best_insertion(inst, caches[top_route], v);
    }
}

Solution regret_insertion(const Instance& inst, int k) {
    Solution sol;
    std::vector<int> all(inst.size() - 1);
    std::iota(all.begin(), all.end(), 1);
    regret_insert_into(inst, sol, all, k);
    return sol;
}

}  // namespace vrp
