#include "vrp/solution.hpp"

#include <algorithm>
#include <fstream>
#include <sstream>
#include <stdexcept>

#include "nlohmann/json.hpp"
#include "vrp/validator.hpp"

namespace vrp {

using json = nlohmann::json;

double route_distance(const Instance& inst, const Route& r) {
    if (r.empty()) return 0;
    double d = inst.dist(0, r.front()) + inst.dist(r.back(), 0);
    for (size_t k = 0; k + 1 < r.size(); ++k) d += inst.dist(r[k], r[k + 1]);
    return d;
}

double Solution::distance(const Instance& inst) const {
    double d = 0;
    for (const auto& r : routes) d += route_distance(inst, r);
    return d;
}

int Solution::vehicles_used() const {
    return static_cast<int>(std::count_if(routes.begin(), routes.end(),
                                          [](const Route& r) { return !r.empty(); }));
}

void Solution::remove_empty_routes() {
    routes.erase(std::remove_if(routes.begin(), routes.end(),
                                [](const Route& r) { return r.empty(); }),
                 routes.end());
}

std::string solution_to_json(const Instance& inst, const Solution& s, const RunInfo& info) {
    ValidationResult v = validate(inst, s);
    json j;
    j["instance"] = inst.name;
    j["algorithm"] = info.algorithm;
    j["seed"] = info.seed;
    j["runtime_ms"] = info.runtime_ms;
    j["distance"] = v.distance;
    j["vehicles"] = v.vehicles;
    j["feasible"] = v.ok;
    j["errors"] = v.errors;
    j["routes_feasible"] = v.routes_ok;  // the routes themselves are fine (some stops may be left out)
    j["unassigned"] = json::array();
    for (int c : v.unserved) j["unassigned"].push_back(inst.nodes[c].id);
    j["routes"] = json::array();
    j["route_ids"] = json::array();
    j["route_details"] = json::array();
    for (const auto& r : s.routes) {
        if (r.empty()) continue;
        j["routes"].push_back(r);
        json ids = json::array();
        for (int c : r) ids.push_back(inst.nodes[c].id);
        j["route_ids"].push_back(ids);
        // Schedule: arrival and service start at each stop (useful for the driver view).
        json det;
        double t = inst.nodes[0].ready, load = 0;
        int prev = 0, trip = 1;
        double leave_after = 0, max_load = 0;
        json stops = json::array(), reloads = json::array();
        for (int c : r) {
            if (c == 0) {  // back at the depot to reload
                t = inst.arrive(prev, 0, t + leave_after);
                reloads.push_back({{"before_stop", stops.size()}, {"arrival", t}, {"leave", t + inst.reload_time}});
                load = 0;
                leave_after = inst.reload_time;
                prev = 0;
                ++trip;
                continue;
            }
            double arrive = inst.arrive(prev, c, t + leave_after);
            double start = std::max(arrive, inst.nodes[c].ready);
            load += inst.nodes[c].demand;
            max_load = std::max(max_load, load);
            stops.push_back({{"node", c}, {"id", inst.nodes[c].id}, {"arrival", arrive},
                             {"start", start}, {"load", load}, {"trip", trip}});
            t = start;
            prev = c;
            leave_after = inst.nodes[c].service;
        }
        det["stops"] = stops;
        det["return_time"] = inst.arrive(prev, 0, t + leave_after);
        det["distance"] = route_distance(inst, r);
        det["load"] = max_load;  // heaviest trip
        det["trips"] = trip;
        det["reloads"] = reloads;
        j["route_details"].push_back(det);
    }
    j["history"] = json::array();
    for (auto& [t, b] : info.history) j["history"].push_back({t, b});
    return j.dump(2);
}

Solution solution_from_json(const std::string& text) {
    json j = json::parse(text);
    Solution s;
    for (const auto& r : j.at("routes")) s.routes.push_back(r.get<Route>());
    return s;
}

Solution load_solution(const std::string& path) {
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot open solution file: " + path);
    std::stringstream ss;
    ss << in.rdbuf();
    return solution_from_json(ss.str());
}

}  // namespace vrp
