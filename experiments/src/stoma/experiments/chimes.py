"""
CHIMES - a ring of pores struck by their own opening
----------------------------------------------------
No tempo grid: the events of the leaf are the score.
  * the pores sit on a ring, each tuned to a note of the scale
  * a pore that OPENS strikes its chime: inharmonic partials with a long decay,
    as loud as the pore is hydrated
  * while it rings its aperture is the brightness: the upper partials follow
    how open the pore is
  * every pore also hums quietly an octave below, as loud as it is open
  * CAVITATION: stressed pores tick
  * the sun circles the ring once every DAY seconds, so openings travel around it

Playing it:
  * note-on             -> waters the pore closest in pitch: it opens if it can
                           (playing nudges the biology, it never forces a note)
  * CC11 expression     -> density         * CC1 mod wheel -> coupling
"""

import numpy as np

from ..experiment import Experiment
from ..leaf import Leaf, ring
from ..music import SCALES, midi_hz

PARTIALS = np.array([1.0, 2.76, 5.40, 8.93])    # of a struck bar
DECAYS   = np.array([1.0, 0.55, 0.3, 0.18])     # fractions of DECAY
GAINS    = np.array([1.0, 0.5, 0.35, 0.2])
TWO_PI   = 2 * np.pi


class ChimesExperiment(Experiment):
    MUTATIONS = ("density", "coupling")
    CC_MAP = {"density": 11, "coupling": 1}

    DEFAULTS = dict(
        Experiment.DEFAULTS, PORES=12, KEY=62, SCALE="lydian",
        DAY=10.0, LIGHT_LO=0.4, LIGHT_HI=1.4,
        K_LIGHT=1.0, K_EVAP=0.5, CAV_RATE=60.0,
        DECAY=3.0, CHIME_AMP=0.3, DRONE_AMP=0.15, TICK_AMP=0.4,
        mut_density  = (0.5, 1.0, (3, 6)),
        mut_coupling = (0.3, 4.0, (4, 8)),
    )

    PRESETS = {
        "base": {},
        "drought": dict(K_LIGHT=1.6, K_EVAP=1.2, CAV_RATE=200.0, TICK_AMP=0.6),
    }

    def __init__(self, midi=None, **kw):
        super().__init__(midi, **kw)
        P = self.P
        self.leaf = Leaf(*ring(P.PORES), self.rules(), self.rng)
        N = self.N = self.leaf.N
        k = np.arange(N)
        self.notes = P.KEY + 12 * (k // 7) + np.array(SCALES[P.SCALE])[k % 7]
        self.freq = midi_hz(self.notes)
        self.t_arr = np.arange(P.CTRL) / P.SR
        self.amp, self.phase = np.zeros((N, len(PARTIALS))), np.zeros((N, len(PARTIALS)))
        self.bright, self.hum, self.hum_phase = np.zeros(N), np.zeros(N), np.zeros(N)
        pan = self.leaf.positions[:, 0] * np.pi / 2
        self.gains = np.stack([np.cos(pan), np.sin(pan)])
        self.ticks = np.zeros((2, P.CTRL + int(0.004 * P.SR)))
        self.struck, self.cav_flash = np.zeros(N), np.zeros(N)

    def process(self):
        P, leaf, N, CTRL, SR, t_arr = self.P, self.leaf, self.N, self.P.CTRL, self.P.SR, self.t_arr
        dt = CTRL / SR
        t = self.block * dt
        self.block += 1

        # inputs: notes and clicks water a pore, the sun circles the ring
        hits = self.midi.advance(t + dt)[0] if self.midi else []
        for note, vel in hits:
            leaf.irrigate(int(np.argmin(np.abs(self.notes - note))), 0.15 + 0.35 * vel)
        for i, _ in self.ui.take()[0]:
            leaf.irrigate(i, 0.35)
        sun = 0.5 - 0.5 * np.cos(TWO_PI * (t / P.DAY - np.arange(N) / N))
        leaf.light = P.LIGHT_LO + (P.LIGHT_HI - P.LIGHT_LO) * sun
        leaf.density, leaf.coupling = self._ctl("density"), self._ctl("coupling")
        events = leaf.step(dt)

        # a pore that opens strikes its chime
        hit = events.opened
        self.amp[hit] = GAINS * (0.4 + 0.6 * leaf.water[hit])[:, None]
        self.phase[hit] = 0.0
        self.struck[hit] = 1.0

        tau = P.DECAY * DECAYS
        w = TWO_PI * self.freq[:, None] * PARTIALS
        partials = (np.sin(self.phase[:, :, None] + w[:, :, None] * t_arr)
                    * self.amp[:, :, None] * np.exp(-t_arr / tau[:, None]))
        self.phase = (self.phase + w * dt) % TWO_PI
        self.amp *= np.exp(-dt / tau)
        bright = np.clip(leaf.aperture / 0.5, 0.0, 1.0)
        chime = partials[:, 0] + np.linspace(self.bright, bright, CTRL, axis=-1) * partials[:, 1:].sum(1)
        self.bright = bright

        w = TWO_PI * self.freq / 2
        hum = np.sin(self.hum_phase[:, None] + w[:, None] * t_arr) * np.linspace(self.hum, leaf.aperture, CTRL, axis=-1)
        self.hum_phase = (self.hum_phase + w * dt) % TWO_PI
        self.hum = leaf.aperture.copy()

        # cavitation ticks
        pend = self.ticks
        L = pend.shape[1] - CTRL
        tt = np.arange(L) / SR
        for i in events.cavitated:
            tick = (np.sin(TWO_PI * self.rng.uniform(5000, 9000) * tt) * np.exp(-tt / 0.0008)
                    * self.rng.uniform(0.3, 1.0))
            s0 = int(self.rng.integers(CTRL))
            pend[:, s0:s0+L] += tick * self.gains[:, i, None]
            self.cav_flash[i] = 1.0
        ticks = pend[:, :CTRL].copy()
        pend[:, :-CTRL] = pend[:, CTRL:]
        pend[:, -CTRL:] = 0.0

        y = np.tanh(self.gains @ (P.CHIME_AMP * chime + P.DRONE_AMP * hum) + P.TICK_AMP * ticks)

        self.view = dict(
            t=t, a=leaf.aperture.copy(), sun=sun, level=self.amp[:, 0] + 0.5 * leaf.aperture,
            struck=self.struck.copy(), cav=self.cav_flash.copy(), midi=self.notes,
            muts=dict(self.cur), ctl=dict(self.ctl_src), scope=0.9 * y[0, ::4])
        self.struck *= 0.85
        self.cav_flash *= 0.85
        return (0.9 * y.T).astype(np.float32)

    def status(self):
        v = self.view
        if v is None:
            return ""
        return (f"{v['t']:5.1f}s open={int((v['a'] > self.leaf.rules.open_at).sum()):2d}/{self.N} "
                f"ringing={int((self.amp[:, 0] > 0.05).sum()):2d} "
                f"den={self.muts['density'].value:.2f} coupling={self.muts['coupling'].value:.2f}")

    def visualizer(self):
        from .chimes_ui import ChimesVisualizer
        return ChimesVisualizer
