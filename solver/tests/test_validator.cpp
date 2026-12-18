#include <gtest/gtest.h>

#include "test_helpers.hpp"
#include "vrp/validator.hpp"

using namespace vrp;

namespace {
Instance tiny() {
    // depot at origin, 3 customers on a line; capacity 10.
    Instance inst;
    inst.capacity = 10;
    inst.num_vehicles = 2;
    inst.nodes = {{"d", 0, 0, 0, 0, 100, 0}, {"a", 1, 0, 4, 0, 100, 0},
                  {"b", 2, 0, 4, 0, 100, 0}, {"c", 3, 0, 4, 0, 5, 0}};
    inst.build_matrices({}, {});
    return inst;
}
}  // namespace

TEST(Validator, AcceptsFeasible) {
    Instance inst = tiny();
    Solution s{{{1, 2}, {3}}};
    auto v = validate(inst, s);
    EXPECT_TRUE(v.ok);
    EXPECT_DOUBLE_EQ(v.distance, 4 + 6);
    EXPECT_EQ(v.vehicles, 2);
}

TEST(Validator, RejectsMissingCustomer) {
    EXPECT_FALSE(validate(tiny(), Solution{{{1, 2}}}).ok);
}

TEST(Validator, RejectsDuplicate) {
    EXPECT_FALSE(validate(tiny(), Solution{{{1, 2}, {3, 1}}}).ok);
}

TEST(Validator, RejectsOverCapacity) {
    EXPECT_FALSE(validate(tiny(), Solution{{{1, 2, 3}}}).ok);  // 12 > 10
}

TEST(Validator, RejectsLateArrival) {
    Instance inst = tiny();
    inst.capacity = 100;
    // visiting c last: arrive at t=3 is fine; make c's window tight and visit it late
    inst.nodes[3].due = 2;
    inst.build_matrices({}, {});
    EXPECT_FALSE(validate(inst, Solution{{{1, 2, 3}}}).ok);
}

TEST(Validator, RejectsTooManyVehicles) {
    EXPECT_FALSE(validate(tiny(), Solution{{{1}, {2}, {3}}}).ok);
}

TEST(Validator, RejectsInvalidNode) {
    EXPECT_FALSE(validate(tiny(), Solution{{{1, 2}, {3, 7}}}).ok);
}

TEST(Validator, WaitingIsAllowed) {
    Instance inst = tiny();
    inst.nodes[1].ready = 50;  // arrive at 1, wait until 50
    inst.build_matrices({}, {});
    EXPECT_TRUE(validate(inst, Solution{{{1, 2}, {3}}}).ok);
}
