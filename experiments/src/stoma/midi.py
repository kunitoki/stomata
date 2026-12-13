"""
MIDI input for an experiment, from a file or from a live port.

Both give the same three things: note-on hits, the notes currently held, and controllers in `cc`
(CC number -> 0..1, channel aftertouch under "at"). What they mean is up to the experiment.
"""

import threading

import numpy as np


class MidiControl:
    """Replays a MIDI file as a performance: held notes, CCs, aftertouch, bend."""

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
