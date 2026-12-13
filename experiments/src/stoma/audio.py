"""Hosts for an experiment: render it to a WAV file, or play it on an audio device."""

import time

import yup
import numpy as np
from scipy.io import wavfile


def render(exp, filename, seconds=None):
    n_blocks = int(exp.P.SR * (seconds or exp.P.DUR)) // exp.P.CTRL
    t0, blocks = time.time(), []
    for b in range(n_blocks):
        blocks.append(exp.process())
        if b % 400 == 0:
            print(f"  [{filename}] {exp.status()}")
    out = np.concatenate(blocks)
    wavfile.write(filename, exp.P.SR, (out * 32767).astype(np.int16))
    print(f"  wrote {filename}  ({len(out)/exp.P.SR:.1f}s, {time.time()-t0:.1f}s)\n")


def audio_outputs():
    """[(device type, [output device names])] as seen by YUP."""
    out, manager = [], yup.AudioDeviceManager()   # the manager owns the device types: keep it alive
    for t in manager.getAvailableDeviceTypes():
        t.scanForDevices()
        out.append((t.getTypeName(), list(t.getDeviceNames(False))))
    return out


def play(exp, device=None, viz=True):
    """Play until the window is closed or Ctrl-C. `device` is an output name or an index."""

    class Source(yup.AudioSource):
        """Pulls CTRL-sized blocks from the experiment and hands out whatever the device asks for."""

        def __init__(self):
            yup.AudioSource.__init__(self)
            self.pending = np.zeros((0, 2), np.float32)
            self.stopped = False

        def prepareToPlay(self, samplesPerBlockExpected, sampleRate):
            if round(sampleRate) != exp.P.SR:
                print(f"  warning: device runs at {sampleRate:.0f} Hz, engine at {exp.P.SR} Hz")

        def releaseResources(self):
            pass

        def getNextAudioBlock(self, info):
            if self.stopped:
                info.clearActiveBufferRegion()
                return
            n, buf = info.numSamples, info.buffer
            while len(self.pending) < n:
                self.pending = np.concatenate([self.pending, exp.process()])
            out, self.pending = self.pending[:n], self.pending[n:]
            for ch in range(buf.getNumChannels()):
                buf.copyFrom(ch, info.startSample, np.ascontiguousarray(out[:, min(ch, 1)]), n)

    if isinstance(device, int):
        names = [n for _, names in audio_outputs()[:1] for n in names]
        device = names[device] if 0 <= device < len(names) else None

    setup = yup.AudioDeviceSetup()
    setup.sampleRate, setup.bufferSize = float(exp.P.SR), exp.P.CTRL
    if device:
        setup.outputDeviceName = device
    manager = yup.AudioDeviceManager()
    error = manager.initialise(0, 2, None, True, device or "", setup)
    if error:
        raise SystemExit(f"audio error: {error}")

    source, player = Source(), yup.AudioSourcePlayer()
    player.setSource(source)
    manager.addAudioCallback(player)
    dev = manager.getCurrentAudioDevice()
    print(f"playing on {dev.getName()} ({dev.getCurrentSampleRate():.0f} Hz, "
          f"{dev.getCurrentBufferSizeSamples()} samples) - close the window or Ctrl-C to stop")
    view = exp.visualizer() if viz else None
    try:
        if view:
            view.run(exp)
        else:
            while True:
                time.sleep(2.0)
                print(f"  {exp.status()}  cpu={100 * manager.getCpuUsage():.0f}%")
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
