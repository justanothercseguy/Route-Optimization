// vrp_solver — command-line front end. Every sub-command reads JSON and writes JSON,
// so Python (benchmarks, API) calls it as a subprocess.
//
//   vrp_solver solve    --instance x.json [--algo savings+ls+sa] [--time 5] [--seed 1]
//                       [--neighbors 20] [--iters N] [--initial sol.json] [--out sol.json]
//                       what-if: [--vehicles M] [--capacity Q] [--extend-shift MINUTES]
//   vrp_solver validate --instance x.json --solution sol.json
//   vrp_solver exact    --instance x.json [--method heldkarp|brute]
//   vrp_solver bound    --instance x.json                         (MST lower bound)
//   vrp_solver matrix   --graph g.json --points p.json [--out m.json]
//   vrp_solver route    --graph g.json --points p.json [--method dijkstra|astar|bidir]
//   vrp_solver paths    --graph g.json --routes r.json   (road geometry of every leg, via A*)
//
// Use "-" as the instance path to read from stdin.
// matrix / route / paths accept --modifiers m.json: [[u, v, factor], ...] where factor
// multiplies the edge weight (2 = twice as slow) and factor <= 0 closes the road.
#include <chrono>
#include <cmath>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

#include "nlohmann/json.hpp"
#include "vrp/exact/exact.hpp"
#include "vrp/geometry.hpp"
#include "vrp/graph/road_graph.hpp"
#include "vrp/solver.hpp"
#include "vrp/validator.hpp"

using json = nlohmann::json;
using namespace vrp;

namespace {

std::map<std::string, std::string> parse_args(int argc, char** argv) {
    std::map<std::string, std::string> a;
    for (int i = 2; i < argc; ++i) {
        std::string k = argv[i];
        if (k.rfind("--", 0) != 0) throw std::runtime_error("unexpected argument: " + k);
        a[k.substr(2)] = (i + 1 < argc && std::string(argv[i + 1]).rfind("--", 0) != 0) ? argv[++i] : "1";
    }
    return a;
}

std::string need(const std::map<std::string, std::string>& a, const std::string& k) {
    auto it = a.find(k);
    if (it == a.end()) throw std::runtime_error("missing --" + k);
    return it->second;
}

Instance read_instance(const std::string& path) {
    if (path == "-") {
        // Block reads: character-by-character stdin took 10 s for 1000 stops (40 MB) on Windows.
        std::ios::sync_with_stdio(false);
        std::string text;
        std::vector<char> buf(1 << 20);
        while (std::cin.read(buf.data(), buf.size()) || std::cin.gcount() > 0)
            text.append(buf.data(), static_cast<size_t>(std::cin.gcount()));
        return parse_instance(text);
    }
    return load_instance(path);
}

void emit(const std::map<std::string, std::string>& a, const std::string& text) {
    if (a.count("out")) {
        std::ofstream(a.at("out")) << text << "\n";
    } else {
        std::cout << text << "\n";
    }
}

json finite_or_null(double v) { return std::isfinite(v) ? json(v) : json(nullptr); }

RoadGraph load_graph(const std::map<std::string, std::string>& a) {
    RoadGraph g = RoadGraph::load_json(need(a, "graph"));
    auto it = a.find("modifiers");
    if (it != a.end()) {
        std::ifstream in(it->second);
        for (auto& m : json::parse(in)) {
            const double f = m[2].is_null() ? 0.0 : m[2].get<double>();
            g.apply_modifier(m[0].get<int>(), m[1].get<int>(), f);
        }
    }
    return g;
}

int usage() {
    std::cerr << "usage: vrp_solver <solve|validate|exact|bound|matrix|route|paths> [--options]\n";
    return 2;
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) return usage();
    const std::string cmd = argv[1];
    try {
        auto a = parse_args(argc, argv);
        if (cmd == "solve") {
            Instance inst = read_instance(need(a, "instance"));
            if (a.count("vehicles")) inst.num_vehicles = std::stoi(a["vehicles"]);
            if (a.count("capacity")) inst.capacity = std::stod(a["capacity"]);
            if (a.count("extend-shift")) {  // a later end of day, also for stops open all day
                const double end = inst.nodes[0].due, extra = std::stod(a["extend-shift"]);
                for (Node& nd : inst.nodes)
                    if (nd.due == end) nd.due += extra;
            }
            SolveOptions o;
            if (a.count("algo")) o.algo = a["algo"];
            if (a.count("time")) o.time_limit_s = std::stod(a["time"]);
            if (a.count("seed")) o.seed = std::stoull(a["seed"]);
            if (a.count("neighbors")) o.neighbors = std::stoi(a["neighbors"]);
            if (a.count("iters")) o.sa_iterations = std::stoll(a["iters"]);
            if (a.count("initial")) o.initial = load_solution(a["initial"]);
            SolveResult r = solve(inst, o);
            emit(a, solution_to_json(inst, r.solution, r.info));
        } else if (cmd == "validate") {
            Instance inst = read_instance(need(a, "instance"));
            ValidationResult v = validate(inst, load_solution(need(a, "solution")));
            emit(a, json{{"feasible", v.ok}, {"errors", v.errors}, {"distance", v.distance},
                         {"vehicles", v.vehicles}}.dump(2));
            return v.ok ? 0 : 1;
        } else if (cmd == "exact") {
            Instance inst = read_instance(need(a, "instance"));
            const std::string m = a.count("method") ? a["method"] : "heldkarp";
            auto t0 = std::chrono::steady_clock::now();
            TspResult r = m == "brute" ? tsp_brute_force(inst) : tsp_held_karp(inst);
            double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
            emit(a, json{{"method", m}, {"length", r.length}, {"tour", r.tour}, {"runtime_ms", ms}}.dump(2));
        } else if (cmd == "bound") {
            Instance inst = read_instance(need(a, "instance"));
            emit(a, json{{"mst_lower_bound", mst_lower_bound(inst)}}.dump(2));
        } else if (cmd == "paths") {
            // Input: {"routes": [[[lat, lon], ...], ...]} — each route is the ordered list
            // of points (depot, stops..., depot). Output: for every route, one polyline per
            // leg following the roads, plus how far each point was from the road network.
            RoadGraph g = load_graph(a);
            std::ifstream rin(need(a, "routes"));
            json rj = json::parse(rin);
            json out_routes = json::array();
            for (auto& route : rj.at("routes")) {
                std::vector<std::pair<double, double>> pts;
                for (auto& p : route) pts.emplace_back(p[0].get<double>(), p[1].get<double>());
                std::vector<int> snapped = snap_to_graph(g, pts);
                json legs = json::array(), snap_m = json::array(), leg_nodes = json::array(),
                     leg_cost = json::array();
                for (size_t i = 0; i < pts.size(); ++i)
                    snap_m.push_back(haversine_m(pts[i].first, pts[i].second, g.lat[snapped[i]], g.lon[snapped[i]]));
                for (size_t i = 0; i + 1 < pts.size(); ++i) {
                    PathResult r = astar(g, snapped[i], snapped[i + 1]);
                    leg_nodes.push_back(r.path);
                    leg_cost.push_back(finite_or_null(r.distance));
                    json line = json::array();
                    line.push_back({pts[i].first, pts[i].second});
                    for (int v : r.path) line.push_back({g.lat[v], g.lon[v]});
                    line.push_back({pts[i + 1].first, pts[i + 1].second});
                    legs.push_back(line);
                }
                out_routes.push_back(json{{"legs", legs}, {"snap_m", snap_m}, {"leg_nodes", leg_nodes},
                                          {"leg_cost", leg_cost}});
            }
            emit(a, json{{"routes", out_routes}}.dump());
        } else if (cmd == "matrix" || cmd == "route") {
            RoadGraph g = load_graph(a);
            std::ifstream pin(need(a, "points"));
            json pj = json::parse(pin);
            std::vector<std::pair<double, double>> pts;
            for (auto& p : pj) pts.emplace_back(p[0].get<double>(), p[1].get<double>());
            std::vector<int> snapped = snap_to_graph(g, pts);
            if (cmd == "matrix") {
                auto t0 = std::chrono::steady_clock::now();
                auto m = distance_matrix(g, snapped);
                double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
                json jm = json::array();
                for (auto& row : m) {
                    json jr = json::array();
                    for (double d : row) jr.push_back(finite_or_null(d));
                    jm.push_back(jr);
                }
                emit(a, json{{"snapped", snapped}, {"distance_matrix", jm}, {"runtime_ms", ms}}.dump());
            } else {
                if (snapped.size() < 2) throw std::runtime_error("route needs 2 points");
                const std::string m = a.count("method") ? a["method"] : "astar";
                RoadGraph rg;
                if (m == "bidir") rg = reverse_graph(g);
                auto t0 = std::chrono::steady_clock::now();
                PathResult r = m == "dijkstra" ? dijkstra(g, snapped[0], snapped[1])
                             : m == "bidir"    ? bidirectional_dijkstra(g, rg, snapped[0], snapped[1])
                                               : astar(g, snapped[0], snapped[1]);
                double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
                json path = json::array();
                for (int v : r.path) path.push_back({g.lat[v], g.lon[v]});
                emit(a, json{{"method", m}, {"distance", r.distance}, {"settled", r.settled},
                             {"runtime_ms", ms}, {"path", path}}.dump());
            }
        } else {
            return usage();
        }
    } catch (const std::exception& e) {
        std::cerr << "error: " << e.what() << "\n";
        return 3;
    }
    return 0;
}
