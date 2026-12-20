#include <gtest/gtest.h>

#include "test_helpers.hpp"
#include "vrp/construction/construction.hpp"
#include "vrp/local_search/local_search.hpp"
#include "vrp/solver.hpp"
#include "vrp/validator.hpp"

using namespace vrp;

// Core property of the fast move evaluation: the predicted delta and
// feasibility must match what actually happens after applying the move.
TEST(SearchState, PredictedDeltaMatchesReality) {
    for (unsigned seed = 1; seed <= 30; ++seed) {
        Instance inst = test::random_instance(30, seed, 100 + 5 * seed, 70);
        SearchState st(inst, regret_insertion(inst, 2), 8);
        std::mt19937 rng(seed);
        int checked = 0;
        for (int it = 0; it < 3000; ++it) {
            const int u = 1 + rng() % 30;
            const int nbv = st.neighbors()[u][rng() % st.neighbors()[u].size()];
            Move m{static_cast<MoveType>(rng() % 4), u, nbv, 1 + static_cast<int>(rng() % 3), rng() % 2 == 0};
            EvalResult ev = st.evaluate(m);
            if (!ev.valid) continue;
            SearchState copy = st;
            const double before = copy.distance();
            copy.apply(m);
            Solution after = copy.solution();
            ASSERT_NEAR(after.distance(inst), before + ev.delta, 1e-6) << "seed " << seed;
            ValidationResult v = validate(inst, after);
            bool route_feasible = true;  // ignore fleet-size errors here
            for (auto& e : v.errors)
                if (e.find("vehicles") == std::string::npos) route_feasible = false;
            ASSERT_EQ(route_feasible, ev.feasible) << "seed " << seed << " type " << int(m.type);
            if (ev.feasible) st = copy;
            ++checked;
        }
        EXPECT_GT(checked, 100);
    }
}

TEST(LocalSearch, NeverWorsensAndStaysValid) {
    for (unsigned seed = 1; seed <= 15; ++seed) {
        Instance inst = test::random_instance(60, seed, 120, 90);
        Solution start = nearest_neighbor(inst);
        std::mt19937_64 rng(seed);
        Solution s = local_search(inst, start, {}, Clock::now() + std::chrono::seconds(5), rng);
        EXPECT_TRUE(validate(inst, s).ok);
        EXPECT_LE(s.distance(inst), start.distance(inst) + 1e-6);
    }
}

TEST(SimulatedAnnealing, ValidAndReproducibleWithIterationBudget) {
    Instance inst = test::random_instance(50, 3, 150, 100);
    SolveOptions o;
    o.algo = "savings+ls+sa";
    o.sa_iterations = 20000;
    o.time_limit_s = 30;
    o.seed = 42;
    SolveResult a = solve(inst, o), b = solve(inst, o);
    EXPECT_TRUE(validate(inst, a.solution).ok);
    EXPECT_DOUBLE_EQ(a.solution.distance(inst), b.solution.distance(inst));
}

TEST(RuinRecreate, ValidReproducibleAndNotWorseThanItsStart) {
    for (bool multi_trip : {false, true}) {
        Instance inst = test::random_instance(60, 5, 120, 100);
        inst.multi_trip = multi_trip;
        SolveOptions o;
        o.algo = "savings+ls+rr";
        o.sa_iterations = 3000;  // iteration budget -> reproducible
        o.time_limit_s = 30;
        o.seed = 7;
        SolveResult a = solve(inst, o), b = solve(inst, o);
        EXPECT_TRUE(validate(inst, a.solution).ok);
        EXPECT_DOUBLE_EQ(a.solution.distance(inst), b.solution.distance(inst));
        o.algo = "savings+ls";
        EXPECT_LE(a.solution.distance(inst), solve(inst, o).solution.distance(inst) + 1e-6);
    }
}

TEST(Solver, ReoptimiseFromInitialSolution) {
    Instance inst = test::random_instance(25, 9, 200, 100);
    Solution partial{{{1, 2, 3}, {4, 5}}};  // pretend customers 6..25 were just added
    SolveOptions o;
    o.algo = "initial+ls";
    o.initial = partial;
    SolveResult r = solve(inst, o);
    EXPECT_TRUE(validate(inst, r.solution).ok);
}
