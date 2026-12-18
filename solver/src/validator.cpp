#include "vrp/validator.hpp"

#include <algorithm>
#include <sstream>

namespace vrp {

ValidationResult validate(const Instance& inst, const Solution& sol, double eps) {
    ValidationResult res;
    const int n = inst.size();
    std::vector<int> seen(n, 0);
    auto fail = [&](const std::string& msg) {
        res.ok = res.routes_ok = false;
        res.errors.push_back(msg);
    };

    for (size_t ri = 0; ri < sol.routes.size(); ++ri) {
        const Route& r = sol.routes[ri];
        if (r.empty()) continue;
        ++res.vehicles;
        double load = 0;
        double t = inst.nodes[0].ready;  // leave the depot as early as allowed
        int prev = 0;
        double leave_after = 0;  // time spent at prev before driving on (0 at the first depot stop)
        double heaviest = 0;     // heaviest single trip
        for (size_t k = 0; k < r.size(); ++k) {
            const int c = r[k];
            if (c == 0 && inst.multi_trip && k > 0 && k + 1 < r.size()) {  // reload at the depot
                t = inst.arrive(prev, 0, t + leave_after);
                res.distance += inst.dist(prev, 0);
                heaviest = std::max(heaviest, load);
                load = 0;
                leave_after = inst.reload_time;
                prev = 0;
                continue;
            }
            if (c <= 0 || c >= n) {
                fail("route " + std::to_string(ri) + " has invalid node " + std::to_string(c));
                continue;
            }
            ++seen[c];
            load += inst.nodes[c].demand;
            double arrive = inst.arrive(prev, c, t + leave_after);
            double start = std::max(arrive, inst.nodes[c].ready);  // early -> wait
            if (start > inst.nodes[c].due + eps) {
                std::ostringstream os;
                os << "route " << ri << ": late at node " << c << " (start " << start
                   << " > due " << inst.nodes[c].due << ")";
                fail(os.str());
            }
            res.distance += inst.dist(prev, c);
            t = start;
            prev = c;
            leave_after = inst.nodes[c].service;
        }
        load = std::max(load, heaviest);
        res.distance += inst.dist(prev, 0);
        double back = inst.arrive(prev, 0, t + leave_after);
        if (back > inst.nodes[0].due + eps) {
            std::ostringstream os;
            os << "route " << ri << ": returns to depot at " << back << " > " << inst.nodes[0].due;
            fail(os.str());
        }
        if (load > inst.capacity + eps) {
            std::ostringstream os;
            os << "route " << ri << ": load " << load << " > capacity " << inst.capacity;
            fail(os.str());
        }
    }
    for (int c = 1; c < n; ++c) {
        if (seen[c] == 0) {
            res.ok = false;
            res.unserved.push_back(c);
            res.errors.push_back("customer " + std::to_string(c) + " is not visited");
        }
        if (seen[c] > 1) fail("customer " + std::to_string(c) + " is visited " +
                              std::to_string(seen[c]) + " times");
    }
    if (res.vehicles > inst.num_vehicles)
        fail("uses " + std::to_string(res.vehicles) + " vehicles but only " +
             std::to_string(inst.num_vehicles) + " available");
    return res;
}

}  // namespace vrp
