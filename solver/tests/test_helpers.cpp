#include "test_helpers.hpp"

#include <algorithm>

namespace vrp::test {

Instance random_instance(int customers, unsigned seed, double tw_width, double capacity, int vehicles) {
    std::mt19937 rng(seed);
    std::uniform_real_distribution<double> coord(0, 100), dem(1, 20), start(0, 400);
    Instance inst;
    inst.name = "random";
    inst.capacity = capacity;
    inst.num_vehicles = vehicles < 0 ? customers + 1 : vehicles;
    Node depot;
    depot.id = "depot";
    depot.x = depot.y = 50;
    depot.ready = 0;
    depot.due = 1000;
    inst.nodes.push_back(depot);
    for (int i = 0; i < customers; ++i) {
        Node c;
        c.id = std::to_string(i + 1);
        c.x = coord(rng);
        c.y = coord(rng);
        c.demand = std::round(dem(rng));
        c.service = 10;
        if (tw_width < 1e8) {
            c.ready = start(rng);
            c.due = c.ready + tw_width;
            // keep it serviceable alone: reachable from depot and back in time
            const double reach = std::hypot(c.x - 50, c.y - 50);
            c.due = std::max(c.due, reach);
            c.ready = std::min(c.ready, c.due);
            if (c.due + c.service + reach > depot.due) c.due = depot.due - c.service - reach;
            c.ready = std::min(c.ready, c.due);
        } else {
            c.ready = 0;
            c.due = 1e9;
        }
        inst.nodes.push_back(c);
    }
    if (tw_width >= 1e8) inst.nodes[0].due = 1e9;
    inst.build_matrices({}, {});
    return inst;
}

}  // namespace vrp::test
