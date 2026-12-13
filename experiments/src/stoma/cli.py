"""
STOMA - a leaf that makes sound

Usage, from this folder (from the repository root add `--project experiments` after `uv run`):
  uv run stoma live                              autonomous FM experiment, with its live view
  uv run stoma live --experiment chimes          another experiment
  uv run stoma live --preset drought             one of the presets of the experiment
  uv run stoma live --midi-in                    play it from the first MIDI input
  uv run stoma live --midi-in "Keystep" --preset edge
  uv run stoma live --midi-file take.mid         replay a performance in realtime
  uv run stoma ports                             list MIDI inputs and audio outputs
  uv run stoma render [--experiment chimes]      every preset to WAV, plus a MIDI performance
"""

import argparse

from .audio import audio_outputs, play, render
from .experiments import EXPERIMENTS
from .midi import LiveMidi, MidiControl, make_demo_midi


def render_all(name):
    cls = EXPERIMENTS[name]
    for preset, kw in cls.PRESETS.items():
        print(f"=== {name} {preset} ===")
        render(cls(**kw), f"stoma_{name}_{preset}.wav")
    try:
        print(f"=== {name} midi (played from stoma_demo.mid) ===")
        make_demo_midi("stoma_demo.mid", bpm=cls.DEFAULTS.get("BPM", 88))
        render(cls(midi=MidiControl("stoma_demo.mid"), DUR=44.0), f"stoma_{name}_midi.wav")
    except ImportError:
        print("  skipped: mido not installed\n")


def main():
    ap = argparse.ArgumentParser(prog="stoma", description="STOMA - a leaf that makes sound")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rd = sub.add_parser("render", help="render all presets of an experiment to WAV")
    sub.add_parser("ports", help="list MIDI inputs and audio outputs")
    lv = sub.add_parser("live", help="play in realtime")
    for p in (rd, lv):
        p.add_argument("--experiment", default="fm", choices=list(EXPERIMENTS))
    lv.add_argument("--preset", default="base", help="a preset of the experiment")
    lv.add_argument("--midi-in", nargs="?", const="", default=None, metavar="PORT",
                    help="live MIDI input (substring of the port name, empty = first)")
    lv.add_argument("--midi-file", help="replay a MIDI file in realtime")
    lv.add_argument("--no-viz", action="store_true", help="audio only")
    lv.add_argument("--device", help="audio output device (name or index)")
    args = ap.parse_args()

    if args.cmd == "render":
        render_all(args.experiment)
    elif args.cmd == "ports":
        import mido
        print("MIDI inputs:", *(mido.get_input_names() or ["(none)"]), sep="\n  ")
        for kind, names in audio_outputs():
            print(f"{kind} outputs:", *(f"[{i}] {n}" for i, n in enumerate(names)), sep="\n  ")
    else:
        cls = EXPERIMENTS[args.experiment]
        if args.preset not in cls.PRESETS:
            ap.error(f"experiment '{args.experiment}' has no preset '{args.preset}' (choose from {', '.join(cls.PRESETS)})")
        midi = LiveMidi(args.midi_in) if args.midi_in is not None else MidiControl(args.midi_file) if args.midi_file else None
        device = int(args.device) if args.device and args.device.isdigit() else args.device
        print(f"{args.experiment}, preset '{args.preset}'")
        play(cls(midi=midi, **cls.PRESETS[args.preset]), device, not args.no_viz)


if __name__ == "__main__":
    main()
