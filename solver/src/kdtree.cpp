#include "vrp/kdtree.hpp"

#include <algorithm>
#include <numeric>

namespace vrp {

KdTree::KdTree(std::vector<std::pair<double, double>> points) : pts_(std::move(points)) {
    std::vector<int> idx(pts_.size());
    std::iota(idx.begin(), idx.end(), 0);
    nodes_.reserve(pts_.size());
    root_ = build(idx, 0, static_cast<int>(idx.size()), 0);
}

int KdTree::build(std::vector<int>& idx, int lo, int hi, int depth) {
    if (lo >= hi) return -1;
    const int axis = depth % 2;
    const int mid = (lo + hi) / 2;
    std::nth_element(idx.begin() + lo, idx.begin() + mid, idx.begin() + hi, [&](int a, int b) {
        return axis == 0 ? pts_[a].first < pts_[b].first : pts_[a].second < pts_[b].second;
    });
    const int id = static_cast<int>(nodes_.size());
    nodes_.push_back({idx[mid], -1, -1, axis});
    const int l = build(idx, lo, mid, depth + 1);
    const int r = build(idx, mid + 1, hi, depth + 1);
    nodes_[id].left = l;
    nodes_[id].right = r;
    return id;
}

// Max-heap of (squared distance, index) holding the best k found so far.
void KdTree::search(int node, double x, double y, int k, int skip,
                    std::priority_queue<std::pair<double, int>>& heap) const {
    if (node < 0) return;
    const KdNode& nd = nodes_[node];
    const auto& p = pts_[nd.point];
    if (nd.point != skip) {
        const double d2 = (p.first - x) * (p.first - x) + (p.second - y) * (p.second - y);
        if (static_cast<int>(heap.size()) < k) heap.emplace(d2, nd.point);
        else if (d2 < heap.top().first) {
            heap.pop();
            heap.emplace(d2, nd.point);
        }
    }
    const double diff = nd.axis == 0 ? x - p.first : y - p.second;
    const int near = diff < 0 ? nd.left : nd.right;
    const int far = diff < 0 ? nd.right : nd.left;
    search(near, x, y, k, skip, heap);
    // Only cross the splitting line if a closer point could be on the other side.
    if (static_cast<int>(heap.size()) < k || diff * diff < heap.top().first)
        search(far, x, y, k, skip, heap);
}

std::vector<int> KdTree::nearest(double x, double y, int k, int skip) const {
    std::priority_queue<std::pair<double, int>> heap;
    search(root_, x, y, k, skip, heap);
    std::vector<int> out(heap.size());
    for (int i = static_cast<int>(out.size()) - 1; i >= 0; --i) {
        out[i] = heap.top().second;
        heap.pop();
    }
    return out;
}

}  // namespace vrp
