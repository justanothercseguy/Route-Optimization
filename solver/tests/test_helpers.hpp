#pragma once
#include <random>

#include "vrp/instance.hpp"

namespace vrp::test {
// Random CVRPTW instance on a 100x100 square. `tw_width` controls how tight the
// time windows are (large = loose). Horizon is wide enough that every customer
// can be served alone, so a feasible solution always exists with n vehicles.
Instance random_instance(int customers, unsigned seed, double tw_width = 1e9, double capacity = 1e9,
                         int vehicles = -1);
}  // namespace vrp::test
