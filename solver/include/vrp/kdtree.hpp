// 2-D k-d tree for k-nearest-neighbour queries. Used to build the "granular"
// neighbour lists for local search: for each stop we only try moves involving
// its k closest stops, cutting the neighbourhood from O(n^2) to O(n·k).
//
// Build: O(n log n) (median split via nth_element). Query: ~O(log n + k) on
// average for well-spread points; worst case O(n).
#pragma once

#include <queue>
#include <utility>
#include <vector>

namespace vrp {

class KdTree {
public:
    // points[i] = (x, y); returned indices refer to this vector.
    explicit KdTree(std::vector<std::pair<double, double>> points);
    // Indices of the k nearest points to (x, y), closest first. `skip` is excluded.
    std::vector<int> nearest(double x, double y, int k, int skip = -1) const;

private:
    struct KdNode {
        int point = -1, left = -1, right = -1, axis = 0;
    };
    int build(std::vector<int>& idx, int lo, int hi, int depth);
    void search(int node, double x, double y, int k, int skip,
                std::priority_queue<std::pair<double, int>>& heap) const;

    std::vector<std::pair<double, double>> pts_;
    std::vector<KdNode> nodes_;
    int root_ = -1;
};

}  // namespace vrp
