import numpy as np
import pytest

from stoma.experiments import EXPERIMENTS
from stoma.midi import MidiControl, make_demo_midi

BLOCKS = 60


def run(cls, **kw):
    exp = cls(**kw)
    return np.concatenate([exp.process() for _ in range(BLOCKS)]), exp


@pytest.mark.parametrize("name, preset", [(n, p) for n, cls in EXPERIMENTS.items() for p in cls.PRESETS])
def test_every_preset_makes_sound_and_repeats_for_a_seed(name, preset):
    cls = EXPERIMENTS[name]
    out, exp = run(cls, **cls.PRESETS[preset])
    assert out.shape == (BLOCKS * exp.P.CTRL, 2) and out.dtype == np.float32
    assert np.isfinite(out).all() and np.abs(out).max() <= 1.0
    assert np.sqrt(np.mean(out ** 2)) > 0.01
    assert exp.status() and exp.view is not None
    assert np.array_equal(out, run(cls, **cls.PRESETS[preset])[0])
    assert not np.array_equal(out, run(cls, **{**cls.PRESETS[preset], "SEED": 5})[0])


@pytest.mark.parametrize("cls", EXPERIMENTS.values())
def test_unknown_parameter_is_rejected(cls):
    with pytest.raises(TypeError, match="NOPE"):
        cls(NOPE=1)


@pytest.mark.parametrize("cls", EXPERIMENTS.values())
def test_midi_and_mouse_change_the_performance(cls, tmp_path):
    path = str(tmp_path / "demo.mid")
    make_demo_midi(path)
    alone = run(cls)[0]
    assert not np.array_equal(alone, run(cls, midi=MidiControl(path))[0])

    exp = cls()
    exp.ui.touch(0, 0.9)
    assert not np.array_equal(alone, np.concatenate([exp.process() for _ in range(BLOCKS)]))
