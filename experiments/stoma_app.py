# /// script
# requires-python = ">=3.11,<3.14"
# dependencies = ["numpy", "scipy", "mido", "python-rtmidi", "yup-audio"]
# ///
"""
STOMA v5 - realtime melodic FM stomata
--------------------------------------
The stomatal ODE drives everything:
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

Usage (uv resolves the dependencies from the header above):
  uv run test.py live                         autonomous, with visualizer
  uv run test.py live --midi-in               play it from the first MIDI input
  uv run test.py live --midi-in "Keystep" --preset edge
  uv run test.py live --midi-file take.mid    replay a performance in realtime
  uv run test.py ports                        list MIDI inputs and audio outputs
  uv run test.py render                       offline WAV presets

Playing it:
  * note-on             -> the two pores closest in pitch fire that note now,
                           plus a cavitation burst scaled by velocity
  * held notes          -> harmony: every pore snaps to the held pitch classes,
                           the lowest note becomes the bass / comb root
  * CC1  mod wheel      -> FM index        * CC2  breath     -> edge
  * CC74 brightness     -> FM brightness   * CC11 expression -> density
  * channel aftertouch  -> drive           * pitch bend      -> +-2 semitones
  Uncontrolled parameters keep mutating on their own.

Mouse (in the live window):
  * left click / drag   -> touch or strum pores: each fires its next note now
                           and gets watered (pushed open, spreading via CO2)
  * shift + left click  -> cavitation burst at that pore
  * right drag          -> move the listener (stereo pickup), release = drift
  * sliders             -> drag to pin a mutation, right-click to release, R = all

Visualizer: each pore is a stoma - guard cells with a slit opening with its
aperture, colored by the pitch class it plays and glowing with its loudness.
The tissue shade is CO2, veins brighten with coupling, white rings are
cavitation clicks, the crosshair is the listener. Slider colors: green =
mutating, orange = MIDI, cyan = pinned by mouse.
"""

import argparse
import colorsys
import threading
import time
from types import SimpleNamespace

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, lfilter


SCALES = {
    "aeolian":  [0, 2, 3, 5, 7, 8, 10],
    "dorian":   [0, 2, 3, 5, 7, 9, 10],
    "phrygian": [0, 1, 3, 5, 7, 8, 10],
    "lydian":   [0, 2, 4, 6, 7, 9, 11],
}
NOTE_NAMES  = "C C# D D# E F F# G G# A A# B".split()
FM_RATIOS   = np.array([0.5, 1.0, 1.5, 2.0, 3.0, 4.0])
TEMPO_MULTS = np.array([0.5, 1.0, 2.0])
SUBDIVS     = np.array([0.5, 1.0, 1.0, 1.5, 2.0, 2.0, 3.0, 4.0])
EDGE_RATIOS = np.array([1.414, 2.718, 3.17, 0.707, 5.19])
MUTATIONS   = ("tempo", "density", "bright", "coupling", "consonance", "decay",
               "fm_index", "fm_mix", "fm_ratio", "edge", "drive")

DEFAULTS = dict(
    SR=44100, NX=5, NY=5, CTRL=1024, SEED=11,
    BPM=92.0, KEY=57, SCALE="aeolian", PROGRESSION=(0, 5, 2, 6),
    BARS_PER_CHORD=2, OCT_SPAN=2,
    K_LIGHT=1.0, K_CO2=5.0, K_INFLOW=2.0, K_DECAY=1.2,
    K_DIFF=1.5, K_EVAP=0.5, THETA_LO=0.35, THETA_HI=0.6,
    R_LO=0.97, R_HI=0.998, NOISE_AMP=1.0, GATE_LOW=0.05, GATE_HIGH=0.7,
    BASS_AMP=0.5, DELAY_BEATS=0.75, DELAY_FB=0.45, DELAY_MIX=0.3,
    CAV_AMP=0.5, CAV_RATE=60.0, CAV_FB=0.94,
    # mutations: (lo, hi, (scene_min_s, scene_max_s))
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


def midi_hz(m):
    return 440.0 * 2.0 ** ((np.asarray(m, dtype=float) - 69.0) / 12.0)


def note_name(m):
    m = int(round(m))
    return f"{NOTE_NAMES[m % 12]}{m // 12 - 1}"


def snap_to_chord(k, chord):
    tones = {(chord + o) % 7 for o in (0, 2, 4)}
    out = k.copy()
    for j, kk in enumerate(k):
        for off in (0, -1, 1, -2, 2):
            if (kk + off) % 7 in tones:
                out[j] = kk + off
                break
    return out


def snap_to_pcs(m, pcs):
    d = (pcs[None, :] - m[:, None] + 6) % 12 - 6
    return m + d[np.arange(len(m)), np.argmin(np.abs(d), 1)]


# --------------------------------------------------------------------------- MIDI

class MidiControl:
    """Replays a MIDI file as a performance: held notes, CCs, aftertouch, bend."""
    CC_MAP = {"fm_index": 1, "edge": 2, "bright": 74, "density": 11, "drive": "at"}

    def __init__(self, path):
        import mido
        self.events, now = [], 0.0
        for msg in mido.MidiFile(path):
            now += msg.time
            if not msg.is_meta:
                self.events.append((now, msg))
        self.i, self.held, self.cc, self.bend = 0, {}, {}, 0.0

    def _handle(self, m, hits):
        if m.type == "note_on" and m.velocity > 0:
            self.held[m.note] = m.velocity
            hits.append((m.note, m.velocity / 127))
        elif m.type in ("note_on", "note_off"):
            self.held.pop(m.note, None)
        elif m.type == "control_change":
            self.cc[m.control] = m.value / 127
        elif m.type == "aftertouch":
            self.cc["at"] = m.value / 127
        elif m.type == "pitchwheel":
            self.bend = m.pitch / 8192

    def advance(self, t):
        """Consume events up to time t -> (note-on hits, held notes, bend)."""
        hits = []
        while self.i < len(self.events) and self.events[self.i][0] <= t:
            self._handle(self.events[self.i][1], hits)
            self.i += 1
        return hits, np.array(sorted(self.held), dtype=float), self.bend

    def cc_value(self, name):
        key = self.CC_MAP.get(name)
        return self.cc.get(key) if key is not None else None


class LiveMidi(MidiControl):
    """Same interface as MidiControl, fed by a live MIDI input port."""

    def __init__(self, port=None):
        import mido
        names = mido.get_input_names()
        if not names:
            raise SystemExit("no MIDI inputs found")
        matches = [n for n in names if port and port.lower() in n.lower()]
        name = matches[0] if matches else names[0]
        self.held, self.cc, self.bend, self._hits = {}, {}, 0.0, []
        self.lock = threading.Lock()
        self.port = mido.open_input(name, callback=self._on)
        print(f"MIDI in: {name}")

    def _on(self, m):
        with self.lock:
            self._handle(m, self._hits)

    def advance(self, t):
        with self.lock:
            hits, self._hits = self._hits, []
            return hits, np.array(sorted(self.held), dtype=float), self.bend


def make_demo_midi(path, bpm=88):
    """Am F C G chords, mod-wheel swells, breath rising, a few accents."""
    import mido
    tpb = 480
    mid = mido.MidiFile(ticks_per_beat=tpb)
    tr = mido.MidiTrack()
    mid.tracks.append(tr)
    tr.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm)))
    chords = [(45, 57, 60, 64), (41, 57, 60, 65), (48, 55, 60, 64), (43, 55, 59, 62)] * 3
    events = []
    for ci, ch in enumerate(chords):
        t0 = ci * 8 * tpb
        for n in ch:
            events.append((t0, mido.Message("note_on", note=n, velocity=70)))
            events.append((t0 + 8 * tpb - 10, mido.Message("note_off", note=n)))
        for step in range(16):
            tt = t0 + step * tpb // 2
            phase = (ci * 16 + step) / (16 * len(chords))
            events.append((tt, mido.Message("control_change", control=1,
                                            value=int(63 + 63 * np.sin(step / 16 * 2 * np.pi)))))
            events.append((tt, mido.Message("control_change", control=2,
                                            value=int(127 * phase))))
        if ci % 2:
            events.append((t0 + 6 * tpb, mido.Message("note_on", note=81, velocity=120)))
            events.append((t0 + 7 * tpb, mido.Message("note_off", note=81)))
    events.sort(key=lambda e: e[0])
    last = 0
    for tick, msg in events:
        tr.append(msg.copy(time=tick - last))
        last = tick
    mid.save(path)


# --------------------------------------------------------------------------- engine

class UiControl:
    """Mouse input, written by the UI thread and consumed by the audio thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.touches, self.bursts = [], []
        self.pins = {}          # mutation name -> 0..1, overrides MIDI and mutation
        self.pickup = None      # (x, y) in grid coordinates, None = auto drift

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


class StomaEngine:
    """Block-based streaming synth: process() returns CTRL stereo samples."""

    def __init__(self, midi=None, **kw):
        unknown = set(kw) - set(DEFAULTS)
        if unknown:
            raise TypeError(f"unknown parameters: {sorted(unknown)}")
        P = self.P = SimpleNamespace(**{**DEFAULTS, **kw})
        rng = self.rng = np.random.default_rng(P.SEED)
        N = self.N = P.NX * P.NY
        SR, CTRL = P.SR, P.CTRL
        self.midi = midi
        self.ui = UiControl()
        self.pxy = np.array([0.5, 0.5])
        self.scale = np.array(SCALES[P.SCALE])
        self.beat_hz = P.BPM / 60.0
        self.block = 0
        self.t_arr = np.arange(CTRL) / SR

        # grid
        xi = np.repeat(np.arange(P.NX), P.NY)
        yi = np.tile(np.arange(P.NY), P.NX)
        self.xs, self.ys = xi / max(P.NX - 1, 1), yi / max(P.NY - 1, 1)
        self.A_nb = np.zeros((N, N))
        for i in range(N):
            nb = [j for j in range(N) if abs(xi[i]-xi[j]) + abs(yi[i]-yi[j]) == 1]
            self.A_nb[i, nb] = 1.0 / len(nb)

        # per-pore state
        self.theta  = rng.uniform(P.THETA_LO, P.THETA_HI, N)
        self.char   = rng.uniform(0, 1, N)
        self.d_thr  = rng.uniform(0, 1, N)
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
        self.p      = rng.uniform(0.05, 0.5, N)
        self.c      = rng.uniform(0.0, 0.2, N)
        self.zi     = np.zeros((N, 2))
        self.gL, self.gR = np.zeros(N), np.zeros(N)

        # bass
        self.b_ph, self.b_f, self.b_vel, self.b_car, self.b_mod = 0.0, midi_hz(P.KEY - 24), 0.0, 0.0, 0.0

        self.muts = {n: Mutation(rng, *getattr(P, "mut_" + n), SR=SR, CTRL=CTRL) for n in MUTATIONS}
        self.cur, self.ctl_src = {}, {}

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
        self.view = None

    def deg_to_midi(self, k):
        return self.P.KEY + 12 * (k // 7) + self.scale[k % 7]

    def _ctl(self, name):
        m = self.muts[name]
        v = m.step()
        u, src = self.ui.pins.get(name), "ui"
        if u is None and self.midi:
            u, src = self.midi.cc_value(name), "midi"
        self.ctl_src[name] = src if u is not None else None
        if u is not None:
            v = m.lo + u * (m.hi - m.lo)
        self.cur[name] = (v - m.lo) / (m.hi - m.lo)
        return v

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
        P, rng, N, CTRL, SR = self.P, self.rng, self.N, self.P.CTRL, self.P.SR
        two_pi, t_arr = 2 * np.pi, self.t_arr
        t = self.block * CTRL / SR
        self.block += 1

        hits, held, bendv = self.midi.advance(t + CTRL / SR) if self.midi else ([], np.zeros(0), 0.0)
        bend = 2.0 ** (2.0 * bendv / 12.0)
        touches, bursts = self.ui.take()

        tempo_mult = TEMPO_MULTS[int(self._ctl("tempo"))]
        density    = self._ctl("density")
        bright     = self._ctl("bright")
        coupling   = self._ctl("coupling")
        consonance = self._ctl("consonance")
        decay_r    = self._ctl("decay")
        fm_index   = self._ctl("fm_index")
        fm_mix     = self._ctl("fm_mix")
        fm_ratio   = FM_RATIOS[np.argmin(np.abs(FM_RATIOS - self._ctl("fm_ratio")))]
        edge       = self._ctl("edge")
        drive      = self._ctl("drive")
        chord = P.PROGRESSION[int(t * self.beat_hz / (4 * P.BARS_PER_CHORD)) % len(P.PROGRESSION)]
        if held.size:
            root = int(held[0])
            while root > P.KEY - 12:
                root -= 12
        else:
            root = int(self.deg_to_midi(chord)) - 24

        # stomatal ODE - a touch waters the pore, pushing it open
        p, c = self.p, self.c
        for i, _ in touches:
            p[i] = min(1.0, p[i] + 0.35)
        active = 1.0 / (1.0 + np.exp(-(density - self.d_thr) * 20.0))
        n_sub = 4
        dt_sub = CTRL / SR / n_sub
        for _ in range(n_sub):
            a = (1.0/(1.0+np.exp(-(p-self.theta)*10.0))) * active
            c += dt_sub * (P.K_INFLOW*a*(1-c) - P.K_DECAY*c
                           + coupling * P.K_DIFF * (self.A_nb @ c - c))
            np.clip(c, 0.0, 1.0, out=c)
            light = P.K_LIGHT * (0.9 + 0.1*np.sin(two_pi*0.05*t))
            p += dt_sub * (light*(1-p) - P.K_CO2*c*p - P.K_EVAP*a)
            np.clip(p, 0.0, 1.0, out=p)
        a = (1.0/(1.0+np.exp(-(p-self.theta)*10.0))) * active

        # live notes: the pores closest in pitch fire right now
        forced = {}
        for note, v in hits:
            order = np.argsort(np.abs(self.home_midi - note) + rng.random(N) * 0.5)
            for i in order[:2]:
                forced[int(i)] = (note, v)
                self.ph[i] = 1.0 - 1e-6
                self.boost[i] = 1.0
        touched = dict(touches)
        for i in touched:
            self.ph[i] = 1.0 - 1e-6
            self.boost[i] = 1.0
        self.boost *= 0.96

        # ---- note scheduling (tempo grid) ----
        rates  = self.beat_hz * tempo_mult * self.subdiv
        phases = self.ph[:, None] + rates[:, None] * t_arr[None, :]
        new_mask = phases >= 1.0
        onset = np.nonzero(self.ph + rates * CTRL / SR >= 1.0)[0]
        f_next, v_next = self.note_f.copy(), self.vel.copy()
        if onset.size:
            k = (self.home[onset] + chord + np.rint((1 - a[onset]) * 3).astype(int)
                 + rng.choice([-1, 0, 0, 1], onset.size))
            snap = rng.random(onset.size) < consonance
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
        f_samp = np.where(new_mask, f_next[:, None], self.note_f[:, None]) * bend
        v_samp = np.where(new_mask, v_next[:, None], self.vel[:, None])
        self.note_f, self.vel = f_next, v_next

        frac = phases - np.floor(phases)
        env  = (np.exp(-frac / decay_r)
                * (1 - np.exp(-frac / (0.004 * rates[:, None]))))
        gate = np.maximum(P.GATE_LOW + (P.GATE_HIGH - P.GATE_LOW) * a**1.4, P.GATE_HIGH * self.boost)
        amp  = env * v_samp * gate[:, None]

        # ---- 3-op FM: mod2 -> mod1 -> carrier ----
        inc     = two_pi * f_samp / SR
        car_ph  = self.car_phase[:, None]  + np.cumsum(inc, 1)
        mod_ph  = self.mod_phase[:, None]  + np.cumsum(inc * fm_ratio, 1)
        mod2_ph = self.mod2_phase[:, None] + np.cumsum(inc * self.edge_r[:, None], 1)
        m1      = np.sin(mod_ph + edge * 3.0 * np.sin(mod2_ph))
        idx_env = fm_index * bright * (0.2 + 0.8 * env)
        fm_sig  = np.sin(car_ph + idx_env * m1) * amp
        self.car_phase  = car_ph[:, -1] % two_pi
        self.mod_phase  = mod_ph[:, -1] % two_pi
        self.mod2_phase = mod2_ph[:, -1] % two_pi

        # ---- noise -> resonator tuned to the same note ----
        r  = np.clip(P.R_LO + (P.R_HI - P.R_LO) * self.char * consonance, 0.85, 0.999)
        w  = two_pi * np.minimum(self.note_f * bend, 0.45 * SR) / SR
        a1, a2 = -2*r*np.cos(w), r*r
        norm = np.sqrt(2 * (1 - r)) * 2 * np.maximum(np.sin(w), 0.02)
        exc  = rng.standard_normal((N, CTRL)) * amp * (P.NOISE_AMP * norm)[:, None]

        # pickup
        target = self.ui.pickup or (0.5 + 0.35*np.sin(two_pi*0.03*t),
                                    0.5 + 0.35*np.sin(two_pi*0.021*t + 1.3))
        self.pxy += 0.25 * (np.asarray(target) - self.pxy)
        px, py = self.pxy
        prox = np.exp(-((self.xs-px)**2 + (self.ys-py)**2) / 0.12)
        pan  = np.clip(0.5 + 1.5*(self.xs-px), 0.0, 1.0)
        self.gL += 0.15 * (prox*(1-pan)*2.0 - self.gL)
        self.gR += 0.15 * (prox*pan*2.0     - self.gR)

        vox = np.zeros((2, CTRL))
        for i in range(N):
            y_i, self.zi[i] = lfilter([1.0], [1.0, a1[i], a2[i]], exc[i], zi=self.zi[i])
            mixed = (1.0 - fm_mix) * y_i + fm_mix * fm_sig[i]
            vox[0] += mixed * self.gL[i]
            vox[1] += mixed * self.gR[i]

        # ---- FM bass: roots / fifths on half notes ----
        b_rate = self.beat_hz * tempo_mult * 0.5
        bph    = self.b_ph + b_rate * t_arr
        bf_next, bv_next = self.b_f, self.b_vel
        if self.b_ph + b_rate * CTRL / SR >= 1.0:
            fifth = rng.random() < 0.25
            if held.size:
                bf_next = midi_hz(root + (7 if fifth else 0))
            else:
                bf_next = midi_hz(self.deg_to_midi(chord + (4 if fifth else 0)) - 24)
            bv_next = 0.6 + 0.4 * float(np.mean(a))
        bf = np.where(bph >= 1.0, bf_next, self.b_f) * bend
        bv = np.where(bph >= 1.0, bv_next, self.b_vel)
        self.b_f, self.b_vel = bf_next, bv_next
        bfrac = bph - np.floor(bph)
        benv  = np.exp(-bfrac / 0.35) * (1 - np.exp(-bfrac / (0.005 * b_rate)))
        binc  = two_pi * bf / SR
        bc    = self.b_car + np.cumsum(binc)
        bm    = self.b_mod + np.cumsum(binc * (0.5 if edge > 0.6 else 1.0))
        bass  = np.sin(bc + (1.0 + 4.0*edge) * benv * np.sin(bm)) * benv * bv
        self.b_car, self.b_mod = bc[-1] % two_pi, bm[-1] % two_pi
        self.b_ph = (self.b_ph + b_rate * CTRL / SR) % 1.0

        # ---- xylem cavitation: stressed pores (open + dehydrated) click ----
        stress = a * (1.0 - p)
        n_ev = rng.poisson(P.CAV_RATE * float(np.sum(stress**2)) / N * CTRL / SR)
        n_ev += sum(int(v * 10) for _, v in hits)
        w_ev = stress / stress.sum() if stress.sum() > 1e-9 else None
        pend = self.cav_pend
        for i in [*rng.choice(N, size=n_ev, p=w_ev), *(i for i in bursts for _ in range(6))]:
            L  = int(rng.uniform(0.006, 0.04) * SR)
            tt = np.arange(L) / SR
            f  = rng.uniform(3000, 9000) * rng.uniform(0.05, 0.2) ** (tt / tt[-1])
            ev = np.sin(two_pi * np.cumsum(f) / SR) * np.exp(-3 * tt / tt[-1]) * rng.uniform(0.3, 1.0)
            s0 = int(rng.integers(CTRL))
            pend[0, s0:s0+L] += ev * (1 - self.xs[i])
            pend[1, s0:s0+L] += ev * self.xs[i]
            self.cav_flash[i] = 1.0
        cav = pend[:, :CTRL].copy()
        pend[:, :-CTRL] = pend[:, CTRL:]
        pend[:, -CTRL:] = 0.0

        # combs retune to the root; old ones keep ringing out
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

        # ---- mix + fx ----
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
        y = (1 - 0.4*edg) * y + 0.4*edg * np.sin(0.5*np.pi * drv * y)

        self.ph[:] = (self.ph + rates * CTRL / SR) % 1.0
        self.cav_flash *= 0.85

        self.view = dict(
            t=t, a=a.copy(), c=c.copy(), level=amp.max(1), cav=self.cav_flash.copy(),
            midi=69 + 12 * np.log2(self.note_f * bend / 440.0), px=px, py=py,
            muts=dict(self.cur), ctl=dict(self.ctl_src), root=root, chord=chord,
            tempo=tempo_mult, held=held, fm_ratio=fm_ratio, coupling=coupling,
            scope=0.9 * y[0, ::4])
        return (0.9 * y.T).astype(np.float32)

    def status(self):
        v = self.view
        if v is None:
            return ""
        m = {k: self.muts[k].value for k in MUTATIONS}
        return (f"{v['t']:5.1f}s root={note_name(v['root'])} x{v['tempo']:.1f} "
                f"den={m['density']:.2f} cons={m['consonance']:.2f} "
                f"FM(idx={m['fm_index']:.2f} mix={m['fm_mix']:.2f} ratio={v['fm_ratio']:.1f}) "
                f"edge={m['edge']:.2f} drv={m['drive']:.2f} open={int((v['a'] > 0.5).sum()):2d}/{self.N}")


# --------------------------------------------------------------------------- visualizer

def _resize(a, S):
    """Bilinear resize of an HxWxC array to SxS, pixel-centre aligned (like smoothscale)."""
    def coords(n):
        u = np.clip((np.arange(S) + 0.5) * n / S - 0.5, 0, n - 1)
        i0 = np.floor(u).astype(int)
        return i0, np.minimum(i0 + 1, n - 1), u - i0
    y0, y1, fy = coords(a.shape[0])
    x0, x1, fx = coords(a.shape[1])
    a, fx, fy = a.astype(float), fx[None, :, None], fy[:, None, None]
    top = a[y0][:, x0] * (1 - fx) + a[y0][:, x1] * fx
    bot = a[y1][:, x0] * (1 - fx) + a[y1][:, x1] * fx
    return top * (1 - fy) + bot * fy


def _image(yup, rgb):
    """HxWx3 uint8 array -> yup.Image (via an in-memory PPM)."""
    h, w = rgb.shape[:2]
    return yup.Image.loadFromData(b"P6\n%d %d\n255\n" % (w, h) + np.ascontiguousarray(rgb, np.uint8).tobytes())


class Visualizer:
    """YUP view of the leaf, and a mouse-playable surface."""
    W, H, LEAF, MARGIN = 1200, 760, 760, 80
    HELP = ("left click / drag    touch, strum pores",
            "shift + left         cavitation burst",
            "right drag           move the listener",
            "sliders              drag pins, right-click frees",
            "R  release all pins     Esc  quit")
    COL_AUTO, COL_MIDI, COL_UI = (76, 175, 80), (255, 152, 0), (0, 200, 255)
    KEY_ESCAPE, KEY_R = 256, 82          # yup.KeyPress.escapeKey / textRKey

    def __init__(self, eng, fps=60):
        self.eng, self.fps = eng, fps
        P = eng.P
        self.span = self.LEAF - 2 * self.MARGIN
        self.pos = np.column_stack([self.MARGIN + eng.xs * self.span,
                                    self.H - self.MARGIN - eng.ys * self.span])
        self.R = 0.34 * self.span / max(P.NX - 1, P.NY - 1, 1)
        self.angle = np.random.default_rng(7).uniform(-0.45, 0.45, eng.N)
        self.sliders = {n: (1010, 140 + 34 * k, 160, 16) for k, n in enumerate(MUTATIONS)}
        self.rings = []          # [x, y, age, rgb]
        self.prev_cav = np.zeros(eng.N)
        self.lit = np.zeros(eng.N)
        self.nbrs = [(i, j) for i in range(eng.N) for j in range(i + 1, eng.N) if eng.A_nb[i, j] > 0]
        self.drag_slider, self.strum, self.last_pore, self.listen = None, False, None, False
        self.last_drag, self.last_paint = None, None
        self.yup = self.glows = self.fonts = None

    def to_grid(self, mx, my):
        return (float(np.clip((mx - self.MARGIN) / self.span, 0, 1)),
                float(np.clip((self.H - self.MARGIN - my) / self.span, 0, 1)))

    def pore_at(self, mx, my):
        d = np.hypot(self.pos[:, 0] - mx, self.pos[:, 1] - my)
        i = int(np.argmin(d))
        return i if d[i] < 1.3 * self.R else None

    def slider_at(self, mx, my):
        for n, (x, y, w, h) in self.sliders.items():
            if x - 4 <= mx <= x + w + 4 and y - 6 <= my <= y + h + 6:
                return n
        return None

    @staticmethod
    def ellipse(cx, cy, rx, ry, ang, n=32):
        t = np.linspace(0, 2 * np.pi, n, endpoint=False)
        x, y = rx * np.cos(t), ry * np.sin(t)
        ca, sa = np.cos(ang), np.sin(ang)
        return list(zip(cx + x * ca - y * sa, cy + x * sa + y * ca))

    def make_glows(self):
        G = int(self.R * 2.4)
        yy, xx = np.mgrid[-G:G, -G:G]
        fall = np.clip(1 - np.hypot(xx, yy) / G, 0, 1) ** 2.2
        glows = {}
        for pc in range(12):
            rgb = np.array(colorsys.hsv_to_rgb(pc / 12, 0.75, 1.0)) * 255
            for lvl in range(1, 5):
                glows[pc, lvl] = _image(self.yup, (fall[..., None] * rgb * lvl / 4 * 0.8).astype(np.uint8))
        return glows, G

    def set_pin(self, name, mx):
        x, _, w, _ = self.sliders[name]
        self.eng.ui.pins[name] = float(np.clip((mx - x) / w, 0, 1))

    # ------------------------------------------------------------------ input

    def mouse_down(self, mx, my, left, right, shift):
        e = self.eng
        s = self.slider_at(mx, my)
        if s and left:
            self.drag_slider = s
            self.set_pin(s, mx)
        elif s and right:
            e.ui.pins.pop(s, None)
        elif mx < self.LEAF and left:
            i = self.pore_at(mx, my)
            if shift:
                if i is not None:
                    e.ui.burst(i)
            else:
                self.strum, self.last_pore = True, i
                if i is not None:
                    e.ui.touch(i, 0.9)
                    self.rings.append([*self.pos[i], 0.0, self.COL_UI])
        elif mx < self.LEAF and right:
            self.listen = True
            e.ui.pickup = self.to_grid(mx, my)
        self.last_drag = (mx, my)

    def mouse_drag(self, mx, my):
        e = self.eng
        if self.drag_slider:
            self.set_pin(self.drag_slider, mx)
        elif self.strum:
            i = self.pore_at(mx, my)
            if i is not None and i != self.last_pore:
                speed = float(np.hypot(mx - self.last_drag[0], my - self.last_drag[1])) if self.last_drag else 0.0
                e.ui.touch(i, 0.5 + min(speed / 60.0, 0.5))
                self.rings.append([*self.pos[i], 0.0, self.COL_UI])
            self.last_pore = i
        if self.listen:
            e.ui.pickup = self.to_grid(mx, my)
        self.last_drag = (mx, my)

    def mouse_up(self, left_up, right_up):
        if left_up:
            self.drag_slider, self.strum, self.last_pore = None, False, None
        if right_up and self.listen:
            self.listen, self.eng.ui.pickup = False, None

    def key_down(self, key):
        if key == self.KEY_ESCAPE:
            self.yup.YUPApplication.quit()
        elif key == self.KEY_R:
            self.eng.ui.pins.clear()
        else:
            return False
        return True

    # ------------------------------------------------------------------ drawing

    def paint(self, g):
        yup, e, P, N, R = self.yup, self.eng, self.eng.P, self.eng.N, self.R
        if self.glows is None:
            self.glows = self.make_glows()
            mono = yup.Font.loadMonospaceSystemTextFont()
            if mono.isEmpty():
                mono = yup.ApplicationTheme.getGlobalTheme().getDefaultFont()
            self.fonts = tuple(mono.withHeight(s) for s in (26.0, 14.0, 11.0))
        glows, G = self.glows
        f_big, f_med, f_small = self.fonts
        now = time.perf_counter()
        dt = min(now - self.last_paint, 0.1) if self.last_paint else 1.0 / self.fps
        self.last_paint = now

        def color(rgb, a=255):
            return yup.Color.fromRGBA(int(rgb[0]), int(rgb[1]), int(rgb[2]), int(a))

        def rect(x, y, w, h):
            return yup.Rectangle[float](float(x), float(y), float(w), float(h))

        def poly(pts):
            p = yup.Path()
            p.moveTo(float(pts[0][0]), float(pts[0][1]))
            for x, y in pts[1:]:
                p.lineTo(float(x), float(y))
            p.closeSubPath()
            return p

        def fill_poly(pts, col, outline=None):
            path = poly(pts)
            g.setFillColor(color(col))
            g.fillPath(path)
            if outline is not None:
                g.setStrokeColor(color(outline))
                g.setStrokeWidth(1.0)
                g.strokePath(path)

        def line(x0, y0, x1, y1, col, a=255, w=1.0):
            g.setStrokeColor(color(col, a))
            g.setStrokeWidth(w)
            g.strokeLine(float(x0), float(y0), float(x1), float(y1))

        def circle(cx, cy, r, col, a, w):
            g.setStrokeColor(color(col, a))
            g.setStrokeWidth(float(w))
            g.strokeEllipse(float(cx - r), float(cy - r), float(2 * r), float(2 * r))

        def text(s, x, y, font=f_med, col=(220, 230, 220), a=255, w=420, just=yup.Justification.topLeft):
            g.setFillColor(color(col, a))
            g.fillFittedText(s, font, rect(x, y, w, font.getHeight() * 1.5), just)

        g.setFillColor(color((6, 12, 8)))
        g.fillAll()
        v = e.view
        if v is None:
            return

        # tissue: CO2 field, smoothly interpolated
        cc = np.clip(v["c"].reshape(P.NX, P.NY)[:, ::-1].T / 0.7, 0, 1)[..., None]
        tissue = np.array([6, 18, 10]) * (1 - cc) + np.array([62, 150, 72]) * cc
        pad = self.span / max(P.NX - 1, 1) / 2
        size = self.span + 2 * pad
        g.drawImage(_image(yup, _resize(tissue, 128).astype(np.uint8)),
                    rect(self.MARGIN - pad, self.H - self.MARGIN - self.span - pad, size, size))

        # veins: neighbor coupling
        vein = np.array([30, 70, 36]) + min(v["coupling"] / 6, 1) * np.array([60, 120, 50])
        for i, j in self.nbrs:
            line(*self.pos[i], *self.pos[j], vein)

        # stomata
        self.lit = np.maximum(np.clip(v["level"] / 0.25, 0, 1), self.lit * 0.92)
        lit = self.lit
        pcs = (np.round(v["midi"]).astype(int)) % 12
        for i in range(N):
            cx, cy = self.pos[i]
            lvl = int(lit[i] * 4.99)
            if lvl:
                g.setBlendMode(yup.BlendMode.Additive)
                g.drawImage(glows[pcs[i], min(lvl, 4)], rect(cx - G, cy - G, 2 * G, 2 * G))
                g.setBlendMode(yup.BlendMode.SrcOver)
            fill_poly(self.ellipse(cx, cy, 0.62 * R, R, self.angle[i]), (24, 62, 30), (124, 207, 106))
            hue = np.array(colorsys.hsv_to_rgb(pcs[i] / 12, 0.8, 1.0)) * 255
            slit = np.array([4, 10, 6]) * (1 - lit[i]) + hue * (0.25 + 0.75 * lit[i])
            fill_poly(self.ellipse(cx, cy, 0.03 * R + 0.4 * R * v["a"][i], 0.78 * R, self.angle[i], 24), slit)
            text(note_name(v["midi"][i]), cx - 40, cy + 1.08 * R, f_small, (200, 220, 200),
                 80 + 175 * lit[i], 80, yup.Justification.centerTop)

        # cavitation + touch ripples
        for i in np.nonzero(v["cav"] > self.prev_cav + 0.3)[0]:
            self.rings.append([*self.pos[i], 0.0, (255, 255, 255)])
        self.prev_cav = v["cav"]
        for r in self.rings:
            r[2] += dt
            circle(r[0], r[1], R * (0.9 + r[2] * 3), r[3], 255 * max(0.0, 1 - r[2] / 0.6), 2)
        self.rings = [r for r in self.rings if r[2] < 0.6]

        # listener
        white = (255, 255, 255)
        lx, ly = self.MARGIN + v["px"] * self.span, self.H - self.MARGIN - v["py"] * self.span
        circle(lx, ly, 0.35 * self.span, white, 40, 1)
        circle(lx, ly, 10, white, 180 if self.listen else 110, 2)
        line(lx - 18, ly, lx + 18, ly, white, 160)
        line(lx, ly - 18, lx, ly + 18, white, 160)

        # panel
        g.setFillColor(color((12, 20, 14)))
        g.fillRect(float(self.LEAF), 0.0, float(self.W - self.LEAF), float(self.H))
        text("STOMA", 790, 24, f_big, (124, 207, 106))
        held = " ".join(note_name(n) for n in v["held"]) or "-"
        text(f"{v['t']:7.1f}s   root {note_name(v['root'])}   tempo x{v['tempo']:.1f}", 790, 68)
        text(f"held {held}", 790, 90, f_med, (180, 190, 180))
        for n, (x, y, w, h) in self.sliders.items():
            src = v["ctl"].get(n)
            col = self.COL_UI if src == "ui" else self.COL_MIDI if src == "midi" else self.COL_AUTO
            text(n, 790, y, f_med, (200, 210, 200), w=200)
            g.setFillColor(color((30, 44, 34)))
            g.fillRoundedRect(float(x), float(y), float(w), float(h), 4.0)
            g.setFillColor(color(col))
            g.fillRoundedRect(float(x), float(y), float(max(2, int(w * v["muts"].get(n, 0)))), float(h), 4.0)
            if src == "ui":
                text("pin", x + w + 8, y, f_small, col, w=40)

        # scope
        sx, sy, sw, sh = 790, 530, 380, 110
        g.setFillColor(color((8, 14, 10)))
        g.fillRoundedRect(float(sx), float(sy), float(sw), float(sh), 6.0)
        s = v["scope"]
        xs, ys = sx + np.linspace(0, sw, len(s)), sy + sh / 2 - s * sh / 2.2
        scope = yup.Path()
        scope.moveTo(float(xs[0]), float(ys[0]))
        for x, y in zip(xs[1:], ys[1:]):
            scope.lineTo(float(x), float(y))
        g.setStrokeColor(color((124, 207, 106)))
        g.setStrokeWidth(1.0)
        g.strokePath(scope)
        for k, help_line in enumerate(self.HELP):
            text(help_line, 790, 668 + 17 * k, f_small, (130, 150, 135))

    # ------------------------------------------------------------------ window

    def run(self):
        """Open the window and run the YUP message loop until it is closed."""
        import yup
        self.yup, viz = yup, self

        class LeafView(yup.Component):
            def __init__(self):
                yup.Component.__init__(self)
                self.setOpaque(True)
                self.setWantsKeyboardFocus(True)
                if hasattr(yup, "FrameAttachment"):
                    self.frames = yup.FrameAttachment(self, self.refreshDisplay)
                else:
                    self.frames = Repainter(self)
                    self.frames.startTimerHz(viz.fps)

            def refreshDisplay(self, lastFrameTimeSeconds):
                self.repaint()

            def paint(self, g):
                viz.paint(g)

            def mouseDown(self, ev):
                p = ev.getPosition()
                viz.mouse_down(p.getX(), p.getY(), ev.isLeftButtonDown(), ev.isRightButtonDown(),
                               ev.getModifiers().isShiftDown())

            def mouseDrag(self, ev):
                p = ev.getPosition()
                viz.mouse_drag(p.getX(), p.getY())

            def mouseUp(self, ev):
                # the event carries the buttons still held after the release
                viz.mouse_up(not ev.isLeftButtonDown(), not ev.isRightButtonDown())

            def keyDown(self, key, position):
                return viz.key_down(key.getKey())

        class Repainter(yup.Timer):
            def __init__(self, comp):
                yup.Timer.__init__(self)
                self.comp = comp

            def timerCallback(self):
                self.comp.repaint()

        class Window(yup.DocumentWindow):
            def __init__(self):
                super().__init__()
                self.setTitle("STOMA")
                self.view = LeafView()
                self.addAndMakeVisible(self.view)

            def resized(self):
                self.view.setBounds(self.getLocalBounds())

            def userTriedToCloseWindow(self):
                yup.YUPApplication.quit()

        class App(yup.YUPApplication):
            window = None

            def getApplicationName(self):
                return "STOMA"

            def getApplicationVersion(self):
                return "5.0"

            def initialise(self, commandLineParameters):
                self.window = Window()

                def show():
                    yup.Process.makeForegroundProcess()
                    self.window.centreWithSize(yup.Size[int](viz.W, viz.H))
                    self.window.setVisible(True)
                    self.window.view.takeKeyboardFocus()

                yup.MessageManager.callAsync(show)

            def shutdown(self):
                self.window = None

            def systemRequestedQuit(self):
                self.quit()

        try:
            yup.START_YUP_APPLICATION(App, True)
        except SystemExit:
            pass


# --------------------------------------------------------------------------- front ends

def render(filename, DUR=48.0, MIDI=None, **kw):
    eng = StomaEngine(midi=MidiControl(MIDI) if MIDI else None, **kw)
    n_blocks = int(eng.P.SR * DUR) // eng.P.CTRL
    t0, blocks = time.time(), []
    for b in range(n_blocks):
        blocks.append(eng.process())
        if b % 400 == 0:
            print(f"  [{filename}] {eng.status()}")
    out = np.concatenate(blocks)
    wavfile.write(filename, eng.P.SR, (out * 32767).astype(np.int16))
    print(f"  wrote {filename}  ({len(out)/eng.P.SR:.1f}s, {time.time()-t0:.1f}s)\n")


def render_all():
    for name, kw in PRESETS.items():
        print(f"=== {name} ===")
        render(f"stoma_v5_{name}.wav", **kw)
    try:
        print("=== midi (played from stoma_demo.mid) ===")
        make_demo_midi("stoma_demo.mid", bpm=88)
        render("stoma_v5_midi.wav", DUR=44.0, BPM=88, MIDI="stoma_demo.mid")
    except ImportError:
        print("  skipped: mido not installed\n")


def audio_outputs():
    """[(device type, [output device names])] as seen by YUP."""
    import yup
    out, manager = [], yup.AudioDeviceManager()   # the manager owns the device types: keep it alive
    for t in manager.getAvailableDeviceTypes():
        t.scanForDevices()
        out.append((t.getTypeName(), list(t.getDeviceNames(False))))
    return out


def live(preset, midi_in, midi_file, viz, device):
    import yup
    kw = {k: v for k, v in PRESETS[preset].items() if k != "DUR"}
    midi = LiveMidi(midi_in) if midi_in is not None else MidiControl(midi_file) if midi_file else None
    eng = StomaEngine(midi=midi, **kw)

    class StomaSource(yup.AudioSource):
        """Pulls CTRL-sized blocks from the engine and hands out whatever the device asks for."""

        def __init__(self):
            yup.AudioSource.__init__(self)
            self.pending = np.zeros((0, 2), np.float32)
            self.stopped = False

        def prepareToPlay(self, samplesPerBlockExpected, sampleRate):
            if round(sampleRate) != eng.P.SR:
                print(f"  warning: device runs at {sampleRate:.0f} Hz, engine at {eng.P.SR} Hz")

        def releaseResources(self):
            pass

        def getNextAudioBlock(self, info):
            if self.stopped:
                info.clearActiveBufferRegion()
                return
            n, buf = info.numSamples, info.buffer
            while len(self.pending) < n:
                self.pending = np.concatenate([self.pending, eng.process()])
            out, self.pending = self.pending[:n], self.pending[n:]
            for ch in range(buf.getNumChannels()):
                buf.copyFrom(ch, info.startSample, np.ascontiguousarray(out[:, min(ch, 1)]), n)

    if isinstance(device, int):
        names = [n for _, names in audio_outputs()[:1] for n in names]
        device = names[device] if 0 <= device < len(names) else None

    setup = yup.AudioDeviceSetup()
    setup.sampleRate, setup.bufferSize = float(eng.P.SR), eng.P.CTRL
    if device:
        setup.outputDeviceName = device
    manager = yup.AudioDeviceManager()
    error = manager.initialise(0, 2, None, True, device or "", setup)
    if error:
        raise SystemExit(f"audio error: {error}")

    source, player = StomaSource(), yup.AudioSourcePlayer()
    player.setSource(source)
    manager.addAudioCallback(player)
    dev = manager.getCurrentAudioDevice()
    print(f"playing preset '{preset}' on {dev.getName()} ({dev.getCurrentSampleRate():.0f} Hz, "
          f"{dev.getCurrentBufferSizeSamples()} samples) - close the window or Ctrl-C to stop")
    try:
        if viz:
            Visualizer(eng).run()
        else:
            while True:
                time.sleep(2.0)
                print(f"  {eng.status()}  cpu={100 * manager.getCpuUsage():.0f}%")
    except KeyboardInterrupt:
        pass
    finally:
        # yup's removeAudioCallback/closeAudioDevice keep the GIL while waiting for the audio
        # thread: let the callback go idle (no numpy, so it never drops the GIL) before detaching
        source.stopped = True
        end = time.monotonic() + 0.25
        while (left := end - time.monotonic()) > 0:
            try:
                time.sleep(left)
            except KeyboardInterrupt:
                pass
        manager.removeAudioCallback(player)
        player.setSource(None)
        manager.closeAudioDevice()


def main():
    ap = argparse.ArgumentParser(description="STOMA - realtime melodic FM stomata")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("render", help="render all presets to WAV")
    sub.add_parser("ports", help="list MIDI inputs and audio outputs")
    lv = sub.add_parser("live", help="play in realtime")
    lv.add_argument("--preset", default="base", choices=list(PRESETS))
    lv.add_argument("--midi-in", nargs="?", const="", default=None, metavar="PORT",
                    help="live MIDI input (substring of the port name, empty = first)")
    lv.add_argument("--midi-file", help="replay a MIDI file in realtime")
    lv.add_argument("--no-viz", action="store_true", help="audio only")
    lv.add_argument("--device", help="audio output device (name or index)")
    args = ap.parse_args()

    if args.cmd == "render":
        render_all()
    elif args.cmd == "ports":
        import mido
        print("MIDI inputs:", *(mido.get_input_names() or ["(none)"]), sep="\n  ")
        for kind, names in audio_outputs():
            print(f"{kind} outputs:", *(f"[{i}] {n}" for i, n in enumerate(names)), sep="\n  ")
    else:
        device = int(args.device) if args.device and args.device.isdigit() else args.device
        live(args.preset, args.midi_in, args.midi_file, not args.no_viz, device)


if __name__ == "__main__":
    main()
