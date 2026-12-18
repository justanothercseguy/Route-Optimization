#include <gtest/gtest.h>

#include <random>

#include "vrp/geometry.hpp"
#include "vrp/graph/road_graph.hpp"

using namespace vrp;

namespace {
// Random grid "city" around Jaipur: 20x20 intersections ~100 m apart, some
// one-way streets, weights >= straight-line distance (so A* stays admissible).
RoadGraph grid_city(unsigned seed) {
    std::mt19937 rng(seed);
    const int W = 20;
    std::vector<double> lat, lon;
    for (int r = 0; r < W; ++r)
        for (int c = 0; c < W; ++c) {
            lat.push_back(26.85 + r * 0.0009 + (rng() % 100) * 1e-6);
            lon.push_back(75.80 + c * 0.001 + (rng() % 100) * 1e-6);
        }
    std::vector<std::tuple<int, int, double>> e;
    auto add = [&](int a, int b) {
        double w = haversine_m(lat[a], lon[a], lat[b], lon[b]) * (1.0 + (rng() % 50) / 100.0);
        e.emplace_back(a, b, w);
        if (rng() % 5) e.emplace_back(b, a, w);  // 20% one-way
    };
    for (int r = 0; r < W; ++r)
        for (int c = 0; c < W; ++c) {
            if (c + 1 < W) add(r * W + c, r * W + c + 1);
            if (r + 1 < W) add(r * W + c, (r + 1) * W + c);
        }
    return RoadGraph::from_edges(lat, lon, e);
}
}  // namespace

TEST(Graph, AStarAndBidirectionalMatchDijkstra) {
    for (unsigned seed = 1; seed <= 5; ++seed) {
        RoadGraph g = grid_city(seed);
        RoadGraph rg = reverse_graph(g);
        std::mt19937 rng(seed);
        for (int q = 0; q < 50; ++q) {
            int s = rng() % g.num_nodes(), t = rng() % g.num_nodes();
            auto all = dijkstra_all(g, s);
            PathResult d = dijkstra(g, s, t), a = astar(g, s, t), b = bidirectional_dijkstra(g, rg, s, t);
            if (std::isinf(all[t])) {
                EXPECT_LT(d.distance, 0);
                continue;
            }
            EXPECT_NEAR(d.distance, all[t], 1e-6);
            EXPECT_NEAR(a.distance, all[t], 1e-6);
            EXPECT_NEAR(b.distance, all[t], 1e-6);
            EXPECT_LE(a.settled, d.settled);  // A* never explores more than Dijkstra here
            // path must be a real path with that length
            double len = 0;
            for (size_t i = 0; i + 1 < b.path.size(); ++i) {
                int u = b.path[i], v = b.path[i + 1];
                double best = 1e18;
                for (int k = g.offset[u]; k < g.offset[u + 1]; ++k)
                    if (g.target[k] == v) best = std::min(best, g.weight[k]);
                len += best;
            }
            EXPECT_NEAR(len, all[t], 1e-6);
        }
    }
}

TEST(Graph, DistanceMatrixMatchesDijkstra) {
    RoadGraph g = grid_city(11);
    std::vector<int> pts = {0, 57, 123, 250, 399, 57};
    auto m = distance_matrix(g, pts);
    for (size_t i = 0; i < pts.size(); ++i) {
        auto all = dijkstra_all(g, pts[i]);
        for (size_t j = 0; j < pts.size(); ++j) EXPECT_NEAR(m[i][j], all[pts[j]], 1e-6);
    }
}

TEST(Graph, SnapFindsNearestNode) {
    RoadGraph g = grid_city(2);
    auto s = snap_to_graph(g, {{g.lat[77], g.lon[77]}});
    EXPECT_EQ(s[0], 77);
}

TEST(Graph, ClosedAndSlowRoadsChangeShortestPaths) {
    // square: 0-1-3 and 0-2-3, both 200 m; then close 1->3 and slow 0->2
    std::vector<std::tuple<int, int, double>> e = {{0, 1, 100}, {1, 3, 100}, {0, 2, 100}, {2, 3, 100}};
    RoadGraph g = RoadGraph::from_edges({0, 0, 0, 0}, {0, 0, 0, 0}, e);
    EXPECT_DOUBLE_EQ(dijkstra(g, 0, 3).distance, 200);
    EXPECT_EQ(g.apply_modifier(1, 3, 0.0), 1);  // close
    EXPECT_DOUBLE_EQ(dijkstra(g, 0, 3).distance, 200);  // via 2 instead
    EXPECT_EQ(dijkstra(g, 0, 3).path, (std::vector<int>{0, 2, 3}));
    g.apply_modifier(0, 2, 3.0);  // 3x slower
    EXPECT_DOUBLE_EQ(dijkstra(g, 0, 3).distance, 400);
    g.apply_modifier(2, 3, -1);  // close the other way too
    EXPECT_LT(dijkstra(g, 0, 3).distance, 0);  // unreachable
    EXPECT_LT(astar(g, 0, 3).distance, 0);
}
