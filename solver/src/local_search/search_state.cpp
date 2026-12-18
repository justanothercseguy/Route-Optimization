#include "vrp/local_search/search_state.hpp"

#include <algorithm>
#include <cmath>
#include <numeric>

#include "vrp/kdtree.hpp"

namespace vrp {

std::vector<std::vector<int>> build_neighbor_lists(const Instance& inst, int k, bool use_matrix) {
    const int n = inst.size();
    // Reload nodes (multi-trip) are the last ones and all sit on the depot. Lists are built
    // from customers only, otherwise dozens of identical reloads would crowd them out;
    // afterwards every node gets a couple of reloads as extra neighbours.
    int customers = n - 1;
    while (customers > 0 && inst.nodes[customers].reload) --customers;
    const int reloads = n - 1 - customers;
    k = std::max(1, std::min(k, customers - 1));
    std::vector<std::vector<int>> nb(n);
    if (n <= 2) return nb;
    if (!use_matrix) {
        std::vector<std::pair<double, double>> pts;
        // For lon/lat, scale longitude by cos(latitude) so the plane is roughly
        // isotropic (equirectangular projection) — good enough for ranking.
        const double lat0 = inst.nodes[0].y * 3.14159265358979 / 180.0;
        const double sx = inst.geo ? std::cos(lat0) : 1.0;
        for (int i = 1; i <= customers; ++i) pts.emplace_back(inst.nodes[i].x * sx, inst.nodes[i].y);
        KdTree tree(pts);
        for (int i = 1; i < n; ++i) {
            if (i <= customers && customers == 1) continue;
            for (int j : tree.nearest(inst.nodes[i].x * sx, inst.nodes[i].y, k, i <= customers ? i - 1 : -1))
                nb[i].push_back(j + 1);
        }
    } else {
        std::vector<int> idx;
        for (int i = 1; i < n; ++i) {
            idx.clear();
            for (int j = 1; j <= customers; ++j)
                if (j != i) idx.push_back(j);
            auto key = [&](int j) { return std::min(inst.dist(i, j), inst.dist(j, i)); };
            const auto kk = std::min<size_t>(k, idx.size());
            std::partial_sort(idx.begin(), idx.begin() + kk, idx.end(),
                              [&](int a, int b) { return key(a) < key(b); });
            nb[i].assign(idx.begin(), idx.begin() + kk);
        }
    }
    for (int i = 1; reloads > 0 && i < n; ++i)
        for (int e = 0; e < std::min(2, reloads); ++e) {
            const int v = customers + 1 + (i + e) % reloads;
            if (v != i) nb[i].push_back(v);
        }
    return nb;
}

SearchState::SearchState(const Instance& inst, const Solution& sol, int num_neighbors)
    : inst_(&inst), routes_(sol.routes), route_of_(inst.size(), -1), pos_of_(inst.size(), -1) {
    neighbors_ = build_neighbor_lists(inst, num_neighbors, inst.explicit_matrix);
    cache_.resize(routes_.size());
    for (int r = 0; r < static_cast<int>(routes_.size()); ++r) rebuild(r);
    total_ = 0;
    for (auto& c : cache_) total_ += c.suffix[0].distance;
}

void SearchState::rebuild(int r) {
    cache_[r].build((*inst_), routes_[r]);
    for (int p = 1; p + 1 < static_cast<int>(cache_[r].seq.size()); ++p) {
        route_of_[cache_[r].seq[p]] = r;
        pos_of_[cache_[r].seq[p]] = p;
    }
}

Segment SearchState::eval_pieces(const Pieces& ps) const {
    Segment s;
    for (const Piece& p : ps) {
        const RouteCache& c = cache_[p.route];
        s = concat((*inst_), s, p.rev ? c.reversed((*inst_), p.a, p.b) : c.range((*inst_), p.a, p.b));
    }
    return s;
}

bool SearchState::td_feasible(const Pieces& ps) const {
    const Instance& in = *inst_;
    const Piece& first = ps.front();
    const Piece& last = ps.back();
    const RouteCache& cf = cache_[first.route];
    // first piece must be an unreversed prefix (always true for our moves)
    if (first.rev || first.a != 0) return false;
    if (!cf.fwd_ok[first.b]) return false;
    double t = cf.fwd_start[first.b];
    int cur = cf.seq[first.b];
    auto visit = [&](int node) {
        const double svc = cur == 0 ? 0.0 : in.nodes[cur].service;
        t = std::max(in.arrive(cur, node, t + svc), in.nodes[node].ready);
        cur = node;
        return t <= in.nodes[node].due + 1e-6;
    };
    for (size_t k = 1; k + 1 < ps.size(); ++k) {
        const Piece& p = ps[k];
        const auto& seq = cache_[p.route].seq;
        if (p.rev) {
            for (int q = p.b; q >= p.a; --q)
                if (!visit(seq[q])) return false;
        } else {
            for (int q = p.a; q <= p.b; ++q)
                if (!visit(seq[q])) return false;
        }
    }
    if (ps.size() == 1) return true;
    const RouteCache& cl = cache_[last.route];
    const int b = last.a;
    const int node = cl.seq[b];
    const double svc = cur == 0 ? 0.0 : in.nodes[cur].service;
    const double start = std::max(in.arrive(cur, node, t + svc), in.nodes[node].ready);
    return start <= cl.latest[b] + 1e-6;
}

bool SearchState::feasible(const Pieces& ps, const Segment& seg) const {
    if (!inst_->time_dependent()) return seg.feasible(*inst_);
    return seg.load <= inst_->capacity + 1e-6 && td_feasible(ps);
}

std::vector<int> SearchState::materialise(const Pieces& ps) const {
    std::vector<int> seq;
    for (const Piece& p : ps) {
        const auto& s = cache_[p.route].seq;
        if (p.rev)
            for (int q = p.b; q >= p.a; --q) seq.push_back(s[q]);
        else
            for (int q = p.a; q <= p.b; ++q) seq.push_back(s[q]);
    }
    // strip the depots at both ends
    return std::vector<int>(seq.begin() + 1, seq.end() - 1);
}

bool SearchState::plan(const Move& m, int& ra, Pieces& pa, int& rb, Pieces& pb) const {
    ra = route_of_[m.u];
    rb = route_of_[m.v];
    if (ra < 0 || rb < 0 || m.u == m.v) return false;
    const int pu = pos_of_[m.u], pv = pos_of_[m.v];
    const int endA = static_cast<int>(cache_[ra].seq.size()) - 1;
    const int endB = static_cast<int>(cache_[rb].seq.size()) - 1;
    pa.clear();
    pb.clear();

    switch (m.type) {
        case MoveType::Relocate: {
            const int L = m.len;
            const int last = pu + L - 1;  // block = positions pu..last
            if (last >= endA) return false;  // block would include the depot
            const int q = m.before ? pv - 1 : pv;  // insert after position q of route rb
            if (ra != rb) {
                pa = {{ra, 0, pu - 1}, {ra, last + 1, endA}};
                pb = {{rb, 0, q}, {ra, pu, last}, {rb, q + 1, endB}};
                return true;
            }
            if (q >= pu - 1 && q <= last) return false;  // no-op / overlapping
            if (q < pu - 1)
                pa = {{ra, 0, q}, {ra, pu, last}, {ra, q + 1, pu - 1}, {ra, last + 1, endA}};
            else
                pa = {{ra, 0, pu - 1}, {ra, last + 1, q}, {ra, pu, last}, {ra, q + 1, endA}};
            rb = -1;
            return true;
        }
        case MoveType::Swap: {
            if (ra != rb) {
                pa = {{ra, 0, pu - 1}, {rb, pv, pv}, {ra, pu + 1, endA}};
                pb = {{rb, 0, pv - 1}, {ra, pu, pu}, {rb, pv + 1, endB}};
                return true;
            }
            const int i = std::min(pu, pv), j = std::max(pu, pv);
            if (j == i + 1)
                pa = {{ra, 0, i - 1}, {ra, j, j}, {ra, i, i}, {ra, j + 1, endA}};
            else
                pa = {{ra, 0, i - 1}, {ra, j, j}, {ra, i + 1, j - 1}, {ra, i, i}, {ra, j + 1, endA}};
            rb = -1;
            return true;
        }
        case MoveType::TwoOptStar: {  // exchange tails so that u is followed by v
            if (ra == rb) return false;
            pa = {{ra, 0, pu}, {rb, pv, endB}};
            pb = {{rb, 0, pv - 1}, {ra, pu + 1, endA}};
            return true;
        }
        case MoveType::TwoOpt: {  // reverse seq[i+1..j] so that seq[i] is followed by seq[j]
            if (ra != rb) return false;
            int i, j;
            if (pu < pv) i = pu, j = pv;
            else i = pv - 1, j = pu - 1;
            if (j - i < 2) return false;
            pa = {{ra, 0, i}, {ra, i + 1, j, true}, {ra, j + 1, endA}};
            rb = -1;
            return true;
        }
    }
    return false;
}

EvalResult SearchState::evaluate(const Move& m) const {
    EvalResult res;
    int ra, rb;
    Pieces pa, pb;
    if (!plan(m, ra, pa, rb, pb)) return res;
    res.valid = true;
    const Segment sa = eval_pieces(pa);
    double old_d = cache_[ra].suffix[0].distance;
    double new_d = sa.distance;
    bool feas = feasible(pa, sa);
    if (rb >= 0) {
        const Segment sb = eval_pieces(pb);
        old_d += cache_[rb].suffix[0].distance;
        new_d += sb.distance;
        feas = feas && feasible(pb, sb);
    }
    res.delta = new_d - old_d;
    res.feasible = feas;
    return res;
}

void SearchState::apply(const Move& m) {
    int ra, rb;
    Pieces pa, pb;
    if (!plan(m, ra, pa, rb, pb)) return;
    const double old_d = cache_[ra].suffix[0].distance + (rb >= 0 ? cache_[rb].suffix[0].distance : 0);
    Route na = materialise(pa);
    Route nb = rb >= 0 ? materialise(pb) : Route{};
    routes_[ra] = std::move(na);
    if (rb >= 0) routes_[rb] = std::move(nb);
    rebuild(ra);
    if (rb >= 0) rebuild(rb);
    total_ += cache_[ra].suffix[0].distance + (rb >= 0 ? cache_[rb].suffix[0].distance : 0) - old_d;
}

Solution SearchState::solution() const {
    Solution s;
    for (const auto& r : routes_)
        if (!r.empty()) s.routes.push_back(r);
    return s;
}

}  // namespace vrp
