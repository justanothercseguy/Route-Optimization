#include "vrp/instance.hpp"

#include <algorithm>
#include <cmath>
#include <fstream>
#include <sstream>
#include <stdexcept>

#include "nlohmann/json.hpp"
#include "vrp/geometry.hpp"

namespace vrp {

using json = nlohmann::json;

void Instance::set_matrices(std::vector<double> dist, std::vector<double> time) {
    n_ = nodes.size();
    if (dist.size() != n_ * n_ || time.size() != n_ * n_)
        throw std::runtime_error("matrix size does not match number of nodes");
    dist_ = std::move(dist);
    time_ = std::move(time);
}

void Instance::set_time_slots(std::vector<double> starts, std::vector<std::vector<double>> matrices) {
    if (starts.size() != matrices.size()) throw std::runtime_error("time slots: starts/matrices mismatch");
    for (auto& m : matrices)
        if (m.size() != n_ * n_) throw std::runtime_error("time slot matrix has wrong size");
    for (size_t s = 1; s < starts.size(); ++s)
        if (starts[s] <= starts[s - 1]) throw std::runtime_error("time slots must be increasing");
    slot_start_ = std::move(starts);
    slot_time_ = std::move(matrices);
    if (!slot_time_.empty()) time_ = slot_time_[0];  // static fallback = first slot
}

Instance Instance::subset(const std::vector<int>& keep) const {
    Instance out;
    out.name = name;
    out.num_vehicles = num_vehicles;
    out.capacity = capacity;
    out.multi_trip = multi_trip;
    out.reload_time = reload_time;
    out.geo = geo;
    out.explicit_matrix = explicit_matrix;
    for (int v : keep) out.nodes.push_back(nodes[v]);
    auto pick = [&](const std::vector<double>& m) {
        std::vector<double> r;
        r.reserve(keep.size() * keep.size());
        for (int a : keep)
            for (int b : keep) r.push_back(m[static_cast<size_t>(a) * n_ + b]);
        return r;
    };
    out.set_matrices(pick(dist_), pick(time_));
    if (time_dependent()) {
        std::vector<std::vector<double>> slots;
        for (const auto& m : slot_time_) slots.push_back(pick(m));
        out.set_time_slots(slot_start_, std::move(slots));
    }
    return out;
}

Instance Instance::with_reloads(int k) const {
    std::vector<int> keep(nodes.size(), 0);
    for (size_t v = 0; v < nodes.size(); ++v) keep[v] = static_cast<int>(v);
    keep.insert(keep.end(), k, 0);
    Instance out = subset(keep);
    for (size_t v = nodes.size(); v < out.nodes.size(); ++v) {
        out.nodes[v].id = "reload";
        out.nodes[v].demand = 0;
        out.nodes[v].service = reload_time;
        out.nodes[v].reload = true;
    }
    return out;
}

int Instance::slot_of(double t) const {
    // last slot whose start <= t (slot 0 if t is before everything)
    auto it = std::upper_bound(slot_start_.begin(), slot_start_.end(), t);
    return it == slot_start_.begin() ? 0 : static_cast<int>(it - slot_start_.begin()) - 1;
}

double Instance::arrive(int i, int j, double depart) const {
    if (slot_start_.empty()) return depart + time(i, j);
    if (i == j) return depart;
    double t = depart, done = 0.0;  // fraction of the arc already driven
    for (int s = slot_of(t);; ++s) {
        const double T = slot_time(s, i, j);
        if (T <= 0) return t;
        const double need = (1.0 - done) * T;  // minutes to finish at this slot's speed
        const bool last = s + 1 >= num_slots();
        if (last || t + need <= slot_start_[s + 1]) return t + need;
        done += (slot_start_[s + 1] - t) / T;
        t = slot_start_[s + 1];
    }
}

double Instance::latest_departure(int i, int j, double deadline) const {
    if (slot_start_.empty()) return deadline - time(i, j);
    if (i == j) return deadline;
    double t = deadline, done = 0.0;  // fraction of the arc covered, walking backwards
    for (int s = slot_of(t);; --s) {
        const double T = slot_time(s, i, j);
        if (T <= 0) return t;
        const double need = (1.0 - done) * T;
        if (s == 0 || t - need >= slot_start_[s]) return t - need;
        done += (t - slot_start_[s]) / T;
        t = slot_start_[s];
    }
}

static double apply_rounding(double v, const std::string& rounding) {
    if (rounding == "round") return std::round(v);
    if (rounding == "trunc1") return std::floor(v * 10.0) / 10.0;
    return v;
}

void Instance::build_matrices(const std::vector<std::vector<double>>& dist_matrix,
                              const std::vector<std::vector<double>>& time_matrix,
                              const std::string& rounding, double speed) {
    n_ = nodes.size();
    dist_.assign(n_ * n_, 0.0);
    time_.assign(n_ * n_, 0.0);
    for (size_t i = 0; i < n_; ++i) {
        for (size_t j = 0; j < n_; ++j) {
            double d;
            if (!dist_matrix.empty()) {
                d = dist_matrix.at(i).at(j);
            } else if (geo) {
                d = haversine_m(nodes[i].y, nodes[i].x, nodes[j].y, nodes[j].x);
            } else {
                d = euclidean(nodes[i].x, nodes[i].y, nodes[j].x, nodes[j].y);
            }
            d = apply_rounding(d, rounding);
            dist_[i * n_ + j] = d;
            time_[i * n_ + j] = time_matrix.empty() ? d / speed : time_matrix.at(i).at(j);
        }
    }
}

Instance parse_instance(const std::string& text) {
    json j = json::parse(text);
    Instance inst;
    inst.name = j.value("name", "unnamed");
    inst.num_vehicles = j.value("num_vehicles", 1);
    inst.multi_trip = j.value("multi_trip", false);
    inst.reload_time = j.value("reload_time", 0.0);
    inst.capacity = j.value("capacity", 1e18);
    inst.geo = j.value("distance", std::string("euclidean")) == "haversine";
    for (const auto& n : j.at("nodes")) {
        Node node;
        node.id = n.contains("id") ? (n["id"].is_string() ? n["id"].get<std::string>()
                                                          : n["id"].dump())
                                   : std::to_string(inst.nodes.size());
        if (n.contains("lat")) {  // geo nodes may use lat/lon names
            node.y = n["lat"].get<double>();
            node.x = n["lon"].get<double>();
        } else {
            node.x = n.value("x", 0.0);
            node.y = n.value("y", 0.0);
        }
        node.demand = n.value("demand", 0.0);
        node.ready = n.value("ready", 0.0);
        node.due = n.value("due", 1e18);
        node.service = n.value("service", 0.0);
        inst.nodes.push_back(node);
    }
    if (inst.nodes.empty()) throw std::runtime_error("instance has no nodes (need a depot)");
    inst.nodes[0].service = 0;  // depot service time is not modelled
    inst.nodes[0].demand = 0;
    std::vector<std::vector<double>> dm, tm;
    if (j.contains("distance_matrix")) dm = j["distance_matrix"].get<decltype(dm)>();
    inst.explicit_matrix = !dm.empty();
    if (j.contains("time_matrix")) tm = j["time_matrix"].get<decltype(tm)>();
    inst.build_matrices(dm, tm, j.value("rounding", std::string("none")), j.value("speed", 1.0));
    if (j.contains("time_slots")) {  // [{"start": minutes, "time_matrix": [[...]]}, ...]
        std::vector<double> starts;
        std::vector<std::vector<double>> mats;
        for (auto& sl : j["time_slots"]) {
            starts.push_back(sl.at("start").get<double>());
            std::vector<double> flat;
            flat.reserve(inst.nodes.size() * inst.nodes.size());
            for (auto& row : sl.at("time_matrix"))
                for (auto& v : row) flat.push_back(v.get<double>());
            mats.push_back(std::move(flat));
        }
        inst.set_time_slots(std::move(starts), std::move(mats));
    }
    return inst;
}

Instance load_instance(const std::string& path) {
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot open instance file: " + path);
    std::stringstream ss;
    ss << in.rdbuf();
    return parse_instance(ss.str());
}

}  // namespace vrp
