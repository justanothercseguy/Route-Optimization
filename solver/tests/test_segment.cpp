#include <gtest/gtest.h>

#include <algorithm>
#include <numeric>

#include "test_helpers.hpp"
#include "vrp/route_cache.hpp"
#include "vrp/validator.hpp"

using namespace vrp;

// The O(1) segment summaries must agree with the slow, explicit simulation in
// the validator on every random route.
TEST(Segment, ConcatenationAgreesWithSimulation) {
    for (unsigned seed = 1; seed <= 300; ++seed) {
        Instance inst = test::random_instance(8, seed, /*tw_width=*/60 + seed % 200, /*capacity=*/60);
        inst.num_vehicles = 100;
        std::vector<int> r(8);
        std::iota(r.begin(), r.end(), 1);
        std::mt19937 rng(seed);
        std::shuffle(r.begin(), r.end(), rng);
        Route route(r.begin(), r.begin() + 1 + seed % 8);

        RouteCache rc;
        rc.build(inst, route);
        // single-route solution: other customers on their own routes so only `route` matters
        Solution s{{route}};
        for (int c = 1; c <= 8; ++c)
            if (std::find(route.begin(), route.end(), c) == route.end()) s.routes.push_back({c});
        ValidationResult only_route = validate(inst, Solution{{route}});
        bool route_ok = true;
        for (auto& e : only_route.errors)
            if (e.find("not visited") == std::string::npos) route_ok = false;
        EXPECT_EQ(rc.suffix[0].feasible(inst), route_ok) << "seed " << seed;
        EXPECT_NEAR(rc.suffix[0].distance, route_distance(inst, route), 1e-6);
        // prefix ⊕ suffix gives the same summary as the whole route
        for (size_t p = 0; p + 1 < rc.seq.size(); ++p) {
            Segment s2 = concat(inst, rc.prefix[p], rc.suffix[p + 1]);
            EXPECT_NEAR(s2.time_warp, rc.suffix[0].time_warp, 1e-6);
            EXPECT_NEAR(s2.distance, rc.suffix[0].distance, 1e-6);
        }
    }
}
