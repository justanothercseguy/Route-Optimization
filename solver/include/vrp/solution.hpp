// A solution is a list of routes; each route lists customer indices in visiting
// order. The depot (index 0) is implicit at the start and end of every route; a 0 inside
// a route means the vehicle returns to reload (only when inst.multi_trip).
#pragma once

#include <string>
#include <utility>
#include <vector>

#include "vrp/instance.hpp"

namespace vrp {

using Route = std::vector<int>;

struct Solution {
    std::vector<Route> routes;

    // Total travel distance including the depot legs. O(n).
    double distance(const Instance& inst) const;
    // Number of non-empty routes (= vehicles used).
    int vehicles_used() const;
    // Drops empty routes.
    void remove_empty_routes();
};

double route_distance(const Instance& inst, const Route& r);

// Extra information written next to the routes in the JSON output.
struct RunInfo {
    std::string algorithm;
    unsigned long long seed = 0;
    double runtime_ms = 0;
    std::vector<std::pair<double, double>> history;  // (time ms, best distance)
};

std::string solution_to_json(const Instance& inst, const Solution& s, const RunInfo& info);
Solution solution_from_json(const std::string& json_text);
Solution load_solution(const std::string& path);

}  // namespace vrp
