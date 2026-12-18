// Straight-line distances. Both are O(1).
#pragma once
#include <algorithm>
#include <cmath>

namespace vrp {

inline double euclidean(double x1, double y1, double x2, double y2) {
    return std::hypot(x1 - x2, y1 - y2);
}

// Great-circle distance in metres between two (lat, lon) points in degrees.
// Uses the haversine formula, which is numerically stable for short distances
// (important for city-scale deliveries where points are a few hundred metres apart).
inline double haversine_m(double lat1, double lon1, double lat2, double lon2) {
    constexpr double kEarthRadiusM = 6371000.0;
    constexpr double kDegToRad = 3.14159265358979323846 / 180.0;
    const double dlat = (lat2 - lat1) * kDegToRad;
    const double dlon = (lon2 - lon1) * kDegToRad;
    const double a = std::sin(dlat / 2) * std::sin(dlat / 2) +
                     std::cos(lat1 * kDegToRad) * std::cos(lat2 * kDegToRad) *
                         std::sin(dlon / 2) * std::sin(dlon / 2);
    return 2 * kEarthRadiusM * std::asin(std::sqrt(std::min(1.0, a)));
}

}  // namespace vrp
