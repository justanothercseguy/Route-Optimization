#include "vrp/graph/road_graph.hpp"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <functional>
#include <limits>
#include <queue>
#include <sstream>
#include <stdexcept>
#include <tuple>
#include <unordered_set>

#include "nlohmann/json.hpp"
#include "vrp/geometry.hpp"
#include "vrp/kdtree.hpp"

namespace vrp {

namespace {
constexpr double INF = std::numeric_limits<double>::infinity();
using QItem = std::pair<double, int>;  // (key, node)
using MinHeap = std::priority_queue<QItem, std::vector<QItem>, std::greater<QItem>>;

std::vector<int> build_path(const std::vector<int>& parent, int s, int t) {
    std::vector<int> p;
    for (int v = t; v != -1; v = parent[v]) {
        p.push_back(v);
        if (v == s) break;
    }
    std::reverse(p.begin(), p.end());
    return p;
}
}  // namespace

RoadGraph RoadGraph::from_edges(std::vector<double> lat, std::vector<double> lon,
                                const std::vector<std::tuple<int, int, double>>& edges) {
    RoadGraph g;
    g.lat = std::move(lat);
    g.lon = std::move(lon);
    const int V = g.num_nodes();
    g.offset.assign(V + 1, 0);
    for (auto& [u, v, w] : edges) {
        if (u < 0 || u >= V || v < 0 || v >= V || w < 0) throw std::runtime_error("bad edge");
        ++g.offset[u + 1];
    }
    for (int v = 0; v < V; ++v) g.offset[v + 1] += g.offset[v];
    g.target.resize(edges.size());
    g.weight.resize(edges.size());
    std::vector<int> fill(g.offset.begin(), g.offset.end() - 1);
    for (auto& [u, v, w] : edges) {
        g.target[fill[u]] = v;
        g.weight[fill[u]++] = w;
    }
    return g;
}

RoadGraph RoadGraph::load_json(const std::string& path) {
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot open graph file: " + path);
    nlohmann::json j = nlohmann::json::parse(in);
    std::vector<double> lat, lon;
    for (auto& n : j.at("nodes")) {
        lat.push_back(n[0].get<double>());
        lon.push_back(n[1].get<double>());
    }
    std::vector<std::tuple<int, int, double>> edges;
    for (auto& e : j.at("edges")) edges.emplace_back(e[0].get<int>(), e[1].get<int>(), e[2].get<double>());
    return from_edges(std::move(lat), std::move(lon), edges);
}

int RoadGraph::apply_modifier(int u, int v, double factor) {
    if (u < 0 || u >= num_nodes()) return 0;
    int changed = 0;
    for (int e = offset[u]; e < offset[u + 1]; ++e) {
        if (target[e] != v) continue;
        weight[e] = (factor <= 0 || !std::isfinite(factor)) ? INF : weight[e] * factor;
        ++changed;
    }
    return changed;
}

RoadGraph reverse_graph(const RoadGraph& g) {
    std::vector<std::tuple<int, int, double>> edges;
    edges.reserve(g.num_edges());
    for (int u = 0; u < g.num_nodes(); ++u)
        for (int e = g.offset[u]; e < g.offset[u + 1]; ++e) edges.emplace_back(g.target[e], u, g.weight[e]);
    return RoadGraph::from_edges(g.lat, g.lon, edges);
}

std::vector<double> dijkstra_all(const RoadGraph& g, int source) {
    std::vector<double> dist(g.num_nodes(), INF);
    MinHeap pq;
    dist[source] = 0;
    pq.emplace(0, source);
    while (!pq.empty()) {
        auto [d, u] = pq.top();
        pq.pop();
        if (d > dist[u]) continue;  // stale entry (lazy deletion instead of decrease-key)
        for (int e = g.offset[u]; e < g.offset[u + 1]; ++e) {
            const int v = g.target[e];
            const double nd = d + g.weight[e];
            if (nd < dist[v]) {
                dist[v] = nd;
                pq.emplace(nd, v);
            }
        }
    }
    return dist;
}

// Shared engine for Dijkstra (h = 0) and A* (h = haversine to target).
static PathResult best_first(const RoadGraph& g, int s, int t, bool use_heuristic) {
    PathResult res;
    const int V = g.num_nodes();
    std::vector<double> dist(V, INF);
    std::vector<int> parent(V, -1);
    std::vector<char> done(V, 0);
    auto h = [&](int v) {
        return use_heuristic ? haversine_m(g.lat[v], g.lon[v], g.lat[t], g.lon[t]) : 0.0;
    };
    MinHeap pq;
    dist[s] = 0;
    pq.emplace(h(s), s);
    while (!pq.empty()) {
        const int u = pq.top().second;
        pq.pop();
        if (done[u]) continue;
        done[u] = 1;
        ++res.settled;
        if (u == t) break;
        for (int e = g.offset[u]; e < g.offset[u + 1]; ++e) {
            const int v = g.target[e];
            const double nd = dist[u] + g.weight[e];
            if (nd < dist[v]) {
                dist[v] = nd;
                parent[v] = u;
                pq.emplace(nd + h(v), v);
            }
        }
    }
    if (dist[t] < INF) {
        res.distance = dist[t];
        res.path = build_path(parent, s, t);
    }
    return res;
}

PathResult dijkstra(const RoadGraph& g, int s, int t) { return best_first(g, s, t, false); }
PathResult astar(const RoadGraph& g, int s, int t) { return best_first(g, s, t, true); }

PathResult bidirectional_dijkstra(const RoadGraph& g, const RoadGraph& rg, int s, int t) {
    PathResult res;
    const int V = g.num_nodes();
    std::vector<double> df(V, INF), db(V, INF);
    std::vector<int> pf(V, -1), pb(V, -1);
    MinHeap qf, qb;
    df[s] = 0;
    db[t] = 0;
    qf.emplace(0, s);
    qb.emplace(0, t);
    double mu = (s == t) ? 0 : INF;
    int meet = (s == t) ? s : -1;
    auto step = [&](const RoadGraph& graph, MinHeap& q, std::vector<double>& d, std::vector<int>& p,
                    const std::vector<double>& other) {
        auto [du, u] = q.top();
        q.pop();
        if (du > d[u]) return;
        ++res.settled;
        for (int e = graph.offset[u]; e < graph.offset[u + 1]; ++e) {
            const int v = graph.target[e];
            const double nd = du + graph.weight[e];
            if (nd < d[v]) {
                d[v] = nd;
                p[v] = u;
                q.emplace(nd, v);
            }
            if (other[v] < INF && nd + other[v] < mu) {
                mu = nd + other[v];
                meet = v;
            }
        }
    };
    while (!qf.empty() && !qb.empty()) {
        // Stopping rule: no path through unexplored nodes can beat mu.
        if (qf.top().first + qb.top().first >= mu) break;
        if (qf.size() <= qb.size()) step(g, qf, df, pf, db);
        else step(rg, qb, db, pb, df);
    }
    if (meet < 0) return res;
    res.distance = mu;
    res.path = build_path(pf, s, meet);
    for (int v = pb[meet]; v != -1; v = pb[v]) res.path.push_back(v);
    return res;
}

std::vector<std::vector<double>> distance_matrix(const RoadGraph& g, const std::vector<int>& pts) {
    const size_t k = pts.size();
    std::vector<std::vector<double>> m(k, std::vector<double>(k, INF));
    std::vector<std::vector<int>> slots(g.num_nodes());  // graph node -> matrix columns
    for (size_t j = 0; j < k; ++j) slots[pts[j]].push_back(static_cast<int>(j));
    std::vector<double> dist(g.num_nodes(), INF);
    std::vector<int> touched;
    for (size_t i = 0; i < k; ++i) {
        size_t remaining = k;
        MinHeap pq;
        dist[pts[i]] = 0;
        touched.push_back(pts[i]);
        pq.emplace(0, pts[i]);
        while (!pq.empty() && remaining > 0) {
            auto [d, u] = pq.top();
            pq.pop();
            if (d > dist[u]) continue;
            for (int j : slots[u]) {
                if (m[i][j] == INF) {
                    m[i][j] = d;
                    --remaining;
                }
            }
            for (int e = g.offset[u]; e < g.offset[u + 1]; ++e) {
                const int v = g.target[e];
                const double nd = d + g.weight[e];
                if (nd < dist[v]) {
                    if (dist[v] == INF) touched.push_back(v);
                    dist[v] = nd;
                    pq.emplace(nd, v);
                }
            }
        }
        for (int v : touched) dist[v] = INF;  // reset only what we touched: O(visited), not O(V)
        touched.clear();
    }
    return m;
}

std::vector<int> snap_to_graph(const RoadGraph& g, const std::vector<std::pair<double, double>>& q) {
    const double c = std::cos((g.lat.empty() ? 0.0 : g.lat[0]) * 3.14159265358979 / 180.0);
    std::vector<std::pair<double, double>> pts;
    for (int v = 0; v < g.num_nodes(); ++v) pts.emplace_back(g.lon[v] * c, g.lat[v]);
    KdTree tree(pts);
    std::vector<int> out;
    for (auto& [la, lo] : q) out.push_back(tree.nearest(lo * c, la, 1)[0]);
    return out;
}

}  // namespace vrp
