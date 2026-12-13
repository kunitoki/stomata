"""
Live view of the FM experiment, and a mouse-playable surface.

Each pore is a stoma - guard cells with a slit opening with its aperture, colored by the pitch
class it plays and glowing with its loudness. The tissue shade is CO2, veins brighten with
coupling, white rings are cavitation clicks, the crosshair is the listener. Slider colors:
green = mutating, orange = MIDI, cyan = pinned by mouse.

Mouse:
  * left click / drag   -> touch or strum pores: each fires its next note now
                           and gets watered (pushed open, spreading via CO2)
  * shift + left click  -> cavitation burst at that pore
  * right drag          -> move the listener (stereo pickup), release = drift
  * sliders             -> drag to pin a mutation, right-click to release, R = all
"""

import colorsys

import numpy as np
import yup

from ..music import note_name
from ..ui import Visualizer, circle, color, line, rect, text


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


def _image(rgb):
    """HxWx3 uint8 array -> yup.Image (via an in-memory PPM)."""
    h, w = rgb.shape[:2]
    return yup.Image.loadFromData(b"P6\n%d %d\n255\n" % (w, h) + np.ascontiguousarray(rgb, np.uint8).tobytes())


class FmVisualizer(Visualizer):
    W = 1200
    HELP = ("left click / drag    touch, strum pores",
            "shift + left         cavitation burst",
            "right drag           move the listener",
            "sliders              drag pins, right-click frees",
            "R  release all pins     Esc  quit")
    COL_AUTO, COL_MIDI, COL_UI = (76, 175, 80), (255, 152, 0), (0, 200, 255)
    KEY_R = 82

    def __init__(self, exp, fps=60):
        super().__init__(exp, fps)
        self.sliders = {n: (1010, 140 + 34 * k, 160, 16) for k, n in enumerate(exp.MUTATIONS)}
        self.prev_cav = np.zeros(exp.N)
        self.lit = np.zeros(exp.N)
        self.drag_slider, self.strum, self.last_pore, self.listen = None, False, None, False
        self.last_drag = self.glows = None

    def to_grid(self, p):
        return (float(np.clip((p.getX() - self.MARGIN) / self.span, 0, 1)),
                float(np.clip((self.H - self.MARGIN - p.getY()) / self.span, 0, 1)))

    def slider_at(self, mx, my):
        for n, (x, y, w, h) in self.sliders.items():
            if x - 4 <= mx <= x + w + 4 and y - 6 <= my <= y + h + 6:
                return n
        return None

    def make_glows(self):
        G = int(self.R * 2.4)
        yy, xx = np.mgrid[-G:G, -G:G]
        fall = np.clip(1 - np.hypot(xx, yy) / G, 0, 1) ** 2.2
        glows = {}
        for pc in range(12):
            rgb = np.array(colorsys.hsv_to_rgb(pc / 12, 0.75, 1.0)) * 255
            for lvl in range(1, 5):
                glows[pc, lvl] = _image((fall[..., None] * rgb * lvl / 4 * 0.8).astype(np.uint8))
        return glows, G

    def set_pin(self, name, mx):
        x, _, w, _ = self.sliders[name]
        self.exp.ui.pins[name] = float(np.clip((mx - x) / w, 0, 1))

    # ------------------------------------------------------------------ yup.Component

    def mouseDown(self, ev):
        e, p = self.exp, ev.getPosition()
        mx, left, right = p.getX(), ev.isLeftButtonDown(), ev.isRightButtonDown()
        s = self.slider_at(mx, p.getY())
        if s and left:
            self.drag_slider = s
            self.set_pin(s, mx)
        elif s and right:
            e.ui.pins.pop(s, None)
        elif mx < self.LEAF and left:
            i = self.pore_at(p)
            if ev.getModifiers().isShiftDown():
                if i is not None:
                    e.ui.burst(i)
            else:
                self.strum, self.last_pore = True, i
                if i is not None:
                    e.ui.touch(i, 0.9)
                    self.rings.append([*self.pos[i], 0.0, self.COL_UI])
        elif mx < self.LEAF and right:
            self.listen = True
            e.ui.pickup = self.to_grid(p)
        self.last_drag = (mx, p.getY())

    def mouseDrag(self, ev):
        e, p = self.exp, ev.getPosition()
        mx, my = p.getX(), p.getY()
        if self.drag_slider:
            self.set_pin(self.drag_slider, mx)
        elif self.strum:
            i = self.pore_at(p)
            if i is not None and i != self.last_pore:
                speed = float(np.hypot(mx - self.last_drag[0], my - self.last_drag[1])) if self.last_drag else 0.0
                e.ui.touch(i, 0.5 + min(speed / 60.0, 0.5))
                self.rings.append([*self.pos[i], 0.0, self.COL_UI])
            self.last_pore = i
        if self.listen:
            e.ui.pickup = self.to_grid(p)
        self.last_drag = (mx, my)

    def mouseUp(self, ev):
        # the event carries the buttons still held after the release
        if not ev.isLeftButtonDown():
            self.drag_slider, self.strum, self.last_pore = None, False, None
        if not ev.isRightButtonDown() and self.listen:
            self.listen, self.exp.ui.pickup = False, None

    def keyDown(self, key, position):
        if key.getKey() == self.KEY_R:
            self.exp.ui.pins.clear()
            return True
        return super().keyDown(key, position)

    def paint(self, g):
        super().paint(g)
        v = self.exp.view
        if v is None:
            return
        P, N, R = self.exp.P, self.exp.N, self.R
        if self.glows is None:
            self.glows = self.make_glows()
        glows, G = self.glows
        f_big, f_med, f_small = self.fonts

        # tissue: CO2 field, smoothly interpolated
        cc = np.clip(v["c"].reshape(P.NX, P.NY)[:, ::-1].T / 0.7, 0, 1)[..., None]
        tissue = np.array([6, 18, 10]) * (1 - cc) + np.array([62, 150, 72]) * cc
        pad = self.span / max(P.NX - 1, 1) / 2
        size = self.span + 2 * pad
        g.drawImage(_image(_resize(tissue, 128).astype(np.uint8)),
                    rect(self.MARGIN - pad, self.H - self.MARGIN - self.span - pad, size, size))

        # veins: neighbor coupling
        vein = np.array([30, 70, 36]) + min(v["coupling"] / 6, 1) * np.array([60, 120, 50])
        for i, j in self.nbrs:
            line(g, *self.pos[i], *self.pos[j], vein)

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
            hue = np.array(colorsys.hsv_to_rgb(pcs[i] / 12, 0.8, 1.0)) * 255
            self.draw_stoma(g, i, v["a"][i], np.array([4, 10, 6]) * (1 - lit[i]) + hue * (0.25 + 0.75 * lit[i]))
            text(g, note_name(v["midi"][i]), cx - 40, cy + 1.08 * R, f_small, (200, 220, 200),
                 80 + 175 * lit[i], 80, yup.Justification.centerTop)

        # cavitation + touch ripples
        for i in np.nonzero(v["cav"] > self.prev_cav + 0.3)[0]:
            self.rings.append([*self.pos[i], 0.0, (255, 255, 255)])
        self.prev_cav = v["cav"]
        self.draw_rings(g)

        # listener
        white = (255, 255, 255)
        lx, ly = self.MARGIN + v["px"] * self.span, self.H - self.MARGIN - v["py"] * self.span
        circle(g, lx, ly, 0.35 * self.span, white, 40, 1)
        circle(g, lx, ly, 10, white, 180 if self.listen else 110, 2)
        line(g, lx - 18, ly, lx + 18, ly, white, 160)
        line(g, lx, ly - 18, lx, ly + 18, white, 160)

        # panel
        g.setFillColor(color((12, 20, 14)))
        g.fillRect(float(self.LEAF), 0.0, float(self.W - self.LEAF), float(self.H))
        text(g, "STOMA", 790, 24, f_big, (124, 207, 106))
        held = " ".join(note_name(n) for n in v["held"]) or "-"
        text(g, f"{v['t']:7.1f}s   root {note_name(v['root'])}   tempo x{v['tempo']:.1f}", 790, 68, f_med)
        text(g, f"held {held}", 790, 90, f_med, (180, 190, 180))
        for n, (x, y, w, h) in self.sliders.items():
            src = v["ctl"].get(n)
            col = self.COL_UI if src == "ui" else self.COL_MIDI if src == "midi" else self.COL_AUTO
            text(g, n, 790, y, f_med, (200, 210, 200), w=200)
            g.setFillColor(color((30, 44, 34)))
            g.fillRoundedRect(float(x), float(y), float(w), float(h), 4.0)
            g.setFillColor(color(col))
            g.fillRoundedRect(float(x), float(y), float(max(2, int(w * v["muts"].get(n, 0)))), float(h), 4.0)
            if src == "ui":
                text(g, "pin", x + w + 8, y, f_small, col, w=40)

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
            text(g, help_line, 790, 668 + 17 * k, f_small, (130, 150, 135))
