#include "vrp/exact/exact.hpp"

#include <algorithm>
#include <limits>
#include <numeric>
#include <stdexcept>
#include <tuple>

namespace vrp {

static double tour_length(const Instance& inst, const std::vector<int>& t) {
    double d = inst.dist(0, t.front()) + inst.dist(t.back(), 0);
    for (size_t k = 0; k + 1 < t.size(); ++k) d += inst.dist(t[k], t[k + 1]);
    return d;
}

TspResult tsp_brute_force(const Instance& inst) {
    const int n = inst.num_customers();
    TspResult best;
    if (n == 0) return best;
    if (n > 10) throw std::runtime_error("brute force is limited to 10 customers");
    std::vector<int> perm(n);
    std::iota(perm.begin(), perm.end(), 1);
    best.length = std::numeric_limits<double>::infinity();
    do {
        double len = tour_length(inst, perm);
        if (len < best.length - 1e-9) {
            best.length = len;
            best.tour = perm;
        }
    } while (std::next_permutation(perm.begin(), perm.end()));
    return best;
}

TspResult tsp_held_karp(const Instance& inst) {
    const int n = inst.num_customers();  // customers are 1..n, bit (c-1)
    TspResult res;
    if (n == 0) return res;
    if (n > 20) throw std::runtime_error("Held–Karp is limited to 20 customers");
    const size_t full = (size_t{1} << n);
    const double INF = std::numeric_limits<double>::infinity();
    std::vector<double> dp(full * n, INF);
    std::vector<int> parent(full * n, -1);
    auto at = [n](size_t mask, int j) { return mask * n + j; };

    for (int j = 0; j < n; ++j) dp[at(size_t{1} << j, j)] = inst.dist(0, j + 1);

    for (size_t mask = 1; mask < full; ++mask) {
        for (int j = 0; j < n; ++j) {
            if (!(mask >> j & 1)) continue;
            const double cur = dp[at(mask, j)];
            if (cur == INF) continue;
            for (int k = 0; k < n; ++k) {
                if (mask >> k & 1) continue;
                const size_t nm = mask | (size_t{1} << k);
                const double cand = cur + inst.dist(j + 1, k + 1);
                if (cand < dp[at(nm, k)]) {
                    dp[at(nm, k)] = cand;
                    parent[at(nm, k)] = j;
                }
            }
        }
    }
    // Close the tour back to the depot.
    res.length = INF;
    int last = -1;
    for (int j = 0; j < n; ++j) {
        double cand = dp[at(full - 1, j)] + inst.dist(j + 1, 0);
        if (cand < res.length) {
            res.length = cand;
            last = j;
        }
    }
    // Walk parents backwards to rebuild the tour.
    size_t mask = full - 1;
    while (last != -1) {
        res.tour.push_back(last + 1);
        int p = parent[at(mask, last)];
        mask &= ~(size_t{1} << last);
        last = p;
    }
    std::reverse(res.tour.begin(), res.tour.end());
    return res;
}

namespace {
// Disjoint-set union with path compression + union by size: ~O(α(n)) per op.
struct UnionFind {
    std::vector<int> parent, size;
    explicit UnionFind(int n) : parent(n), size(n, 1) { std::iota(parent.begin(), parent.end(), 0); }
    int find(int x) {
        while (parent[x] != x) x = parent[x] = parent[parent[x]];
        return x;
    }
    bool unite(int a, int b) {
        a = find(a), b = find(b);
        if (a == b) return false;
        if (size[a] < size[b]) std::swap(a, b);
        parent[b] = a;
        size[a] += size[b];
        return true;
    }
};
}  // namespace

double mst_lower_bound(const Instance& inst) {
    const int n = inst.size();
    std::vector<std::tuple<double, int, int>> edges;
    edges.reserve(static_cast<size_t>(n) * (n - 1) / 2);
    for (int i = 0; i < n; ++i)
        for (int j = i + 1; j < n; ++j)
            edges.emplace_back(std::min(inst.dist(i, j), inst.dist(j, i)), i, j);
    std::sort(edges.begin(), edges.end());
    UnionFind uf(n);
    double total = 0;
    int used = 0;
    for (auto& [w, a, b] : edges) {
        if (uf.unite(a, b)) {
            total += w;
            if (++used == n - 1) break;
        }
    }
    return total;
}

}  // namespace vrp
