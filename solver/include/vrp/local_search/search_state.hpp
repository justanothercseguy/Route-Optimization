// Shared machinery for local search and simulated annealing.
//
// SearchState keeps the current solution plus, for every route, prefix/suffix
// segment summaries (RouteCache) and, for every customer, which route it is on
// and at which position. A move describes the new route(s) as a short list of
// "pieces" (ranges of existing routes, possibly reversed). Evaluating a move =
// concatenating its pieces:
//   * inter-route moves (relocate/swap/or-opt/2-opt* between two routes) only
//     use prefixes, suffixes and 1–3 single stops -> O(1) cost AND feasibility;
//   * intra-route moves need one middle range -> O(L), L = route length.
#pragma once

#include <random>
#include <vector>

#include "vrp/route_cache.hpp"
#include "vrp/solution.hpp"

namespace vrp {

enum class MoveType { Relocate, Swap, TwoOptStar, TwoOpt };

struct Move {
    MoveType type;
    int u, v;     // customers; v is the "neighbour" from u's neighbour list
    int len = 1;  // Relocate: length of the block starting at u (1 = relocate, 2–3 = Or-opt)
    bool before = false;  // Relocate: insert before v instead of after v
};

struct EvalResult {
    bool valid = false;     // false if the move is a no-op / not applicable
    bool feasible = false;  // time windows + capacity respected
    double delta = 0;       // change in total distance (negative = better)
};

class SearchState {
public:
    SearchState(const Instance& inst, const Solution& sol, int num_neighbors);

    EvalResult evaluate(const Move& m) const;
    void apply(const Move& m);
    Solution solution() const;
    double distance() const { return total_; }

    const std::vector<std::vector<int>>& neighbors() const { return neighbors_; }

private:
    struct Piece {
        int route = -1, a = 0, b = -1;  // positions a..b of route's seq
        bool rev = false;
    };
    using Pieces = std::vector<Piece>;

    // Builds the new sequences of the 1–2 affected routes. Returns false if the
    // move does not apply (e.g. block runs into the depot, or no-op).
    bool plan(const Move& m, int& ra, Pieces& pa, int& rb, Pieces& pb) const;
    Segment eval_pieces(const Pieces& ps) const;
    // Traffic (time-dependent) feasibility: forward time at the end of the first piece
    // (a cached prefix), simulate the middle pieces, compare with the cached latest
    // start of the last piece (a suffix). Cost O(stops in the middle pieces).
    bool td_feasible(const Pieces& ps) const;
    bool feasible(const Pieces& ps, const Segment& seg) const;
    std::vector<int> materialise(const Pieces& ps) const;
    void rebuild(int r);

    const Instance* inst_;  // pointer (not reference) so SearchState is copy-assignable
    std::vector<Route> routes_;
    std::vector<RouteCache> cache_;
    std::vector<int> route_of_, pos_of_;  // pos_of_ = index in cache_[r].seq (depot = 0)
    std::vector<std::vector<int>> neighbors_;
    double total_ = 0;
};

// Builds k-nearest neighbour lists for every customer. Uses a k-d tree on the
// coordinates (O(n log n) build, ~O(log n + k) per query) for Euclidean/geo
// instances. For explicit matrices (road distances) it partially sorts each
// matrix row: O(n^2) total, still done only once.
std::vector<std::vector<int>> build_neighbor_lists(const Instance& inst, int k, bool use_matrix);

}  // namespace vrp
