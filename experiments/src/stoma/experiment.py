"""
What every experiment shares: parameters with presets, parameters that drift by themselves and
can be taken over by MIDI or by the mouse, and the block-based interface the hosts in `audio` run.

A new experiment subclasses Experiment, builds `self.leaf`, implements process() and is added to
EXPERIMENTS in `stoma.experiments`.
"""

import threading
from dataclasses import fields
from types import SimpleNamespace

import numpy as np

from .leaf import LeafRules


class Mutation:
    def __init__(self, rng, lo, hi, timer_range, SR, CTRL, smooth=0.01):
        self.lo, self.hi         = lo, hi
        self.timer_range         = timer_range
        self.SR, self.CTRL       = SR, CTRL
        self.value  = rng.uniform(lo + 0.2*(hi-lo), hi - 0.2*(hi-lo))
        self.target = self.value
        self.smooth = smooth
        self.timer  = int(rng.uniform(*timer_range) * SR / CTRL)
        self.rng    = rng

    def step(self):
        self.timer -= 1
        if self.timer <= 0:
            self.target = self.rng.uniform(self.lo, self.hi)
            self.timer  = int(self.rng.uniform(*self.timer_range) * self.SR / self.CTRL)
        self.value += (self.target - self.value) * self.smooth
        self.value += self.rng.standard_normal() * 0.001 * (self.hi - self.lo)
        self.value  = float(np.clip(self.value, self.lo, self.hi))
        return self.value


class UiControl:
    """Mouse input, written by the UI thread and consumed by the audio thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.touches, self.bursts = [], []
        self.pins = {}          # mutation name -> 0..1, overrides MIDI and mutation
        self.pickup = None      # (x, y) in leaf coordinates, None = auto drift

    def touch(self, i, vel):
        with self.lock:
            self.touches.append((i, vel))

    def burst(self, i):
        with self.lock:
            self.bursts.append(i)

    def take(self):
        with self.lock:
            out = self.touches, self.bursts
            self.touches, self.bursts = [], []
            return out


class Experiment:
    """Block-based streaming instrument: process() returns CTRL stereo samples."""

    # parameters, overridden by a preset or by keyword; "mut_<name>" = (lo, hi, (scene_min_s, scene_max_s))
    DEFAULTS = dict(SR=44100, CTRL=1024, SEED=11, DUR=48.0)   # DUR: length of an offline render
    PRESETS = {"base": {}}
    MUTATIONS = ()      # names of the drifting parameters
    CC_MAP = {}         # mutation name -> MIDI CC number, or "at" for channel aftertouch

    def __init__(self, midi=None, **kw):
        unknown = set(kw) - set(self.DEFAULTS)
        if unknown:
            raise TypeError(f"unknown parameters: {sorted(unknown)}")
        P = self.P = SimpleNamespace(**{**self.DEFAULTS, **kw})
        self.rng = np.random.default_rng(P.SEED)
        self.midi = midi
        self.ui = UiControl()
        self.block = 0
        self.muts = {n: Mutation(self.rng, *getattr(P, "mut_" + n), SR=P.SR, CTRL=P.CTRL) for n in self.MUTATIONS}
        self.cur, self.ctl_src = {}, {}
        self.view = None        # snapshot of the last block, read by the visualizer

    def rules(self):
        """LeafRules from the parameters named like its fields in upper case (K_EVAP -> k_evap)."""
        P = vars(self.P)
        return LeafRules(**{f.name: P[f.name.upper()] for f in fields(LeafRules) if f.name.upper() in P})

    def _ctl(self, name):
        """Next value of a drifting parameter, unless a pinned slider or a MIDI controller holds it."""
        m = self.muts[name]
        v = m.step()
        u, src = self.ui.pins.get(name), "ui"
        if u is None and self.midi:
            u, src = self.midi.cc.get(self.CC_MAP.get(name)), "midi"
        self.ctl_src[name] = src if u is not None else None
        if u is not None:
            v = m.lo + u * (m.hi - m.lo)
        self.cur[name] = (v - m.lo) / (m.hi - m.lo)
        return v

    def process(self):
        """Advance by one block -> (CTRL, 2) float32 samples in -1..1."""
        raise NotImplementedError

    def status(self):
        """One line describing the last block."""
        return ""

    def visualizer(self):
        """The stoma.ui.Visualizer subclass showing this experiment, None if it has no live view."""
        return None
