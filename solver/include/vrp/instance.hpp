// Instance model for the Capacitated VRP with Time Windows (CVRPTW).
//
// Node 0 is always the depot; nodes 1..n-1 are customers. Distances and travel
// times are stored as dense n x n matrices (row-major) so that every lookup is O(1).
// Memory is O(n^2): 1000 stops -> 1e6 doubles = 8 MB per matrix, which is fine.
#pragma once

#include <string>
#include <vector>

namespace vrp {

struct Node {
    std::string id;       // external id (kept so the API can map results back)
    double x = 0, y = 0;  // planar coordinates (Solomon/CVRPLIB) or lon/lat when geo
    double demand = 0;    // load picked up / dropped at this node
    double ready = 0;     // earliest time service may start
    double due = 1e18;    // latest time service may start
    double service = 0;   // time spent at the node
    bool reload = false;  // a mid-route stop at the depot: the load starts again from 0
};

class Instance {
public:
    std::string name;
    std::vector<Node> nodes;  // nodes[0] = depot
    int num_vehicles = 1;
    double capacity = 1e18;
    // Multi-trip: a vehicle may return to the depot, spend `reload_time` there and go out
    // again. In a Solution, a 0 inside a route is such a reload: {1, 2, 0, 3} = two trips.
    bool multi_trip = false;
    double reload_time = 0;
    bool geo = false;  // true when x = longitude, y = latitude
    bool explicit_matrix = false;  // distances came from a matrix (e.g. road network)

    int size() const { return static_cast<int>(nodes.size()); }
    int num_customers() const { return size() - 1; }

    double dist(int i, int j) const { return dist_[static_cast<size_t>(i) * n_ + j]; }
    double time(int i, int j) const { return time_[static_cast<size_t>(i) * n_ + j]; }

    // ---- Time-dependent travel times (traffic) ------------------------------------
    // The day is cut into slots; slot s starts at slot_start[s] (slot 0 also covers
    // everything before, the last slot everything after) and has its own n x n
    // travel-time matrix. Travel across slot boundaries uses the Ichoua–Gendreau–
    // Potvin model: speed is constant inside a slot and the trip "progresses" at
    // 1/T_s(i,j) of the arc per minute. This guarantees FIFO: leaving later never
    // makes you arrive earlier, which keeps waiting and time-window logic sound.
    bool time_dependent() const { return !slot_start_.empty(); }
    int num_slots() const { return static_cast<int>(slot_start_.size()); }
    void set_time_slots(std::vector<double> starts, std::vector<std::vector<double>> matrices);

    // Arrival time at j when leaving i at time `depart`. O(1) static, O(slots crossed) TD.
    double arrive(int i, int j, double depart) const;
    // Latest departure from i that still reaches j by `deadline` (inverse of arrive). Needs FIFO.
    double latest_departure(int i, int j, double deadline) const;

    // Builds the matrices. If `dist_matrix` is empty, distances are computed from
    // coordinates (Euclidean, or haversine metres when geo). `rounding` is
    // "none", "round" (CVRPLIB convention) or "trunc1" (truncate to 1 decimal).
    // If `time_matrix` is empty, travel time = distance / speed.
    void build_matrices(const std::vector<std::vector<double>>& dist_matrix,
                        const std::vector<std::vector<double>>& time_matrix,
                        const std::string& rounding = "none", double speed = 1.0);

    // Same problem with only the given nodes (keep[0] must be the depot). Node i of the
    // result is keep[i] here. O(slots * k^2).
    Instance subset(const std::vector<int>& keep) const;

    // This instance plus k "reload" nodes at the end (indices size()..size()+k-1): copies of
    // the depot that reset the load and take reload_time.
    Instance with_reloads(int k) const;

    // Direct construction helpers (used by tests).
    void set_matrices(std::vector<double> dist, std::vector<double> time);

private:
    double slot_time(int s, int i, int j) const { return slot_time_[s][static_cast<size_t>(i) * n_ + j]; }
    int slot_of(double t) const;  // slot containing t (binary search)

    size_t n_ = 0;
    std::vector<double> dist_, time_;
    std::vector<double> slot_start_;
    std::vector<std::vector<double>> slot_time_;
};

// JSON I/O (implemented in instance.cpp using nlohmann/json).
Instance load_instance(const std::string& path);
Instance parse_instance(const std::string& json_text);

}  // namespace vrp
