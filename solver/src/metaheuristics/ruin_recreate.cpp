#include "vrp/metaheuristics/ruin_recreate.hpp"

#include <algorithm>
#include <cmath>

#include "vrp/construction/insertion.hpp"
#include "vrp/local_search/search_state.hpp"

namespace vrp {

namespace {
// Working copy: routes plus, per route, the prefix/suffix cache used for O(1) insertion checks.
struct Work {
    std::vector<Route> routes;
    std::vector<RouteCache> caches;
    double total = 0;
};

double total_of(const Instance& inst, const std::vector<Route>& routes) {
    double d = 0;
    for (const auto& r : routes) d += route_distance(inst, r);
    return d;
}

// Remove about `target` stops: strings of consecutive stops around the seed and its neighbours.
std::vector<int> ruin(const Instance& inst, Work& w, const std::vector<std::vector<int>>& nb,
                      const RROptions& opt, std::mt19937_64& rng) {
    const int n = inst.size();
    std::vector<int> route_of(n, -1);
    for (int r = 0; r < static_cast<int>(w.routes.size()); ++r)
        for (int c : w.routes[r]) route_of[c] = r;
    const int target = std::max(1, std::min(n - 1, static_cast<int>(std::uniform_int_distribution<int>(
                                                       1, 2 * opt.avg_removed - 1)(rng))));
    std::vector<int> removed;
    const int seed = std::uniform_int_distribution<int>(1, n - 1)(rng);
    std::vector<int> around{seed};
    around.insert(around.end(), nb[seed].begin(), nb[seed].end());
    for (int v : around) {
        if (static_cast<int>(removed.size()) >= target) break;
        const int r = route_of[v];
        if (r < 0) continue;  // already removed
        Route& route = w.routes[r];
        const int len = static_cast<int>(route.size());
        const int pos = static_cast<int>(std::find(route.begin(), route.end(), v) - route.begin());
        const int want = std::min({len, opt.max_string, target - static_cast<int>(removed.size())});
        const int l = std::uniform_int_distribution<int>(1, std::max(1, want))(rng);
        // A string of l stops that contains v: start somewhere in [pos-l+1, pos], inside the route.
        const int lo = std::max(0, pos - l + 1), hi = std::min(pos, len - l);
        const int a = std::uniform_int_distribution<int>(lo, std::max(lo, hi))(rng);
        for (int p = a; p < a + l; ++p) {
            removed.push_back(route[p]);
            route_of[route[p]] = -1;
        }
        route.erase(route.begin() + a, route.begin() + a + l);
    }
    return removed;
}

// Whole route within capacity and on time. Insertion checks assume the rest of the route is
// fine, but ruin can take out a reload and leave two trips joined into one overloaded trip.
bool route_ok(const Instance& inst, const RouteCache& rc) {
    if (!inst.time_dependent()) return rc.prefix.back().feasible(inst);
    return rc.prefix.back().load <= inst.capacity + 1e-6 && rc.fwd_ok.back();
}

// Reinsert the stops one by one at their cheapest feasible place. False if one fits nowhere.
bool recreate(const Instance& inst, Work& w, std::vector<int> removed, std::vector<int>& changed,
              const RROptions& opt, std::mt19937_64& rng) {
    switch (std::uniform_int_distribution<int>(0, 2)(rng)) {
        case 0: std::shuffle(removed.begin(), removed.end(), rng); break;
        case 1:  // far from the depot first: they are the hardest to place cheaply
            std::sort(removed.begin(), removed.end(),
                      [&](int a, int b) { return inst.dist(0, a) > inst.dist(0, b); });
            break;
        default:  // tightest time window first
            std::sort(removed.begin(), removed.end(), [&](int a, int b) {
                return inst.nodes[a].due - inst.nodes[a].ready < inst.nodes[b].due - inst.nodes[b].ready;
            });
    }
    for (int& r : changed) w.caches[r].build(inst, w.routes[r]);
    std::uniform_real_distribution<double> unif(0.0, 1.0);
    for (int u : removed) {
        double best = std::numeric_limits<double>::infinity();
        int best_r = -1, best_p = -1;
        int used = 0;
        for (const auto& r : w.routes) used += !r.empty();
        for (int r = 0; r < static_cast<int>(w.routes.size()); ++r) {
            // A route the ruin emptied is a parked vehicle: using it again needs a free vehicle.
            if (w.routes[r].empty() && used >= inst.num_vehicles) continue;
            const RouteCache& rc = w.caches[r];
            for (int p = 0; p + 1 < static_cast<int>(rc.seq.size()); ++p) {
                const double delta = inst.dist(rc.seq[p], u) + inst.dist(u, rc.seq[p + 1]) -
                                     inst.dist(rc.seq[p], rc.seq[p + 1]);
                if (delta >= best || unif(rng) < opt.blink) continue;
                if (insertion_feasible(inst, rc, p, &u, 1)) best = delta, best_r = r, best_p = p;
            }
        }
        // A new vehicle, if the fleet has one left and u can be served on its own.
        if (used < inst.num_vehicles) {
            const double delta = inst.dist(0, u) + inst.dist(u, 0);
            if (delta < best) {
                RouteCache empty;
                empty.build(inst, {});
                if (insertion_feasible(inst, empty, 0, &u, 1)) {
                    w.routes.push_back({});
                    w.caches.push_back(empty);
                    best = delta, best_r = static_cast<int>(w.routes.size()) - 1, best_p = 0;
                }
            }
        }
        if (best_r < 0) return false;
        w.routes[best_r].insert(w.routes[best_r].begin() + best_p, u);
        w.caches[best_r].build(inst, w.routes[best_r]);
    }
    for (const auto& rc : w.caches)
        if (!route_ok(inst, rc)) return false;
    return true;
}
}  // namespace

Solution ruin_recreate(const Instance& inst, const Solution& start, const RROptions& opt,
                       std::mt19937_64& rng, std::vector<std::pair<double, double>>* history) {
    const int n = inst.size();
    if (n < 3) return start;
    const auto t_start = Clock::now();
    auto elapsed_ms = [&] { return std::chrono::duration<double, std::milli>(Clock::now() - t_start).count(); };
    const auto nb = build_neighbor_lists(inst, std::min(n - 2, 3 * opt.avg_removed), inst.explicit_matrix);

    Work cur;
    cur.routes = start.routes;
    cur.total = total_of(inst, cur.routes);
    for (auto& r : cur.routes) cur.caches.emplace_back().build(inst, r);
    Solution best = start;
    double best_d = cur.total;
    if (history) history->emplace_back(elapsed_ms(), best_d);

    int edges = 0;
    for (const auto& r : cur.routes) edges += static_cast<int>(r.size()) + 1;
    const double avg_edge = cur.total / std::max(1, edges);
    const double t0 = std::max(1e-9, opt.t0_ratio * avg_edge), t_end = std::max(1e-12, opt.t_end_ratio * avg_edge);
    std::uniform_real_distribution<double> unif(0.0, 1.0);
    double T = t0;
    for (long long it = 0;; ++it) {
        if (opt.max_iterations > 0) {
            if (it >= opt.max_iterations) break;
            T = t0 * std::pow(t_end / t0, double(it) / opt.max_iterations);
        } else if ((it & 15) == 0) {
            const double frac = elapsed_ms() / (opt.time_limit_s * 1000.0);
            if (frac >= 1.0) break;
            T = t0 * std::pow(t_end / t0, frac);
        }
        Work cand = cur;
        const std::vector<Route> before = cand.routes;
        std::vector<int> removed = ruin(inst, cand, nb, opt, rng);
        std::vector<int> changed;
        for (int r = 0; r < static_cast<int>(before.size()); ++r)
            if (cand.routes[r].size() != before[r].size()) changed.push_back(r);
        if (!recreate(inst, cand, removed, changed, opt, rng)) continue;
        cand.total = total_of(inst, cand.routes);
        if (cand.total < cur.total + T * std::log(1.0 / std::max(1e-12, unif(rng)))) {
            cur = std::move(cand);
            if (cur.total < best_d - 1e-7) {
                best_d = cur.total;
                best.routes.clear();
                for (const auto& r : cur.routes)
                    if (!r.empty()) best.routes.push_back(r);
                if (history) history->emplace_back(elapsed_ms(), best_d);
            }
        }
    }
    return best;
}

}  // namespace vrp
