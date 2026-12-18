#include <gtest/gtest.h>

#include "test_helpers.hpp"
#include "vrp/exact/exact.hpp"
#include "vrp/solution.hpp"
#include "vrp/solver.hpp"

using namespace vrp;

TEST(Exact, HeldKarpMatchesBruteForce) {
    for (unsigned seed = 1; seed <= 60; ++seed) {
        const int n = 1 + seed % 8;  // 1..8 customers
        Instance inst = test::random_instance(n, seed);
        TspResult bf = tsp_brute_force(inst);
        TspResult hk = tsp_held_karp(inst);
        EXPECT_NEAR(bf.length, hk.length, 1e-6) << "seed " << seed;
        // the returned tour must really have the reported length
        EXPECT_NEAR(route_distance(inst, hk.tour), hk.length, 1e-6);
        EXPECT_EQ(static_cast<int>(hk.tour.size()), n);
    }
}

TEST(Exact, MstIsLowerBound) {
    for (unsigned seed = 1; seed <= 30; ++seed) {
        Instance inst = test::random_instance(10, seed);
        EXPECT_LE(mst_lower_bound(inst), tsp_held_karp(inst).length + 1e-6);
    }
}

TEST(Exact, HeuristicsNeverBeatOptimum) {
    // single vehicle, no capacity / time limits -> the problem is a TSP
    for (unsigned seed = 1; seed <= 20; ++seed) {
        Instance inst = test::random_instance(12, seed);
        inst.num_vehicles = 1;
        const double opt = tsp_held_karp(inst).length;
        for (std::string algo : {"nn+ls", "savings+ls", "regret3+ls"}) {
            SolveOptions o;
            o.algo = algo;
            o.time_limit_s = 1;
            SolveResult r = solve(inst, o);
            EXPECT_GE(r.solution.distance(inst), opt - 1e-6) << algo;
        }
    }
}
