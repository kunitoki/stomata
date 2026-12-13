import numpy as np

from stoma.leaf import Leaf, LeafRules, ring

DT = 1024 / 44100
FROZEN = dict(k_light=0.0, k_co2=0.0, k_inflow=0.0, k_decay=0.0, k_diff=0.0, k_evap=0.0)


def frozen_pore(**rules):
    """One always-active pore whose state only changes when the test sets it."""
    leaf = Leaf([[0.5, 0.5]], [[0.0]], LeafRules(**{**FROZEN, "cav_rate": 0.0, **rules}),
                theta=0.5, activity=0.0, water=0.0, co2=0.0)
    leaf.density = 1.0
    return leaf


def set_aperture(leaf, a):
    leaf.water[:] = leaf.theta + np.log(a / (1 - a)) / 10


def test_runs_on_any_network_and_repeats_for_a_seed():
    a, b = (Leaf(*ring(7), rng=3) for _ in range(2))
    for leaf in (a, b):
        leaf.coupling = 3.0
    for _ in range(500):
        ea, eb = a.step(DT), b.step(DT)
        assert all(np.array_equal(x, y) for x, y in zip(ea, eb))
        for signal in (a.aperture, a.water, a.co2, a.stress):
            assert signal.shape == (7,) and np.all((signal >= 0) & (signal <= 1))
    assert np.array_equal(a.water, b.water) and np.ptp(a.aperture) > 0


def test_co2_spreads_only_along_the_network():
    adjacency = [[0, 1, 0], [1, 0, 0], [0, 0, 0]]      # 0 - 1, pore 2 on its own
    leaf = Leaf(np.zeros((3, 2)), adjacency, LeafRules(k_inflow=0.0, cav_rate=0.0),
                theta=0.5, activity=1.0, water=0.0, co2=[1.0, 0.0, 0.0])
    leaf.step(DT)
    assert leaf.co2[1] > 1e-3 and leaf.co2[2] == 0.0


def test_open_and_close_events_do_not_chatter():
    leaf = frozen_pore()
    opened = closed = 0
    for a in (0.10, 0.25, 0.17, 0.25, 0.17, 0.25, 0.10, 0.17, 0.10):   # open_at 0.2, close_at 0.15
        set_aperture(leaf, a)
        events = leaf.step(DT)
        opened, closed = opened + len(events.opened), closed + len(events.closed)
    assert (opened, closed) == (1, 1)


def test_watering_a_closed_pore_opens_it():
    leaf = frozen_pore()
    set_aperture(leaf, 0.1)
    assert len(leaf.step(DT).opened) == 0
    leaf.irrigate(0)
    assert list(leaf.step(DT).opened) == [0] and leaf.aperture[0] > 0.5


def test_only_stressed_pores_cavitate():
    def leaf(cav_rate):
        # pore 1 is open and dry, the others are closed
        closed = [1.0, 0.0, 1.0, 1.0]
        return Leaf(*ring(4), LeafRules(**FROZEN, cav_rate=cav_rate), rng=1,
                    theta=closed, activity=closed, water=0.1, co2=0.0)

    stressed, calm = leaf(500.0), leaf(0.0)
    hits = np.concatenate([stressed.step(DT).cavitated for _ in range(50)])
    assert len(hits) > 10 and set(hits) == {1}
    assert sum(len(calm.step(DT).cavitated) for _ in range(50)) == 0
