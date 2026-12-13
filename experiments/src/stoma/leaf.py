"""
The stomata system on its own: pores on a network that react to light, water and CO2.

Light fills a pore with water and opens it, an open pore takes in CO2 and loses water, and the
CO2 closes it again. CO2 spreads to the neighbours, so openings travel across the tissue.

    leaf = Leaf(*grid(5, 5), LeafRules(k_evap=1.2), rng=11)   # pores, network, rules
    leaf.light, leaf.density, leaf.coupling = 1.0, 0.5, 2.0   # inputs, scalars or one value per pore
    leaf.irrigate(3)                                          # water one pore
    events = leaf.step(dt)                                    # opened / closed / cavitated pores
    leaf.aperture, leaf.water, leaf.co2, leaf.stress          # control signals, one value per pore
"""

from dataclasses import dataclass
from typing import NamedTuple

import numpy as np


@dataclass
class LeafRules:
    k_light: float = 1.0      # light refills the water of a pore
    k_co2: float = 5.0        # CO2 drains the water of a pore
    k_inflow: float = 2.0     # an open pore takes in CO2
    k_decay: float = 1.2      # CO2 is consumed
    k_diff: float = 1.5       # CO2 spreads along the network
    k_evap: float = 0.5       # an open pore loses water
    theta_lo: float = 0.35    # range of the water level at which a pore opens
    theta_hi: float = 0.6
    cav_rate: float = 60.0    # cavitation events per second in a fully stressed leaf
    open_at: float = 0.2      # aperture above which a pore reports "opened" ...
    close_at: float = 0.15    # ... and below which it reports "closed"


class LeafEvents(NamedTuple):
    """Pore indices. A pore can cavitate more than once in a step."""
    opened: np.ndarray
    closed: np.ndarray
    cavitated: np.ndarray


def _normalise(adjacency):
    return adjacency / np.maximum(adjacency.sum(1, keepdims=True), 1.0)


def grid(nx, ny):
    """(positions, adjacency) of an nx * ny grid, every pore coupled to its 4 neighbours."""
    xi, yi = np.repeat(np.arange(nx), ny), np.tile(np.arange(ny), nx)
    positions = np.column_stack([xi / max(nx - 1, 1), yi / max(ny - 1, 1)])
    near = np.abs(xi[:, None] - xi[None, :]) + np.abs(yi[:, None] - yi[None, :]) == 1
    return positions, _normalise(near.astype(float))


def ring(n):
    """(positions, adjacency) of n pores on a circle, every pore coupled to the next and the previous."""
    i, angle = np.arange(n), 2 * np.pi * np.arange(n) / n
    positions = 0.5 + 0.5 * np.column_stack([np.cos(angle), np.sin(angle)])
    adjacency = np.zeros((n, n))
    adjacency[i, (i + 1) % n] = adjacency[i, (i - 1) % n] = 1.0
    return positions, _normalise(adjacency)


class Leaf:
    """
    positions  (N, 2) in the unit square, only used to place the pores in space
    adjacency  (N, N), row i holds how much CO2 pore i takes from every other pore
    rng        a seed or a numpy Generator, for the pore state that is not given and for cavitation
    """

    def __init__(self, positions, adjacency, rules=None, rng=None, *,
                 theta=None, activity=None, water=None, co2=None):
        self.positions = np.asarray(positions, dtype=float)
        self.adjacency = np.asarray(adjacency, dtype=float)
        N = self.N = len(self.positions)
        if self.positions.shape != (N, 2) or self.adjacency.shape != (N, N):
            raise ValueError(f"expected (N, 2) positions and (N, N) adjacency, "
                             f"got {self.positions.shape} and {self.adjacency.shape}")
        r = self.rules = rules or LeafRules()
        self.rng = np.random.default_rng(rng)

        def pore(given, lo, hi):
            return self.rng.uniform(lo, hi, N) if given is None else np.array(np.broadcast_to(given, (N,)), float)

        self.theta    = pore(theta, r.theta_lo, r.theta_hi)   # water level at which the pore opens
        self.activity = pore(activity, 0.0, 1.0)              # density above which the pore takes part
        self.water    = pore(water, 0.05, 0.5)
        self.co2      = pore(co2, 0.0, 0.2)
        self.light, self.density, self.coupling = 1.0, 0.5, 1.0
        self.aperture = self._aperture()
        self._open = None

    def _aperture(self):
        active = 1.0 / (1.0 + np.exp(-(self.density - self.activity) * 20.0))
        return (1.0 / (1.0 + np.exp(-(self.water - self.theta) * 10.0))) * active

    @property
    def stress(self):
        """Open but dehydrated."""
        return self.aperture * (1.0 - self.water)

    def irrigate(self, i, amount=0.35):
        self.water[i] = min(1.0, self.water[i] + amount)

    def step(self, dt, substeps=4):
        """Advance the leaf by dt seconds -> LeafEvents."""
        r, p, c = self.rules, self.water, self.co2
        light = r.k_light * self.light
        h = dt / substeps
        for _ in range(substeps):
            a = self._aperture()
            c += h * (r.k_inflow*a*(1-c) - r.k_decay*c
                      + self.coupling * r.k_diff * (self.adjacency @ c - c))
            np.clip(c, 0.0, 1.0, out=c)
            p += h * (light*(1-p) - r.k_co2*c*p - r.k_evap*a)
            np.clip(p, 0.0, 1.0, out=p)
        a = self.aperture = self._aperture()

        # hysteresis, so a pore hovering at the level does not chatter; the first step only sets the state
        was = a > r.open_at if self._open is None else self._open
        opened, closed = ~was & (a > r.open_at), was & (a < r.close_at)
        self._open = (was | opened) & ~closed

        stress = self.stress
        n = self.rng.poisson(r.cav_rate * float(np.sum(stress**2)) / self.N * dt)
        cavitated = self.rng.choice(self.N, size=n, p=stress / stress.sum()) if n else np.zeros(0, int)
        return LeafEvents(np.nonzero(opened)[0], np.nonzero(closed)[0], cavitated)
