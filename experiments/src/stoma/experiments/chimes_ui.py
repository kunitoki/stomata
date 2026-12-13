"""
Live view of the chimes experiment.

The ring of pores, each a stoma opening with its aperture and colored by its note. The halo
around a pore is the sun passing over it, colored rings are strikes, white rings are cavitation
ticks. Click a pore to water it.
"""

import colorsys

import numpy as np
import yup

from ..music import note_name
from ..ui import Visualizer, circle, line, text


class ChimesVisualizer(Visualizer):
    TITLE = "STOMA chimes"

    def __init__(self, exp, fps=60):
        super().__init__(exp, fps)
        self.hues = [np.array(colorsys.hsv_to_rgb(n % 12 / 12, 0.8, 1.0)) * 255 for n in exp.notes]
        self.prev_struck, self.prev_cav = np.zeros(exp.N), np.zeros(exp.N)

    def mouseDown(self, ev):
        i = self.pore_at(ev.getPosition())
        if i is not None and ev.isLeftButtonDown():
            self.exp.ui.touch(i, 0.9)

    def paint(self, g):
        super().paint(g)
        v = self.exp.view
        if v is None:
            return
        f_big, f_med, f_small = self.fonts
        for i, j in self.nbrs:
            line(g, *self.pos[i], *self.pos[j], (40, 90, 46))
        lit = np.clip(v["level"], 0, 1)
        for i, (cx, cy) in enumerate(self.pos):
            circle(g, cx, cy, 1.25 * self.R, (255, 220, 120), 160 * v["sun"][i], 2)
            self.draw_stoma(g, i, v["a"][i], np.array([4, 10, 6]) * (1 - lit[i]) + self.hues[i] * lit[i])
            text(g, note_name(v["midi"][i]), cx - 40, cy - 6, f_small, (200, 220, 200), 255, 80,
                 yup.Justification.centerTop)

        for i in np.nonzero(v["struck"] > self.prev_struck + 0.3)[0]:
            self.rings.append([*self.pos[i], 0.0, self.hues[i]])
        for i in np.nonzero(v["cav"] > self.prev_cav + 0.3)[0]:
            self.rings.append([*self.pos[i], 0.0, (255, 255, 255)])
        self.prev_struck, self.prev_cav = v["struck"], v["cav"]
        self.draw_rings(g)

        cx, cy, w = self.LEAF / 2, self.H / 2, 420
        text(g, "STOMA chimes", cx - w / 2, cy - 44, f_big, (124, 207, 106), w=w, just=yup.Justification.centerTop)
        text(g, self.exp.status(), cx - w / 2, cy, f_med, w=w, just=yup.Justification.centerTop)
        text(g, "click a pore to water it     Esc  quit", cx - w / 2, cy + 28, f_small, (130, 150, 135),
             w=w, just=yup.Justification.centerTop)
