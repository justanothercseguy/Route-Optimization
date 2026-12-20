#include "vrp/solver.hpp"

#include <algorithm>
#include <chrono>
#include <random>
#include <sstream>
#include <stdexcept>

#include "vrp/construction/construction.hpp"
#include "vrp/fleet_limit.hpp"
#include "vrp/local_search/local_search.hpp"
#include "vrp/metaheuristics/ruin_recreate.hpp"
#include "vrp/metaheuristics/simulated_annealing.hpp"

namespace vrp {

Solution repair_initial(const Instance& inst, const Solution& initial) {
    std::vector<char> used(inst.size(), 0);
    Solution s;
    for (const auto& r : initial.routes) {
        Route nr;
        for (int c : r)
            if (c == 0 && inst.multi_trip) {  // keep reloads
                if (!nr.empty() && nr.back() != 0) nr.push_back(0);
            } else if (c > 0 && c < inst.size() && !used[c]) {
                used[c] = 1;
                nr.push_back(c);
            }
        while (!nr.empty() && nr.back() == 0) nr.pop_back();
        if (!nr.empty()) s.routes.push_back(nr);
    }
    if (inst.multi_trip) return s;  // fit_to_fleet() inserts the missing stops, with reloads if needed
    std::vector<int> missing;
    for (int c = 1; c < inst.size(); ++c)
        if (!used[c]) missing.push_back(c);
    regret_insert_into(inst, s, missing, 3);
    return s;
}

namespace {
// Runs the improvement steps (parts[1..]: ls / sa) on a feasible starting solution.
template <class ElapsedMs>
Solution improve(const Instance& inst, Solution s, const std::vector<std::string>& parts,
                 const SolveOptions& opt, Clock::time_point deadline, const ElapsedMs& ms,
                 std::mt19937_64& rng, RunInfo& info) {
    info.history.emplace_back(ms(), s.distance(inst));
    LocalSearchOptions ls;
    ls.neighbors = opt.neighbors;
    for (size_t i = 1; i < parts.size(); ++i) {
        if (parts[i] != "ls" && parts[i] != "sa" && parts[i] != "rr")
            throw std::runtime_error("unknown improvement step: " + parts[i]);
        if (inst.size() <= 2) continue;
        if (parts[i] == "ls") {
            s = local_search(inst, s, ls, deadline, rng);
            info.history.emplace_back(ms(), s.distance(inst));
            continue;
        }
        // Time-based steps (sa, rr) share what is left of the budget equally.
        int timed_left = 0;
        for (size_t j = i; j < parts.size(); ++j) timed_left += parts[j] == "sa" || parts[j] == "rr";
        const double budget = std::max(0.01, (opt.time_limit_s - ms() / 1000.0) / timed_left);
        std::vector<std::pair<double, double>> hist;
        const double offset = ms();
        if (parts[i] == "sa") {
            SAOptions sa;
            sa.ls = ls;
            sa.max_iterations = opt.sa_iterations;
            sa.time_limit_s = budget;
            s = simulated_annealing(inst, s, sa, rng, &hist);
        } else {
            RROptions rr;
            rr.max_iterations = opt.sa_iterations;
            rr.time_limit_s = budget;
            // About a fifth of the stops per attempt, between 10 and 30 (tuned on the Amazon
            // tuning split only; see docs/RESULTS.md).
            rr.avg_removed = std::clamp(inst.size() / 5, 10, 30);
            s = ruin_recreate(inst, s, rr, rng, &hist);
            // Polish: ruin and recreate never tries 2-opt style reversals.
            s = local_search(inst, s, ls, deadline + std::chrono::seconds(1), rng);
        }
        for (auto& [t, d] : hist) info.history.emplace_back(offset + t, d);
    }
    return s;
}

// With reloads in the routes, gives every reload its own node so that local search can move
// reloads around like ordinary stops (and drop them by moving them next to the depot).
template <class ElapsedMs>
Solution improve_trips(const Instance& inst, Solution s, const std::vector<std::string>& parts,
                       const SolveOptions& opt, Clock::time_point deadline, const ElapsedMs& ms,
                       std::mt19937_64& rng, RunInfo& info) {
    int reloads = 0;
    for (auto& r : s.routes)
        for (int& c : r)
            if (c == 0) c = inst.size() + reloads++;
    if (reloads == 0) return improve(inst, s, parts, opt, deadline, ms, rng, info);
    s = improve(inst.with_reloads(reloads), s, parts, opt, deadline, ms, rng, info);
    for (auto& r : s.routes) {
        Route clean;
        for (int c : r) {
            if (c < inst.size()) clean.push_back(c);
            else if (!clean.empty() && clean.back() != 0) clean.push_back(0);
        }
        while (!clean.empty() && clean.back() == 0) clean.pop_back();
        r = clean;
    }
    return s;
}
}  // namespace

SolveResult solve(const Instance& inst, const SolveOptions& opt) {
    const auto t0 = Clock::now();
    const auto deadline = t0 + std::chrono::duration_cast<Clock::duration>(
                                   std::chrono::duration<double>(opt.time_limit_s));
    auto ms = [&] { return std::chrono::duration<double, std::milli>(Clock::now() - t0).count(); };

    std::vector<std::string> parts;
    std::stringstream ss(opt.algo);
    for (std::string p; std::getline(ss, p, '+');) parts.push_back(p);
    if (parts.empty()) throw std::runtime_error("empty algorithm string");

    std::mt19937_64 rng(opt.seed);
    SolveResult res;
    res.info.algorithm = opt.algo;
    res.info.seed = opt.seed;

    const std::string& c = parts[0];
    Solution s;
    if (inst.size() <= 1) s = {};
    else if (c == "nn") s = nearest_neighbor(inst);
    else if (c == "savings") s = clarke_wright(inst);
    else if (c == "sweep") s = sweep(inst);
    else if (c == "cheapest") s = regret_insertion(inst, 1);
    else if (c == "regret2") s = regret_insertion(inst, 2);
    else if (c == "regret3" || c == "regret") s = regret_insertion(inst, 3);
    else if (c == "initial") {
        if (!opt.initial) throw std::runtime_error("'initial' needs --initial <solution.json>");
        s = repair_initial(inst, *opt.initial);
    } else throw std::runtime_error("unknown construction: " + c);

    // The fleet size is a hard limit. Spend at most half the time budget squeezing every
    // stop into the available vehicles; whatever still does not fit is left out, and the
    // improvement steps then work on the smaller problem without those stops.
    const auto fleet_deadline = t0 + (deadline - t0) / 2;
    FleetFit fit = fit_to_fleet(inst, s, fleet_deadline, opt.seed);
    if (!fit.unassigned.empty()) {
        std::vector<char> out(inst.size(), 0);
        for (int c : fit.unassigned) out[c] = 1;
        std::vector<int> keep, index(inst.size(), -1);
        for (int v = 0; v < inst.size(); ++v)
            if (!out[v]) index[v] = static_cast<int>(keep.size()), keep.push_back(v);
        Solution small = fit.solution;
        for (auto& r : small.routes)
            for (int& c : r) c = index[c];
        small = improve_trips(inst.subset(keep), small, parts, opt, deadline, ms, rng, res.info);
        for (auto& r : small.routes)
            for (int& c : r) c = keep[c];
        insert_leftovers(inst, small, fit.unassigned);  // shorter routes may have made room
        s = small;
    } else {
        s = improve_trips(inst, fit.solution, parts, opt, deadline, ms, rng, res.info);
    }
    s.remove_empty_routes();
    res.solution = s;
    res.info.runtime_ms = ms();
    return res;
}

}  // namespace vrp
