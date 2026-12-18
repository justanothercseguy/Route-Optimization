"""Property-based tests (Hypothesis): throw random instances at the solver and
check that every answer passes BOTH validators (C++ and independent Python)."""
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from bench import vrp_io
from bench.generate import random_instance

try:
    vrp_io.find_solver()
    HAVE_SOLVER = True
except FileNotFoundError:
    HAVE_SOLVER = False

pytestmark = pytest.mark.skipif(not HAVE_SOLVER, reason="build the C++ solver first")

ALGOS = ["nn", "savings", "sweep", "cheapest", "regret3", "savings+ls", "regret3+ls+sa"]


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(n=st.integers(1, 40), seed=st.integers(0, 10_000),
       tw=st.sampled_from(["none", "loose", "medium", "tight"]),
       capacity=st.sampled_from([30.0, 60.0, 200.0]), algo=st.sampled_from(ALGOS))
def test_every_solution_is_valid(n, seed, tw, capacity, algo):
    inst = random_instance(n, seed, tw=tw, capacity=capacity)
    res = vrp_io.solve(inst, algo, time_limit=0.2, seed=seed)
    ok, errors, dist = vrp_io.validate(inst, res["routes"])
    assert ok, errors
    assert res["feasible"] is True
    assert dist == pytest.approx(res["distance"], rel=1e-9, abs=1e-6)


@settings(max_examples=25, deadline=None)
@given(n=st.integers(1, 8), seed=st.integers(0, 10_000))
def test_held_karp_matches_brute_force(n, seed):
    inst = random_instance(n, seed, tw="none", capacity=1e9, vehicles=1)
    assert vrp_io.exact_tsp(inst, "heldkarp")["length"] == pytest.approx(
        vrp_io.exact_tsp(inst, "brute")["length"], abs=1e-6)


@settings(max_examples=15, deadline=None)
@given(n=st.integers(3, 12), seed=st.integers(0, 10_000))
def test_heuristic_never_beats_optimum_and_mst_is_a_bound(n, seed):
    inst = random_instance(n, seed, tw="none", capacity=1e9, vehicles=1)
    opt = vrp_io.exact_tsp(inst)["length"]
    assert vrp_io.mst_bound(inst) <= opt + 1e-6
    res = vrp_io.solve(inst, "savings+ls", time_limit=0.5)
    assert res["distance"] >= opt - 1e-6


def test_python_validator_catches_errors():
    inst = random_instance(5, 1, tw="none", capacity=1e9)
    assert vrp_io.validate(inst, [[1, 2, 3, 4, 5]])[0]
    assert not vrp_io.validate(inst, [[1, 2, 3, 4]])[0]          # missing customer
    assert not vrp_io.validate(inst, [[1, 2, 3, 4, 5, 5]])[0]    # duplicate
    inst["capacity"] = 10
    assert not vrp_io.validate(inst, [[1, 2, 3, 4, 5]])[0]       # over capacity


def test_reoptimise_after_adding_and_cancelling_orders():
    inst = random_instance(30, 5, tw="loose", capacity=200)
    first = vrp_io.solve(inst, "savings+ls", 0.5)
    # cancel customer 30, add two new ones (appended at the end)
    smaller = dict(inst, nodes=inst["nodes"][:30])
    routes = [[c for c in r if c < 30] for r in first["routes"]]
    bigger = random_instance(32, 5, tw="loose", capacity=200)
    bigger["nodes"] = smaller["nodes"] + bigger["nodes"][31:33]
    res = vrp_io.solve(bigger, "initial+ls", 0.5, initial={"routes": routes})
    assert vrp_io.validate(bigger, res["routes"])[0]


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(n=st.integers(1, 30), seed=st.integers(0, 10_000), vehicles=st.integers(1, 4),
       tw=st.sampled_from(["none", "loose", "medium"]), multi=st.booleans(),
       algo=st.sampled_from(["nn", "regret3", "savings+ls", "savings+ls+sa"]))
def test_fleet_size_is_a_hard_limit(n, seed, vehicles, tw, multi, algo):
    """Any instance, with or without reloading: never too many vehicles, and the only
    thing the independent validator may complain about is a stop left out (and reported)."""
    inst = random_instance(n, seed, tw=tw, capacity=40.0, vehicles=vehicles)
    if multi:
        inst |= {"multi_trip": True, "reload_time": 12.0}
    res = vrp_io.solve(inst, algo, time_limit=0.1, seed=seed)
    _, errors, dist = vrp_io.validate(inst, res["routes"])
    assert len(res["routes"]) <= vehicles
    assert sorted(errors) == sorted(f"customer {c} visited 0 times" for c in res["unassigned"])
    assert dist == pytest.approx(res["distance"], rel=1e-9, abs=1e-6)
    if multi and tw == "none":
        assert res["unassigned"] == []  # unlimited day: everything is delivered
