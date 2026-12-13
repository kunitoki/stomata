"""
FM - realtime melodic FM stomata
--------------------------------
The leaf drives everything:
  * every pore is a voice on a tempo grid (polyrhythmic subdivisions)
  * at each pulse it picks a NOTE from a scale, steered by its openness and
    snapped to the current chord with probability `consonance`
  * 3-op FM stack: mod2 -> mod1 -> carrier, index decays per note (pluck/bell),
    mod2 is inharmonic with depth = `edge` (clean -> metallic / gritty)
  * noise resonator tuned to the same note, FM bass, ping-pong delay
  * drive + wavefolder, both mutating
  * XYLEM CAVITATION: water-stressed pores (open but dehydrated) emit falling
    ultrasonic chirps - like real plants do - rung through combs tuned to the
    root + fifth: glassy, singing droplets

Playing it:
  * note-on             -> the two pores closest in pitch fire that note now,
                           plus a cavitation burst scaled by velocity
  * held notes          -> harmony: every pore snaps to the held pitch classes,
                           the lowest note becomes the bass / comb root
  * CC1  mod wheel      -> FM index        * CC2  breath     -> edge
  * CC74 brightness     -> FM brightness   * CC11 expression -> density
  * channel aftertouch  -> drive           * pitch bend      -> +-2 semitones
  Uncontrolled parameters keep mutating on their own.
"""

from types import SimpleNamespace

import numpy as np
from scipy.signal import butter, lfilter

from ..experiment import Experiment
from ..leaf import Leaf, grid
from ..music import SCALES, midi_hz, note_name, snap_to_chord, snap_to_pcs

FM_RATIOS   = np.array([0.5, 1.0, 1.5, 2.0, 3.0, 4.0])
TEMPO_MULTS = np.array([0.5, 1.0, 2.0])
SUBDIVS     = np.array([0.5, 1.0, 1.0, 1.5, 2.0, 2.0, 3.0, 4.0])
EDGE_RATIOS = np.array([1.414, 2.718, 3.17, 0.707, 5.19])
TWO_PI      = 2 * np.pi


class FmExperiment(Experiment):
    MUTATIONS = ("tempo", "density", "bright", "coupling", "consonance", "decay",
                 "fm_index", "fm_mix", "fm_ratio", "edge", "drive")
    CC_MAP = {"fm_index": 1, "edge": 2, "bright": 74, "density": 11, "drive": "at"}

    DEFAULTS = dict(
        Experiment.DEFAULTS, NX=5, NY=5,
        BPM=92.0, KEY=57, SCALE="aeolian", PROGRESSION=(0, 5, 2, 6),
        BARS_PER_CHORD=2, OCT_SPAN=2,
        K_LIGHT=1.0, K_CO2=5.0, K_INFLOW=2.0, K_DECAY=1.2,
        K_DIFF=1.5, K_EVAP=0.5, THETA_LO=0.35, THETA_HI=0.6,
        R_LO=0.97, R_HI=0.998, NOISE_AMP=1.0, GATE_LOW=0.05, GATE_HIGH=0.7,
        BASS_AMP=0.5, DELAY_BEATS=0.75, DELAY_FB=0.45, DELAY_MIX=0.3,
        CAV_AMP=0.5, CAV_RATE=60.0, CAV_FB=0.94,
        mut_tempo      = (0.0,  2.99, (6, 12)),   # -> index into TEMPO_MULTS
        mut_density    = (0.15, 0.7,  (3, 6)),
        mut_bright     = (0.5,  2.0,  (3, 6)),    # FM index multiplier
        mut_coupling   = (0.3,  4.0,  (3, 6)),
        mut_consonance = (0.4,  1.0,  (4, 8)),    # prob. of snapping to chord
        mut_decay      = (0.15, 0.6,  (3, 6)),
        mut_fm_index   = (0.5,  6.0,  (3, 6)),
        mut_fm_mix     = (0.3,  1.0,  (3, 6)),
        mut_fm_ratio   = (0.5,  4.0,  (4, 8)),
        mut_edge       = (0.0,  1.0,  (4, 8)),    # inharmonic mod2 + fold
        mut_drive      = (1.0,  4.0,  (4, 8)),
    )

    PRESETS = {
        "base": {},
        "melody": dict(
            SCALE="dorian", BPM=84, PROGRESSION=(0, 3, 4, 0), DELAY_MIX=0.4,
            mut_consonance=(0.8, 1.0, (4, 8)),
            mut_fm_mix=(0.7, 1.0, (3, 6)),
            mut_fm_index=(0.5, 3.0, (3, 6)),
            mut_edge=(0.0, 0.2, (4, 8)),
            mut_drive=(1.0, 1.5, (4, 8))),
        "edge": dict(
            SCALE="phrygian", BPM=128, PROGRESSION=(0, 1, 0, 6),
            K_DECAY=2.5, BASS_AMP=0.8, DELAY_FB=0.35,
            mut_coupling=(0.5, 6.0, (3, 6)),
            mut_consonance=(0.3, 0.8, (3, 6)),
            mut_decay=(0.08, 0.3, (3, 6)),
            mut_fm_index=(3.0, 8.0, (2, 4)),
            mut_edge=(0.5, 1.0, (2, 5)),
            mut_drive=(2.5, 6.0, (2, 5))),
        "ambient": dict(
            DUR=80.0, SCALE="lydian", BPM=70, PROGRESSION=(0, 1, 5, 3),
            DELAY_MIX=0.45, DELAY_FB=0.6, BASS_AMP=0.35,
            mut_tempo=(0.0, 1.99, (10, 20)),
            mut_decay=(0.4, 0.9, (8, 15)),
            mut_consonance=(0.7, 1.0, (8, 15)),
            mut_fm_index=(0.3, 3.0, (8, 15)),
            mut_edge=(0.0, 0.3, (8, 15)),
            mut_drive=(1.0, 1.8, (8, 15))),
        "dense": dict(
            NX=8, NY=8, BPM=100, OCT_SPAN=3,
            mut_density=(0.2, 0.5, (3, 6)),
            mut_fm_index=(2.0, 5.0, (3, 6)),
            mut_fm_mix=(0.5, 0.9, (3, 6)),
            mut_edge=(0.2, 0.7, (3, 6))),
        "drought": dict(
            K_LIGHT=1.6, K_EVAP=1.2, CAV_AMP=1.2, CAV_RATE=200.0, CAV_FB=0.97,
            mut_density=(0.4, 0.8, (4, 8))),
    }

    def __init__(self, midi=None, **kw):
        super().__init__(midi, **kw)
        P, rng, SR, CTRL = self.P, self.rng, self.P.SR, self.P.CTRL
        self.leaf = Leaf(*grid(P.NX, P.NY), self.rules(), rng)
        N = self.N = self.leaf.N
        self.xs, self.ys = self.leaf.positions.T
        self.pxy = np.array([0.5, 0.5])
        self.scale = np.array(SCALES[P.SCALE])
        self.beat_hz = P.BPM / 60.0
        self.t_arr = np.arange(CTRL) / SR

        # per-pore voices
        xi, yi = np.divmod(np.arange(N), P.NY)
        self.char   = rng.uniform(0, 1, N)
        self.home   = (xi * 2) % 9 + 7 * (yi % P.OCT_SPAN) - 7
        self.home_midi = self.deg_to_midi(self.home)
        self.subdiv = rng.choice(SUBDIVS, N)
        self.ph     = rng.choice([0.0, 0.25, 0.5, 0.75], N)
        self.cents  = rng.uniform(-6, 6, N)
        self.edge_r = rng.choice(EDGE_RATIOS, N)
        self.note_f = midi_hz(self.home_midi)
        self.vel    = np.zeros(N)
        self.boost  = np.zeros(N)
        self.car_phase, self.mod_phase, self.mod2_phase = np.zeros(N), np.zeros(N), np.zeros(N)
        self.zi     = np.zeros((N, 2))
        self.gL, self.gR = np.zeros(N), np.zeros(N)

        # bass
        self.b_ph, self.b_f, self.b_vel, self.b_car, self.b_mod = 0.0, midi_hz(P.KEY - 24), 0.0, 0.0, 0.0

        # streaming fx state
        self.cav_pend  = np.zeros((2, CTRL + int(0.05 * SR)))
        self.cav_flash = np.zeros(N)
        self.combs, self.comb_root = [], None
        self.D = max(int(P.DELAY_BEATS / self.beat_hz * SR), CTRL)
        self.ring, self.wp = np.zeros((2, self.D)), 0
        self.b_w,  self.a_w  = butter(2, 3500 / (SR/2), "low")
        self.b_lp, self.a_lp = butter(2, 9000 / (SR/2), "low")
        self.b_hp, self.a_hp = butter(2, 35 / (SR/2), "high")
        self.zi_w, self.zi_lp, self.zi_hp = np.zeros((2, 2)), np.zeros((2, 2)), np.zeros((2, 2))
        self.ms = {}
        self.prev_drive = self.prev_edge = None

    def deg_to_midi(self, k):
        return self.P.KEY + 12 * (k // 7) + self.scale[k % 7]

    def _agc(self, key, x, target):
        """Gated AGC: fast attack, slow release, frozen during near-silence."""
        ms, prev = float(np.mean(x * x)), self.ms.get(key, 0.0)
        if prev < 1e-12:
            self.ms[key] = ms
        elif ms > prev:
            self.ms[key] = 0.7 * prev + 0.3 * ms
        elif ms > 0.05 * prev:
            self.ms[key] = 0.99 * prev + 0.01 * ms
        return target / max(np.sqrt(self.ms[key]), 1e-6)

    def process(self):
        P, leaf = self.P, self.leaf
        b = self._begin_block()
        events = self._step_leaf(b)
        amp, env, f_samp = self._schedule_notes(b)
        vox = self._voices(b, amp, env, f_samp)
        bass = self._bass(b)
        cav = self._cavitation(b, events)
        y = self._master(b, vox, bass, cav)

        self.ph[:] = (self.ph + b.rates * P.CTRL / P.SR) % 1.0
        self.cav_flash *= 0.85
        self.view = dict(
            t=b.t, a=leaf.aperture.copy(), c=leaf.co2.copy(), level=amp.max(1), cav=self.cav_flash.copy(),
            midi=69 + 12 * np.log2(self.note_f * b.bend / 440.0), px=self.pxy[0], py=self.pxy[1],
            muts=dict(self.cur), ctl=dict(self.ctl_src), root=b.root, chord=b.chord,
            tempo=b.tempo_mult, held=b.held, fm_ratio=b.fm_ratio, coupling=b.coupling,
            scope=0.9 * y[0, ::4])
        return (0.9 * y.T).astype(np.float32)

    def _begin_block(self):
        """Time, MIDI, mouse, parameter values and harmony of this block."""
        P, CTRL, SR = self.P, self.P.CTRL, self.P.SR
        t = self.block * CTRL / SR
        self.block += 1
        hits, held, bendv = self.midi.advance(t + CTRL / SR) if self.midi else ([], np.zeros(0), 0.0)
        touches, bursts = self.ui.take()
        b = SimpleNamespace(
            t=t, hits=hits, held=held, bend=2.0 ** (2.0 * bendv / 12.0), touches=touches, bursts=bursts,
            tempo_mult = TEMPO_MULTS[int(self._ctl("tempo"))],
            density    = self._ctl("density"),
            bright     = self._ctl("bright"),
            coupling   = self._ctl("coupling"),
            consonance = self._ctl("consonance"),
            decay_r    = self._ctl("decay"),
            fm_index   = self._ctl("fm_index"),
            fm_mix     = self._ctl("fm_mix"),
            fm_ratio   = FM_RATIOS[np.argmin(np.abs(FM_RATIOS - self._ctl("fm_ratio")))],
            edge       = self._ctl("edge"),
            drive      = self._ctl("drive"))
        b.chord = P.PROGRESSION[int(t * self.beat_hz / (4 * P.BARS_PER_CHORD)) % len(P.PROGRESSION)]
        if held.size:
            b.root = int(held[0])
            while b.root > P.KEY - 12:
                b.root -= 12
        else:
            b.root = int(self.deg_to_midi(b.chord)) - 24
        return b

    def _step_leaf(self, b):
        """Feed the leaf its inputs and advance it - a touch waters the pore, pushing it open."""
        leaf = self.leaf
        for i, _ in b.touches:
            leaf.irrigate(i, 0.35)
        leaf.light = 0.9 + 0.1*np.sin(TWO_PI*0.05*b.t)
        leaf.density, leaf.coupling = b.density, b.coupling
        return leaf.step(self.P.CTRL / self.P.SR)

    def _schedule_notes(self, b):
        """Tempo grid: which pores start a note in this block, at which pitch and velocity."""
        P, rng, N, CTRL, SR = self.P, self.rng, self.N, self.P.CTRL, self.P.SR
        a, chord, held = self.leaf.aperture, b.chord, b.held

        # live notes: the pores closest in pitch fire right now
        forced = {}
        for note, v in b.hits:
            order = np.argsort(np.abs(self.home_midi - note) + rng.random(N) * 0.5)
            for i in order[:2]:
                forced[int(i)] = (note, v)
                self.ph[i] = 1.0 - 1e-6
                self.boost[i] = 1.0
        touched = dict(b.touches)
        for i in touched:
            self.ph[i] = 1.0 - 1e-6
            self.boost[i] = 1.0
        self.boost *= 0.96

        rates  = b.rates = self.beat_hz * b.tempo_mult * self.subdiv
        phases = self.ph[:, None] + rates[:, None] * self.t_arr[None, :]
        new_mask = phases >= 1.0
        onset = np.nonzero(self.ph + rates * CTRL / SR >= 1.0)[0]
        f_next, v_next = self.note_f.copy(), self.vel.copy()
        if onset.size:
            k = (self.home[onset] + chord + np.rint((1 - a[onset]) * 3).astype(int)
                 + rng.choice([-1, 0, 0, 1], onset.size))
            snap = rng.random(onset.size) < b.consonance
            k[snap] = snap_to_chord(k[snap], chord)
            notes = self.deg_to_midi(k).astype(float)
            if held.size:
                notes = snap_to_pcs(notes, held % 12)
            f_next[onset] = midi_hz(notes) * 2.0 ** (self.cents[onset] / 1200.0)
            play = rng.random(onset.size) < (0.3 + 0.65 * a[onset])
            v_next[onset] = np.where(play, rng.uniform(0.6, 1.0, onset.size), 0.0)
        for i, v in touched.items():
            v_next[i] = 0.5 + 0.5 * v
        for i, (note, v) in forced.items():
            f_next[i], v_next[i] = midi_hz(note), 0.5 + 0.5 * v
        f_samp = np.where(new_mask, f_next[:, None], self.note_f[:, None]) * b.bend
        v_samp = np.where(new_mask, v_next[:, None], self.vel[:, None])
        self.note_f, self.vel = f_next, v_next

        frac = phases - np.floor(phases)
        env  = (np.exp(-frac / b.decay_r)
                * (1 - np.exp(-frac / (0.004 * rates[:, None]))))
        gate = np.maximum(P.GATE_LOW + (P.GATE_HIGH - P.GATE_LOW) * a**1.4, P.GATE_HIGH * self.boost)
        return env * v_samp * gate[:, None], env, f_samp

    def _voices(self, b, amp, env, f_samp):
        """Per pore: 3-op FM and a noise resonator on the same note, mixed at the listening point."""
        P, N, CTRL, SR = self.P, self.N, self.P.CTRL, self.P.SR

        # 3-op FM: mod2 -> mod1 -> carrier
        inc     = TWO_PI * f_samp / SR
        car_ph  = self.car_phase[:, None]  + np.cumsum(inc, 1)
        mod_ph  = self.mod_phase[:, None]  + np.cumsum(inc * b.fm_ratio, 1)
        mod2_ph = self.mod2_phase[:, None] + np.cumsum(inc * self.edge_r[:, None], 1)
        m1      = np.sin(mod_ph + b.edge * 3.0 * np.sin(mod2_ph))
        idx_env = b.fm_index * b.bright * (0.2 + 0.8 * env)
        fm_sig  = np.sin(car_ph + idx_env * m1) * amp
        self.car_phase  = car_ph[:, -1] % TWO_PI
        self.mod_phase  = mod_ph[:, -1] % TWO_PI
        self.mod2_phase = mod2_ph[:, -1] % TWO_PI

        # noise -> resonator tuned to the same note
        r  = np.clip(P.R_LO + (P.R_HI - P.R_LO) * self.char * b.consonance, 0.85, 0.999)
        w  = TWO_PI * np.minimum(self.note_f * b.bend, 0.45 * SR) / SR
        a1, a2 = -2*r*np.cos(w), r*r
        norm = np.sqrt(2 * (1 - r)) * 2 * np.maximum(np.sin(w), 0.02)
        exc  = self.rng.standard_normal((N, CTRL)) * amp * (P.NOISE_AMP * norm)[:, None]

        # pickup
        target = self.ui.pickup or (0.5 + 0.35*np.sin(TWO_PI*0.03*b.t),
                                    0.5 + 0.35*np.sin(TWO_PI*0.021*b.t + 1.3))
        self.pxy += 0.25 * (np.asarray(target) - self.pxy)
        px, py = self.pxy
        prox = np.exp(-((self.xs-px)**2 + (self.ys-py)**2) / 0.12)
        pan  = np.clip(0.5 + 1.5*(self.xs-px), 0.0, 1.0)
        self.gL += 0.15 * (prox*(1-pan)*2.0 - self.gL)
        self.gR += 0.15 * (prox*pan*2.0     - self.gR)

        vox = np.zeros((2, CTRL))
        for i in range(N):
            y_i, self.zi[i] = lfilter([1.0], [1.0, a1[i], a2[i]], exc[i], zi=self.zi[i])
            mixed = (1.0 - b.fm_mix) * y_i + b.fm_mix * fm_sig[i]
            vox[0] += mixed * self.gL[i]
            vox[1] += mixed * self.gR[i]
        return vox

    def _bass(self, b):
        """FM bass: roots / fifths on half notes."""
        rng, CTRL, SR, chord, edge = self.rng, self.P.CTRL, self.P.SR, b.chord, b.edge
        b_rate = self.beat_hz * b.tempo_mult * 0.5
        bph    = self.b_ph + b_rate * self.t_arr
        bf_next, bv_next = self.b_f, self.b_vel
        if self.b_ph + b_rate * CTRL / SR >= 1.0:
            fifth = rng.random() < 0.25
            if b.held.size:
                bf_next = midi_hz(b.root + (7 if fifth else 0))
            else:
                bf_next = midi_hz(self.deg_to_midi(chord + (4 if fifth else 0)) - 24)
            bv_next = 0.6 + 0.4 * float(np.mean(self.leaf.aperture))
        bf = np.where(bph >= 1.0, bf_next, self.b_f) * b.bend
        bv = np.where(bph >= 1.0, bv_next, self.b_vel)
        self.b_f, self.b_vel = bf_next, bv_next
        bfrac = bph - np.floor(bph)
        benv  = np.exp(-bfrac / 0.35) * (1 - np.exp(-bfrac / (0.005 * b_rate)))
        binc  = TWO_PI * bf / SR
        bc    = self.b_car + np.cumsum(binc)
        bm    = self.b_mod + np.cumsum(binc * (0.5 if edge > 0.6 else 1.0))
        bass  = np.sin(bc + (1.0 + 4.0*edge) * benv * np.sin(bm)) * benv * bv
        self.b_car, self.b_mod = bc[-1] % TWO_PI, bm[-1] % TWO_PI
        self.b_ph = (self.b_ph + b_rate * CTRL / SR) % 1.0
        return bass

    def _cavitation(self, b, events):
        """Xylem cavitation: stressed pores click, rung through combs tuned to the root + fifth."""
        P, rng, N, CTRL, SR = self.P, self.rng, self.N, self.P.CTRL, self.P.SR
        # the leaf's own events, plus a burst per MIDI note-on (scaled by velocity) and per shift-click
        stress = self.leaf.stress
        n_hit = sum(int(v * 10) for _, v in b.hits)
        w_hit = stress / stress.sum() if stress.sum() > 1e-9 else None
        pend = self.cav_pend
        for i in [*events.cavitated, *rng.choice(N, size=n_hit, p=w_hit), *(i for i in b.bursts for _ in range(6))]:
            L  = int(rng.uniform(0.006, 0.04) * SR)
            tt = np.arange(L) / SR
            f  = rng.uniform(3000, 9000) * rng.uniform(0.05, 0.2) ** (tt / tt[-1])
            ev = np.sin(TWO_PI * np.cumsum(f) / SR) * np.exp(-3 * tt / tt[-1]) * rng.uniform(0.3, 1.0)
            s0 = int(rng.integers(CTRL))
            pend[0, s0:s0+L] += ev * (1 - self.xs[i])
            pend[1, s0:s0+L] += ev * self.xs[i]
            self.cav_flash[i] = 1.0
        cav = pend[:, :CTRL].copy()
        pend[:, :-CTRL] = pend[:, CTRL:]
        pend[:, -CTRL:] = 0.0

        # combs retune to the root; old ones keep ringing out
        root = b.root
        if root + 24 != self.comb_root:
            for cb in self.combs:
                cb["live"] = False
            for m in (root + 24, root + 31):
                D = max(int(round(SR / midi_hz(m))), 2)
                den = np.zeros(D + 1)
                den[0], den[D] = 1.0, -P.CAV_FB
                self.combs.append(dict(den=den, zi=np.zeros((2, D)), live=True,
                                       left=int(1.5 * SR / CTRL)))
            self.comb_root = root + 24
        cav_wet = 0.2 * cav
        for cb in self.combs:
            y, cb["zi"] = lfilter([1.0], cb["den"], cav if cb["live"] else np.zeros_like(cav),
                                  axis=-1, zi=cb["zi"])
            cav_wet += y
            cb["left"] -= 0 if cb["live"] else 1
        self.combs = [cb for cb in self.combs if cb["live"] or cb["left"] > 0]
        return cav_wet

    def _master(self, b, vox, bass, cav_wet):
        """Level the three sources, ping-pong delay, filters, drive + wavefold."""
        P, CTRL, drive, edge = self.P, self.P.CTRL, b.drive, b.edge
        vox  = vox * self._agc("vox", vox, 0.25)
        cav_wet *= self._agc("cav", cav_wet, 0.25 * P.CAV_AMP)
        bass *= self._agc("bass", bass, 0.25 * P.BASS_AMP)

        idx = (self.wp + np.arange(CTRL)) % self.D
        rL, rR = self.ring[0, idx], self.ring[1, idx]
        wL = 0.5 * (vox[0] + vox[1]) + P.DELAY_FB * rR
        wR = P.DELAY_FB * rL
        self.ring[0, idx], self.ring[1, idx] = wL, wR
        self.wp = (self.wp + CTRL) % self.D
        delay, self.zi_w = lfilter(self.b_w, self.a_w, np.stack([wL, wR]), axis=-1, zi=self.zi_w)

        mix = vox + cav_wet + bass[None, :] + P.DELAY_MIX * delay
        mix, self.zi_hp = lfilter(self.b_hp, self.a_hp, mix, axis=-1, zi=self.zi_hp)
        mix, self.zi_lp = lfilter(self.b_lp, self.a_lp, mix, axis=-1, zi=self.zi_lp)

        # drive + wavefold, ramped across the block
        drv = np.linspace(self.prev_drive or drive, drive, CTRL)
        edg = np.linspace(self.prev_edge or edge, edge, CTRL)
        self.prev_drive, self.prev_edge = drive, edge
        y = np.clip(np.tanh(drv * mix) / np.tanh(drv), -1.0, 1.0)
        return (1 - 0.4*edg) * y + 0.4*edg * np.sin(0.5*np.pi * drv * y)

    def status(self):
        v = self.view
        if v is None:
            return ""
        m = {k: self.muts[k].value for k in self.MUTATIONS}
        return (f"{v['t']:5.1f}s root={note_name(v['root'])} x{v['tempo']:.1f} "
                f"den={m['density']:.2f} cons={m['consonance']:.2f} "
                f"FM(idx={m['fm_index']:.2f} mix={m['fm_mix']:.2f} ratio={v['fm_ratio']:.1f}) "
                f"edge={m['edge']:.2f} drv={m['drive']:.2f} open={int((v['a'] > 0.5).sum()):2d}/{self.N}")

    def visualizer(self):
        from .fm_ui import FmVisualizer
        return FmVisualizer
