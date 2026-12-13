"""
The YUP window shared by the live views, and the helpers they draw with.

Every experiment brings its own Visualizer, a yup.Component: paint() draws `exp.view`, the
snapshot the experiment leaves after each block, and mouseDown() and friends feed `exp.ui`.
"""

import time

import numpy as np
import yup


def color(rgb, a=255):
    return yup.Color.fromRGBA(int(rgb[0]), int(rgb[1]), int(rgb[2]), int(a))


def rect(x, y, w, h):
    return yup.Rectangle[float](float(x), float(y), float(w), float(h))


def ellipse(cx, cy, rx, ry, ang, n=32):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    x, y = rx * np.cos(t), ry * np.sin(t)
    ca, sa = np.cos(ang), np.sin(ang)
    return list(zip(cx + x * ca - y * sa, cy + x * sa + y * ca))


def fill_poly(g, pts, col, outline=None):
    path = yup.Path()
    path.moveTo(float(pts[0][0]), float(pts[0][1]))
    for x, y in pts[1:]:
        path.lineTo(float(x), float(y))
    path.closeSubPath()
    g.setFillColor(color(col))
    g.fillPath(path)
    if outline is not None:
        g.setStrokeColor(color(outline))
        g.setStrokeWidth(1.0)
        g.strokePath(path)


def line(g, x0, y0, x1, y1, col, a=255, w=1.0):
    g.setStrokeColor(color(col, a))
    g.setStrokeWidth(w)
    g.strokeLine(float(x0), float(y0), float(x1), float(y1))


def circle(g, cx, cy, r, col, a, w):
    g.setStrokeColor(color(col, a))
    g.setStrokeWidth(float(w))
    g.strokeEllipse(float(cx - r), float(cy - r), float(2 * r), float(2 * r))


def text(g, s, x, y, font, col=(220, 230, 220), a=255, w=420, just=yup.Justification.topLeft):
    g.setFillColor(color(col, a))
    g.fillFittedText(s, font, rect(x, y, w, font.getHeight() * 1.5), just)


class Visualizer(yup.Component):
    """The leaf in a LEAF-sized square. Subclasses override the yup.Component callbacks they need."""
    W, H, LEAF, MARGIN = 760, 760, 760, 80
    TITLE = "STOMA"
    KEY_ESCAPE = 256                     # the binding has no names for key codes

    def __init__(self, exp, fps=60):
        yup.Component.__init__(self)
        self.setOpaque(True)
        self.setWantsKeyboardFocus(True)
        self.exp, self.fps = exp, fps
        leaf = exp.leaf
        self.span = self.LEAF - 2 * self.MARGIN
        self.pos = np.column_stack([self.MARGIN + leaf.positions[:, 0] * self.span,
                                    self.H - self.MARGIN - leaf.positions[:, 1] * self.span])
        gaps = np.hypot(*(self.pos[:, None] - self.pos[None, :]).T)
        self.R = 0.34 * (gaps[gaps > 0].min() if (gaps > 0).any() else self.span)   # pore radius
        self.angle = np.random.default_rng(7).uniform(-0.45, 0.45, leaf.N)
        self.nbrs = [(i, j) for i in range(leaf.N) for j in range(i + 1, leaf.N) if leaf.adjacency[i, j] > 0]
        self.rings = []          # [x, y, age, rgb]
        self.dt, self.last_paint, self.fonts = 1.0 / fps, None, None
        if hasattr(yup, "FrameAttachment"):
            self.frames = yup.FrameAttachment(self, self.refreshDisplay)
        else:
            self.frames = _Repainter(self)
            self.frames.startTimerHz(fps)

    def pore_at(self, p):
        """Index of the pore under a yup point, None if there is none."""
        d = np.hypot(self.pos[:, 0] - p.getX(), self.pos[:, 1] - p.getY())
        i = int(np.argmin(d))
        return i if d[i] < 1.3 * self.R else None

    def draw_stoma(self, g, i, aperture, slit):
        """Guard cells with a slit as wide as the aperture."""
        (cx, cy), R = self.pos[i], self.R
        fill_poly(g, ellipse(cx, cy, 0.62 * R, R, self.angle[i]), (24, 62, 30), (124, 207, 106))
        fill_poly(g, ellipse(cx, cy, 0.03 * R + 0.4 * R * aperture, 0.78 * R, self.angle[i], 24), slit)

    def draw_rings(self, g):
        """Ripples added to self.rings expand and fade."""
        for r in self.rings:
            r[2] += self.dt
            circle(g, r[0], r[1], self.R * (0.9 + r[2] * 3), r[3], 255 * max(0.0, 1 - r[2] / 0.6), 2)
        self.rings = [r for r in self.rings if r[2] < 0.6]

    # ------------------------------------------------------------------ yup.Component

    def refreshDisplay(self, lastFrameTimeSeconds):
        self.repaint()

    def paint(self, g):
        """Background, fonts and the time since the last frame in self.dt: call it first."""
        if self.fonts is None:
            mono = yup.Font.loadMonospaceSystemTextFont()
            if mono.isEmpty():
                mono = yup.ApplicationTheme.getGlobalTheme().getDefaultFont()
            self.fonts = tuple(mono.withHeight(s) for s in (26.0, 14.0, 11.0))
        now = time.perf_counter()
        self.dt = min(now - self.last_paint, 0.1) if self.last_paint else 1.0 / self.fps
        self.last_paint = now
        g.setFillColor(color((6, 12, 8)))
        g.fillAll()

    def keyDown(self, key, position):
        if key.getKey() != self.KEY_ESCAPE:
            return False
        yup.YUPApplication.quit()
        return True

    # ------------------------------------------------------------------ window

    @classmethod
    def run(cls, exp):
        """Show a view of `exp` in a window and run the YUP message loop until it is closed."""

        class Window(yup.DocumentWindow):
            def __init__(self):
                super().__init__()
                self.setTitle(cls.TITLE)
                self.view = cls(exp)
                self.addAndMakeVisible(self.view)

            def resized(self):
                self.view.setBounds(self.getLocalBounds())

            def userTriedToCloseWindow(self):
                yup.YUPApplication.quit()

        class App(yup.YUPApplication):
            window = None

            def getApplicationName(self):
                return cls.TITLE

            def getApplicationVersion(self):
                return "5.0"

            def initialise(self, commandLineParameters):
                self.window = Window()

                def show():
                    yup.Process.makeForegroundProcess()
                    self.window.centreWithSize(yup.Size[int](cls.W, cls.H))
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


class _Repainter(yup.Timer):
    def __init__(self, comp):
        yup.Timer.__init__(self)
        self.comp = comp

    def timerCallback(self):
        self.comp.repaint()
