"""Scales and note helpers shared by the experiments."""

import numpy as np

SCALES = {
    "aeolian":  [0, 2, 3, 5, 7, 8, 10],
    "dorian":   [0, 2, 3, 5, 7, 9, 10],
    "phrygian": [0, 1, 3, 5, 7, 8, 10],
    "lydian":   [0, 2, 4, 6, 7, 9, 11],
}
NOTE_NAMES = "C C# D D# E F F# G G# A A# B".split()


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
