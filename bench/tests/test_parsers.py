from bench.parsers.cvrplib import parse_vrplib, read_solution_cost
from bench.parsers.solomon import parse_solomon

# A tiny instance in the Solomon format, kept inline so the test needs no data file.
MINI_SOLOMON = """\
MINI1

VEHICLE
NUMBER     CAPACITY
   3         50

CUSTOMER
CUST NO.  XCOORD.   YCOORD.    DEMAND   READY TIME  DUE DATE   SERVICE   TIME

    0      40         50          0          0       1236          0
    1      45         68         10        100        400         90
    2      45         70         30          0       1127         90
    3      42         66         10         65        146         90
    4      42         68         10        727        782         90
    5      42         65         10         15         67         90
"""


def test_solomon_parser(tmp_path):
    f = tmp_path / "mini_solomon.txt"
    f.write_text(MINI_SOLOMON)
    inst = parse_solomon(f)
    assert inst["name"] == "MINI1"
    assert inst["num_vehicles"] == 3 and inst["capacity"] == 50
    assert len(inst["nodes"]) == 6
    assert inst["nodes"][0]["id"] == "0"
    assert inst["nodes"][5] == {"id": "5", "x": 42.0, "y": 65.0, "demand": 10.0,
                                "ready": 15.0, "due": 67.0, "service": 90.0}


def test_vrplib_parser(tmp_path):
    f = tmp_path / "toy-n4-k2.vrp"
    f.write_text("NAME : toy-n4-k2\nTYPE : CVRP\nDIMENSION : 4\nEDGE_WEIGHT_TYPE : EUC_2D\n"
                 "CAPACITY : 10\nNODE_COORD_SECTION\n1 0 0\n2 3 4\n3 0 5\n4 6 8\n"
                 "DEMAND_SECTION\n1 0\n2 5\n3 5\n4 5\nDEPOT_SECTION\n1\n-1\nEOF\n")
    (tmp_path / "toy-n4-k2.sol").write_text("Route #1: 1 2\nRoute #2: 3\nCost 27\n")
    inst = parse_vrplib(f)
    assert inst["rounding"] == "round"
    assert [n["id"] for n in inst["nodes"]] == ["1", "2", "3", "4"]
    assert inst["nodes"][0]["demand"] == 0 and inst["capacity"] == 10
    assert read_solution_cost(f.with_suffix(".sol")) == 27.0


def test_amazon_stop_attributes_and_scoring():
    from datetime import datetime

    from bench.evaluate_amazon import simulate
    from bench.parsers.amazon_lastmile import build_instance, stop_attributes

    dep = datetime(2018, 7, 27, 16, 0, 0)
    nan = float("nan")
    pk = {
        "p1": {"time_window": {"start_time_utc": "2018-07-27 17:00:00", "end_time_utc": "2018-07-27 20:00:00"},
               "planned_service_time_seconds": 30.0, "dimensions": {"depth_cm": 10, "height_cm": 10, "width_cm": 10}},
        "p2": {"time_window": {"start_time_utc": nan, "end_time_utc": nan},
               "planned_service_time_seconds": 20.0, "dimensions": {"depth_cm": 1, "height_cm": 2, "width_cm": 3}},
        "p3": {"time_window": {"start_time_utc": "2018-07-27 16:00:00", "end_time_utc": "2018-07-27 19:00:00"},
               "planned_service_time_seconds": 10.0, "dimensions": {}},
    }
    svc, ready, due, vol, nw = stop_attributes(pk, dep)
    assert svc == 60.0 and vol == 1006.0 and nw == 2
    assert (ready, due) == (3600.0, 10800.0)  # intersection 17:00–19:00

    route = {"date_YYYY_MM_DD": "2018-07-27", "departure_time_utc": "16:00:00", "executor_capacity_cm3": 5000,
             "stops": {"S": {"lat": 0, "lng": 0, "type": "Station"}, "A": {"lat": 0, "lng": 0, "type": "Dropoff"},
                       "B": {"lat": 0, "lng": 0, "type": "Dropoff"}}}
    matrix = {a: {b: 100.0 for b in "SAB"} for a in "SAB"}
    inst, order = build_instance("r", route, matrix, {"A": pk, "B": {}})
    assert order == ["S", "A", "B"] and inst["capacity"] == 5000
    sim = simulate(inst, [1, 2])  # A first: arrive 100 s, wait until 3600 s, on time
    assert sim["late_stops"] == 0 and sim["travel"] == 300.0
    inst["nodes"][1]["due"] = 50.0  # now A is late by 50 s
    assert simulate(inst, [1, 2])["late_stops"] == 1
