#include <gtest/gtest.h>

#include "test_helpers.hpp"
#include "vrp/construction/construction.hpp"
#include "vrp/validator.hpp"

using namespace vrp;

class ConstructionTest : public ::testing::TestWithParam<int> {};

TEST_P(ConstructionTest, AllHeuristicsProduceValidSolutions) {
    const unsigned seed = GetParam();
    Instance inst = test::random_instance(40, seed, /*tw_width=*/80 + seed * 10, /*capacity=*/80);
    for (auto* name : {"nn", "savings", "sweep", "cheapest", "regret2", "regret3"}) {
        Solution s;
        std::string n = name;
        if (n == "nn") s = nearest_neighbor(inst);
        else if (n == "savings") s = clarke_wright(inst);
        else if (n == "sweep") s = sweep(inst);
        else if (n == "cheapest") s = regret_insertion(inst, 1);
        else if (n == "regret2") s = regret_insertion(inst, 2);
        else s = regret_insertion(inst, 3);
        ValidationResult v = validate(inst, s);
        EXPECT_TRUE(v.ok) << name << " seed " << seed << ": " << (v.errors.empty() ? "" : v.errors[0]);
    }
}

INSTANTIATE_TEST_SUITE_P(Seeds, ConstructionTest, ::testing::Range(1, 21));

TEST(Construction, RegretInsertIntoKeepsExistingRoutes) {
    Instance inst = test::random_instance(20, 7);
    Solution s{{{1, 2, 3}}};
    std::vector<int> rest;
    for (int c = 4; c <= 20; ++c) rest.push_back(c);
    regret_insert_into(inst, s, rest);
    EXPECT_TRUE(validate(inst, s).ok);
}
