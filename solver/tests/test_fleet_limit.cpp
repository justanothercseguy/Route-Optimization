#include <gtest/gtest.h>

#include <algorithm>
#include <chrono>

#include "test_helpers.hpp"
#include "vrp/construction/construction.hpp"
#include "vrp/fleet_limit.hpp"
#include "vrp/solver.hpp"
#include "vrp/validator.hpp"

using namespace vrp;

namespace {
// Stops on a line at x = 1..n, all open all day.
Instance line(int n, double capacity, int vehicles) {
    Instance inst;
    inst.capacity = capacity;
    inst.num_vehicles = vehicles;
    for (int i = 0; i <= n; ++i) {
        Node v;
        v.id = std::to_string(i);
        v.x = i;
        v.demand = i ? 1 : 0;
        v.due = 1000;
        inst.nodes.push_back(v);
    }
    inst.build_matrices({}, {});
    return inst;
}
}  // namespace

class FleetLimitTest : public ::testing::TestWithParam<int> {};

// Whatever the algorithm: never more vehicles than allowed, and the only possible
// complaint is a stop that was left out.
TEST_P(FleetLimitTest, NeverUsesMoreVehiclesThanAllowed) {
    for (int vehicles : {1, 2, 4}) {
        Instance inst = test::random_instance(40, GetParam(), 120, 80, vehicles);
        for (auto* algo : {"nn", "savings", "sweep", "regret3", "savings+ls", "savings+ls+sa"}) {
            SolveOptions o;
            o.algo = algo;
            o.time_limit_s = 0.1;
            ValidationResult v = validate(inst, solve(inst, o).solution);
            EXPECT_LE(v.vehicles, vehicles) << algo;
            EXPECT_TRUE(v.routes_ok) << algo;
        }
    }
}
INSTANTIATE_TEST_SUITE_P(Seeds, FleetLimitTest, ::testing::Range(1, 6));

TEST(FleetLimit, RepacksWastefulRoutesSoEverythingFits) {
    Instance inst = line(12, 6, 2);
    Solution one_each;
    for (int c = 1; c <= 12; ++c) one_each.routes.push_back({c});
    FleetFit f = fit_to_fleet(inst, one_each, Clock::now() + std::chrono::seconds(1), 1);
    EXPECT_TRUE(f.unassigned.empty());
    EXPECT_TRUE(validate(inst, f.solution).ok);
}

TEST(FleetLimit, LeavesOutOnlyWhatCannotFitAndPrefersEarlyDeadlines) {
    Instance inst = line(10, 4, 2);  // room for 8 of 10
    inst.nodes[2].due = 900;
    inst.nodes[7].due = 900;
    inst.nodes[4].due = 1000;
    SolveOptions o;
    o.time_limit_s = 0.2;
    ValidationResult v = validate(inst, solve(inst, o).solution);
    EXPECT_TRUE(v.routes_ok);
    ASSERT_EQ(v.unserved.size(), 2u);
    for (int c : v.unserved) EXPECT_TRUE(c != 2 && c != 7);
}

TEST(FleetLimit, ImpossibleStopIsLeftOutAndTheRestServed) {
    Instance inst = line(5, 10, 2);
    inst.nodes[3].demand = 99;  // bigger than any vehicle
    inst.nodes[5].due = 1;      // 5 away, due at 1
    SolveOptions o;
    o.time_limit_s = 0.2;
    ValidationResult v = validate(inst, solve(inst, o).solution);
    EXPECT_EQ(v.unserved, (std::vector<int>{3, 5}));
    EXPECT_TRUE(v.routes_ok);
}

TEST(FleetLimit, FeasibleStartIsReturnedUnchanged) {
    Instance inst = test::random_instance(30, 3, 200, 100);
    Solution s = clarke_wright(inst);
    FleetFit f = fit_to_fleet(inst, s, Clock::now() + std::chrono::seconds(1), 1);
    EXPECT_EQ(f.solution.routes, s.routes);
    EXPECT_TRUE(f.unassigned.empty());
}

// ---- several trips per vehicle ------------------------------------------------------

TEST(MultiTrip, OneScooterDeliversEverythingInSeveralTrips) {
    Instance inst = line(10, 4, 1);  // 10 parcels, room for 4: needs 3 trips
    inst.multi_trip = true;
    inst.reload_time = 5;
    SolveOptions o;
    o.time_limit_s = 0.2;
    Solution s = solve(inst, o).solution;
    ValidationResult v = validate(inst, s);
    EXPECT_TRUE(v.ok) << (v.errors.empty() ? "" : v.errors[0]);
    EXPECT_EQ(v.vehicles, 1);
    EXPECT_EQ(std::count(s.routes[0].begin(), s.routes[0].end(), 0), 2);  // 2 reloads
    // Best split is {10,9,8,7}, {6,5,4,3}, {2,1}: 2 * (10 + 6 + 2).
    EXPECT_NEAR(v.distance, 36, 1e-6);
}

TEST(MultiTrip, ReloadTimeCountsAgainstTheShift) {
    Instance inst = line(4, 1, 1);  // four separate trips, 2+4+6+8 = 20 of driving
    inst.multi_trip = true;
    inst.reload_time = 10;
    SolveOptions o;
    o.time_limit_s = 0.2;
    inst.nodes[0].due = 50;  // 20 driving + 3 reloads of 10 = exactly enough
    EXPECT_TRUE(validate(inst, solve(inst, o).solution).ok);
    inst.nodes[0].due = 49;
    ValidationResult v = validate(inst, solve(inst, o).solution);
    EXPECT_TRUE(v.routes_ok);
    EXPECT_EQ(v.unserved.size(), 1u);
}

TEST(MultiTrip, ValidatorChecksLoadPerTripAndRejectsStrayReloads) {
    Instance inst = line(4, 2, 1);
    EXPECT_FALSE(validate(inst, {{{1, 2, 0, 3, 4}}}).routes_ok);  // trips not allowed
    inst.multi_trip = true;
    EXPECT_TRUE(validate(inst, {{{1, 2, 0, 3, 4}}}).ok);
    EXPECT_FALSE(validate(inst, {{{1, 0, 2, 3, 4}}}).routes_ok);  // 3 parcels on trip 2
    EXPECT_FALSE(validate(inst, {{{0, 1, 2}}}).routes_ok);
}

class MultiTripRandom : public ::testing::TestWithParam<int> {};
TEST_P(MultiTripRandom, RoutesAreValidAndAtLeastAsManyStopsAreServed) {
    Instance inst = test::random_instance(40, GetParam(), 150, 60, 3);
    SolveOptions o;
    o.time_limit_s = 0.3;
    const size_t single = validate(inst, solve(inst, o).solution).unserved.size();
    inst.multi_trip = true;
    inst.reload_time = 15;
    for (auto* algo : {"nn", "savings+ls", "savings+ls+sa"}) {
        o.algo = algo;
        ValidationResult v = validate(inst, solve(inst, o).solution);
        EXPECT_TRUE(v.routes_ok) << algo << (v.errors.empty() ? "" : v.errors[0]);
        EXPECT_LE(v.vehicles, 3);
        if (std::string(algo) != "nn") EXPECT_LE(v.unserved.size(), single) << algo;
    }
}
INSTANTIATE_TEST_SUITE_P(Seeds, MultiTripRandom, ::testing::Range(1, 9));
