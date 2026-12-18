// Road network as a directed weighted graph (nodes = intersections,
// edges = road segments, weight = length in metres).
//
// Stored as an adjacency list in CSR ("compressed sparse row") form: all
// out-edges of node v live in edges[offset[v] .. offset[v+1]). Memory O(V + E),
// and scanning a node's neighbours is a contiguous, cache-friendly loop.
#pragma once

#include <string>
#include <tuple>
#include <utility>
#include <vector>

namespace vrp {

struct RoadGraph {
    std::vector<double> lat, lon;
    std::vector<int> offset;  // size V + 1
    std::vector<int> target;  // size E
    std::vector<double> weight;

    int num_nodes() const { return static_cast<int>(lat.size()); }
    int num_edges() const { return static_cast<int>(target.size()); }

    // edges: (from, to, length_m); built in O(V + E) with counting sort.
    static RoadGraph from_edges(std::vector<double> lat, std::vector<double> lon,
                                const std::vector<std::tuple<int, int, double>>& edges);
    // JSON: {"nodes": [[lat, lon], ...], "edges": [[u, v, length_m], ...]}
    static RoadGraph load_json(const std::string& path);

    // Live road conditions: multiply the weight of edge u->v by `factor`
    // (e.g. 2.0 = twice as slow); factor <= 0 or infinite closes the road. Closed
    // edges get weight +inf, so Dijkstra/A* never relax them — no other change needed.
    // O(out-degree of u) per modifier. Returns how many edges were changed.
    int apply_modifier(int u, int v, double factor);
};

struct PathResult {
    double distance = -1;  // -1 = unreachable
    int settled = 0;       // nodes popped from the heap (search-effort metric)
    std::vector<int> path;
};

// Dijkstra with a binary min-heap (std::priority_queue + lazy deletion).
// O((V + E) log V). Returns distances from `source` to every node.
std::vector<double> dijkstra_all(const RoadGraph& g, int source);

// Point-to-point Dijkstra (stops when `target` is settled).
PathResult dijkstra(const RoadGraph& g, int source, int target);

// A*: Dijkstra ordered by g(v) + h(v), with h = straight-line (haversine)
// distance to the target. h never overestimates a road distance, so the
// result is still optimal, but far fewer nodes are explored.
PathResult astar(const RoadGraph& g, int source, int target);

// Bidirectional Dijkstra: search forward from s and backward from t (on the
// reverse graph) and stop when top_f + top_b >= best meeting distance mu.
// Explores roughly two balls of radius d/2 instead of one of radius d.
PathResult bidirectional_dijkstra(const RoadGraph& g, const RoadGraph& reverse, int source, int target);
RoadGraph reverse_graph(const RoadGraph& g);

// Distance matrix between `points` (graph node ids): one early-stopping
// Dijkstra per source, so k sources cost O(k (V + E) log V), computed once and
// reused by the solver (memoisation of all stop-to-stop distances).
std::vector<std::vector<double>> distance_matrix(const RoadGraph& g, const std::vector<int>& points);

// Nearest graph node to each (lat, lon) query, via a k-d tree.
std::vector<int> snap_to_graph(const RoadGraph& g, const std::vector<std::pair<double, double>>& latlon);

}  // namespace vrp
