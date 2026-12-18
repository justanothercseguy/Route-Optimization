#include <gtest/gtest.h>

#include "test_helpers.hpp"
#include "vrp/construction/construction.hpp"
#include "vrp/local_search/local_search.hpp"
#include "vrp/solver.hpp"
#include "vrp/validator.hpp"

using namespace vrp;

namespace {
// Rush-hour style profile: base times x {1, 2, 1.2, 1.7} in 4 slots; each arc gets its
// own slight variation so different roads are slowed differently.
Instance with_traffic(Instance inst, unsigned seed) {
    std::mt19937 rng(seed);
    std::vector<double> starts = {0, 100, 200, 300};
    std::vector<double> mult = {1.0, 2.0, 1.2, 1.7};
    const int n = inst.size();
    std::vector<std::vector<double>> mats;
    for (double m : mult) {
        std::vector<double> t(static_cast<size_t>(n) * n);
        for (int i = 0; i < n; ++i)
            for (int j = 0; j < n; ++j)
                t[static_cast<size_t>(i) * n + j] = inst.time(i, j) * m * (1.0 + (rng() % 30) / 100.0);
        mats.push_back(std::move(t));
    }
    inst.set_time_slots(starts, mats);
    return inst;
}
}  // namespace

TEST(Traffic, ArrivalIsFifoAndInverseIsConsistent) {
    Instance inst = with_traffic(test::random_instance(10, 3), 3);
    for (int i = 0; i < inst.size(); ++i)
        for (int j = 0; j < inst.size(); ++j) {
            if (i == j) continue;
            double prev = -1e18;
            for (double t = -50; t < 450; t += 3.7) {
                const double a = inst.arrive(i, j, t);
                EXPECT_GE(a, prev - 1e-9) << "FIFO violated";  // leaving later never arrives earlier
                EXPECT_GE(a, t);
                prev = a;
                EXPECT_NEAR(inst.latest_departure(i, j, a), t, 1e-6);
            }
        }
}

TEST(Traffic, SlowSlotTakesLonger) {
    Instance inst = with_traffic(test::random_instance(30, 1), 1);
    // pick a short arc so the whole trip fits in one slot
    int bi = 1, bj = 2;
    for (int i = 1; i < inst.size(); ++i)
        for (int j = 1; j < inst.size(); ++j)
            if (i != j && inst.time(i, j) < inst.time(bi, bj)) bi = i, bj = j;
    ASSERT_LT(inst.time(bi, bj) * 2.6, 100.0);
    const double quiet = inst.arrive(bi, bj, -500) + 500;  // slot 0 (x1)
    const double rush = inst.arrive(bi, bj, 100) - 100;    // slot 1 (x2)
    EXPECT_GT(rush, 1.5 * quiet);
}

TEST(Traffic, PredictedFeasibilityMatchesValidator) {
    for (unsigned seed = 1; seed <= 20; ++seed) {
        Instance inst = with_traffic(test::random_instance(25, seed, 120 + 5 * seed, 70), seed);
        SearchState st(inst, regret_insertion(inst, 2), 8);
        std::mt19937 rng(seed);
        int checked = 0;
        for (int it = 0; it < 2000; ++it) {
            const int u = 1 + rng() % 25;
            const int nbv = st.neighbors()[u][rng() % st.neighbors()[u].size()];
            Move m{static_cast<MoveType>(rng() % 4), u, nbv, 1 + static_cast<int>(rng() % 3), rng() % 2 == 0};
            EvalResult ev = st.evaluate(m);
            if (!ev.valid) continue;
            SearchState copy = st;
            copy.apply(m);
            ValidationResult v = validate(inst, copy.solution());
            bool ok = true;
            for (auto& e : v.errors)
                if (e.find("vehicles") == std::string::npos) ok = false;
            ASSERT_EQ(ok, ev.feasible) << "seed " << seed << " type " << int(m.type);
            if (ev.feasible) st = copy;
            ++checked;
        }
        EXPECT_GT(checked, 100);
    }
}

TEST(Traffic, AllAlgorithmsValidUnderTraffic) {
    for (unsigned seed = 1; seed <= 10; ++seed) {
        Instance inst = with_traffic(test::random_instance(40, seed, 100 + 10 * seed, 80), seed);
        for (std::string algo : {"nn", "savings", "sweep", "regret3", "savings+ls", "regret3+ls+sa"}) {
            SolveOptions o;
            o.algo = algo;
            o.sa_iterations = 3000;
            SolveResult r = solve(inst, o);
            ValidationResult v = validate(inst, r.solution);
            EXPECT_TRUE(v.ok) << algo << " seed " << seed << ": " << (v.errors.empty() ? "" : v.errors[0]);
        }
    }
}
