<p align="center">
  <img src="assets/app-icon.png" alt="Stomata" width="160" height="160">
</p>

<h1 align="center">Stomata</h1>

<p align="center"><em>A leaf that breathes sound.</em></p>

<p align="center">
  <a href="https://github.com/kunitoki/stomata/actions/workflows/build_macos.yml"><img src="https://github.com/kunitoki/stomata/actions/workflows/build_macos.yml/badge.svg" alt="macOS"></a>
  <a href="https://github.com/kunitoki/stomata/actions/workflows/build_windows.yml"><img src="https://github.com/kunitoki/stomata/actions/workflows/build_windows.yml/badge.svg" alt="Windows"></a>
  <a href="https://github.com/kunitoki/stomata/actions/workflows/build_linux.yml"><img src="https://github.com/kunitoki/stomata/actions/workflows/build_linux.yml/badge.svg" alt="Linux"></a>
  <a href="https://github.com/kunitoki/stomata/actions/workflows/build_ios.yml"><img src="https://github.com/kunitoki/stomata/actions/workflows/build_ios.yml/badge.svg" alt="iOS"></a>
  <a href="https://github.com/kunitoki/stomata/actions/workflows/build_android.yml"><img src="https://github.com/kunitoki/stomata/actions/workflows/build_android.yml/badge.svg" alt="Android"></a>
  <a href="https://github.com/kunitoki/stomata/actions/workflows/build_wasm.yml"><img src="https://github.com/kunitoki/stomata/actions/workflows/build_wasm.yml/badge.svg" alt="WebAssembly"></a>
  <a href="https://github.com/kunitoki/stomata/actions/workflows/coverage.yml"><img src="https://github.com/kunitoki/stomata/actions/workflows/coverage.yml/badge.svg" alt="Coverage"></a>
</p>

**Stomata** is an audio plugin that simulates the *stomata* of a leaf, the microscopic pores a plant
opens and closes to breathe, and fuses that biology with sound: the living state of the leaf is used
to produce audio or to control it. A patch of leaf tissue is modelled as a grid of pores that react
to light, water and CO₂ and influence their neighbours, and everything you hear follows from how
open, how hydrated and how stressed each pore is.

It is built with the [YUP](https://github.com/kunitoki/yup) framework. A single source tree builds
both the plugin and a standalone application; switch off the one you don't need with
`-DBUILD_APP=OFF` / `-DBUILD_PLUGIN=OFF`.

> Plugin formats: **CLAP · VST3 · AU · AUv3 · LV2 · AAX · Standalone** — targeting macOS, Windows,
> Linux, iOS, Android and WebAssembly.

> [!NOTE]
> **Early days.** The ideas are being tried out in a Python sketch, [`experiments/`](experiments/).
> It is an experiment, not a specification, and nothing in it is final. The C++ plugin in
> `source/plugin/` is still the starting scaffold, a small polyphonic instrument.

---

## Ideas we are exploring

The experiment is where ideas take shape before they move into the plugin. These are the ones we
want to evolve:

- **The leaf as a living system** — a grid of pores, each with its own water and CO₂. Light opens a
  pore, an open pore takes in CO₂ and loses water, and the CO₂ closes it again. Because CO₂ spreads
  to the neighbours, openings travel across the tissue in patches and waves, and the leaf never
  quite settles.
- **Biology that produces sound** — every pore is a voice. How open it is decides whether it speaks,
  how loudly, and which note it leans towards, so rhythm and melody come out of the physiology
  instead of being sequenced.
- **Biology that controls sound** — aperture, hydration, CO₂ and stress are slow, organic, correlated
  signals. The same state that makes sound can steer it.
- **Water stress** — a pore that stays open while dehydrated is under stress, and stressed plants
  click as their water columns break (xylem cavitation). The leaf gets a second voice that only
  appears when it is thirsty.
- **A leaf you can play or leave alone** — left alone, its conditions drift and the music mutates by
  itself. Played, notes wake the pores closest in pitch, held chords set the harmony, controllers
  take over single parameters, and touching a pore waters it.
- **Listening from inside the leaf** — a listening point wanders across the tissue, or is dragged,
  and decides what is near, far, left and right.
- **Climates instead of patches** — a preset is closer to weather than to a sound: a drought raises
  light and evaporation, and the leaf starts to crackle.

### Running the experiment

The sketch is a small Python project in `experiments/`, and [`uv`](https://docs.astral.sh/uv/)
resolves its dependencies. It opens a live view of the leaf: pores drawn as guard cells that open
with their aperture and take the colour of the note they play.

```bash
just experiment                                  # live, with the visualizer
just experiment live --preset drought            # base, melody, edge, ambient, dense, drought
just experiment live --experiment chimes         # another experiment on the same leaf system
just experiment live --midi-in                   # play it from the first MIDI input
just experiment ports                            # list MIDI inputs and audio outputs
just experiment render                           # render every preset to WAV
just experiment-test                             # run its tests
```

`just experiment ...` is `uv run --project experiments stoma ...`. Options and presets change as the
ideas move.

It comes in three layers under `experiments/src/`, so that a new idea only has to bring what is new
about it:

- **The leaf** (`stoma/leaf.py`) is the stomata system alone, without any sound: pores, the network
  that couples them, and the rules they follow. Set its inputs (light, density, coupling, watering a
  pore), step it, and read control signals (aperture, water, CO₂, stress) and trigger events (a pore
  opened, closed, cavitated).

  ```python
  leaf = Leaf(*grid(5, 5), LeafRules(k_evap=1.2), rng=11)   # or ring(12), or any adjacency matrix
  leaf.light, leaf.density, leaf.coupling = 1.0, 0.5, 2.0
  events = leaf.step(dt)                                    # events.opened, .closed, .cavitated
  leaf.aperture, leaf.water, leaf.co2, leaf.stress          # one value per pore
  ```

- **The experiments** (`stoma/experiments/`) turn a leaf into sound. `stoma/experiment.py` holds what
  they share (parameters and presets, parameters that drift and can be taken over by MIDI or the
  mouse), `stoma/audio.py` renders any of them to WAV or plays it live, `stoma/midi.py` feeds them a
  MIDI file or a live port.
  - `fm` — every pore is an FM voice on a tempo grid; MIDI notes fire pores and held chords set the
    harmony.
  - `chimes` — no tempo grid: a ring of pores where each opening strikes a chime, the sun circles the
    ring, and a MIDI note only waters a pore.
- **The views** — `stoma/ui.py` is the window and the drawing helpers, and each experiment has its
  own `yup.Component` next to it (`fm_ui.py`, `chimes_ui.py`).

A new experiment is a subclass of `Experiment` that builds a `Leaf` and implements `process()`,
optionally with a view, added to `EXPERIMENTS` in `stoma/experiments/__init__.py`.

## What's inside

- **`experiments/`** — the Python sketch where the ideas are tried out: the leaf system, the sound
  experiments built on it and their live views. Not final.
- **`source/app/`** — a standalone `YUPApplication` with a `DocumentWindow` (`MainWindow`).
- **`PluginProcessor`** — currently a polyphonic instrument with four automatable parameters (`Gain`,
  `Waveform`, `Attack`, `Release`), each exposed to the host with proper units and value strings.
- **`PluginEditor`** — a resizable UI (knobs + playable keyboard) that preserves its aspect ratio and
  scales cleanly at any size.
- **`source/shared/dsp/SynthVoice.h`** — a header-only, standard-library-only oscillator + envelope
  engine, trivial to unit test. Code in `source/shared/` is visible to both the application and the
  plugin.
- **Tests** — a GoogleTest suite wired into YUP's shared test runner (`tests/main.cpp` is a single
  macro). On desktop it links the plugin core, so the plugin sources compile once and the tests see
  the real `YupPlugin_*` definitions and embedded resources.
- **Benchmarks** — google/benchmark micro-benchmarks of the sound engine and of the real processor.
- **Packaging** — ready-to-run installer scripts for macOS, Windows, Linux, iOS, Android and WebAssembly
  that ship the application and the plugin together.
- **CI** — GitHub Actions for every platform, including build, test, format check, coverage and
  packaging.

## Prerequisites

- **CMake** ≥ 3.31
- A C++20 toolchain:
  - macOS: Xcode (with command line tools)
  - Windows: Visual Studio 2022/2026
  - Linux: GCC/Clang + the audio/X11/GL dev packages (see `.github/workflows/build_linux.yml`)
- [`just`](https://github.com/casey/just) *(optional, for the convenience recipes below)*
- [`uv`](https://docs.astral.sh/uv/) *(optional, to run the Python experiment)*

## Getting started

Stomata uses YUP as a git submodule, so clone recursively:

```bash
git clone --recursive https://github.com/kunitoki/stomata.git
cd stomata
```

Already cloned without `--recursive`? Pull the submodule in:

```bash
git submodule update --init --recursive
```

## Building

Like YUP itself, every platform is generated into its own `build/<platform>` folder (`mac`, `win`,
`linux`, `ninja`, `ios`, `ios_sim`, `android`, `emscripten`), so several platforms can live side by
side.

Using `just` (recommended):

```bash
just mac                  # generate + open an Xcode project in build/mac (macOS)
just win                  # generate + open a Visual Studio solution in build/win (Windows)
just linux                # generate a Ninja build in build/linux (Linux)
just ninja                # generate a Ninja build in build/ninja (any host)
just build                # build the application and every enabled plugin format (Release)
just build-app            # build only the application
just build-plugin         # build only the plugin
just build ninja Debug    # pick the build/<platform> folder and the configuration
just clean mac            # wipe build/mac (or `just clean` to wipe everything)
```

The configure recipes take extra CMake arguments through `cmake_args`:

```bash
just cmake_args="-DENABLE_LTO=ON -DPLUGIN_COPY_AFTER_BUILD=OFF" ninja
```

`PLATFORM` defaults to the host's native folder: `mac` on macOS, `win` on Windows and `linux` on
Linux.

Using CMake directly:

```bash
cmake -G "Ninja Multi-Config" -B build/ninja
cmake --build build/ninja --config Release --target <PROJECT_NAME>_all
```

| Target | Builds |
|--------|--------|
| `<PROJECT_NAME>_all` | Everything that is enabled |
| `<PROJECT_NAME>_app` | The standalone application (`BUILD_APP`) |
| `<PROJECT_NAME>` | Every enabled plugin format (`BUILD_PLUGIN`) |

Built artifacts land under `build/<platform>/<Config>/` (each plugin format in a folder of its own,
e.g. `build/<platform>/VST3/<Config>/`). On macOS and Linux the plugins are also copied into your user
plugin folders automatically after each build (`~/.clap`, `~/.vst3` and `~/.lv2` on Linux); configure
with `-DPLUGIN_COPY_AFTER_BUILD=OFF` to leave them alone (CI does).

> [!NOTE]
> **Android** produces a single Gradle project per build folder, so only one of the two targets can be
> the APK. The application wins when both are enabled; configure with `-DBUILD_APP=OFF` to ship the
> plugin's standalone instead.

## Testing

```bash
just test                 # build + run the test suite via CTest (Debug)
just test mac Release     # ...from a specific build folder and configuration
just bench                # build + run the micro-benchmarks (Release)
just bench ninja Release  # ...from a specific build folder and configuration
```

Or directly:

```bash
cmake --build build/ninja --config Debug --target <PROJECT_NAME>_tests
ctest --test-dir build/ninja/tests -C Debug --output-on-failure
cmake --build build/ninja --config Release --target <PROJECT_NAME>_benchmarks_run
```

For WebAssembly: `just emscripten_test`. The plugin tests and the processor benchmarks are skipped
when `BUILD_PLUGIN` is off.

The macOS, Windows and Linux build workflows run the test suite, so a failing test fails CI. The
`Format` workflow runs `just format-check` with the clang-format version pinned in
`.github/workflows/format.yml`; use the same version locally (e.g. `uvx clang-format==<version>`),
as the output differs between releases.

## Packaging

The `packaging/` directory contains scripts that collect the built artifacts into native installers
that ship the application and the plugin together. Build the project first, then:

```bash
just icons          # (re)generate app-icon.icns / app-icon.ico from assets/app-icon.png
just package-macos  # macOS .pkg from build/mac
just package-linux  # Linux .tar.gz + .deb from build/linux
just package-win    # Windows installer from build/win
just package-wasm   # WebAssembly .tar.gz from build/emscripten
```

| Platform | Output | Requires |
|----------|--------|----------|
| macOS   | `.pkg` installer (application + plugins + plugin standalone) | Xcode command line tools |
| Linux   | `.tar.gz` archive **and** `.deb` package                      | `dpkg-deb` |
| Windows | `.exe` installer                                              | [Inno Setup 6](https://jrsoftware.org/isinfo.php) |
| iOS     | One unsigned `.ipa` per application                           | Xcode |
| Android | `.apk`                                                        | Android SDK / NDK |
| WebAssembly | `.tar.gz` with one folder per application                 | Emscripten |

Installers are written to `dist/`. See [`packaging/README.md`](packaging/README.md) for details,
signing options and layout.

## Configuration

The product is configured by the variables near the top of `CMakeLists.txt`. Change them by hand or
with the rename script:

```bash
just rename --project-name MySynth --product-name "My Synth" --plugin-name "My Synth Plugin" \
    --app-name "My Synth App" --company "My Company" --bundle-id com.mycompany.mysynth \
    --plugin-code Mysy --manufacturer-code Myco
just rename --help        # every option; --dry-run shows what would change
```

It rewrites the configuration block, derives the application and plugin bundle ids, generates a new
`INSTALLER_GUID` and replaces the old product name and URL in the source header comments and in this
README. `LICENSE` is left to you.

The configuration block is the **only** place you need to touch: the sources (via the `YupApp_*` / `YupPlugin_*` macros), the
`justfile`, the CI workflows and the packaging scripts all read these values from here. Keep them
plain literal strings, the scripts can't expand `${...}` references.

| Variable | Description |
|----------|-------------|
| `PROJECT_NAME` | Internal name and target prefix (no spaces) |
| `PRODUCT_NAME` / `PRODUCT_DESCRIPTION` | Name and description of the whole product (installers, archives) |
| `COMPANY_NAME` | Vendor / author name |
| `BUNDLE_ID` | Reverse-domain identifier of the product (installer package) |
| `PRODUCT_URL` / `PRODUCT_EMAIL` | Website and contact metadata |
| `APP_PRODUCT_NAME` / `APP_BUNDLE_ID` | Name and identifier of the standalone application |
| `APP_CATEGORY` | App Store category of the application on macOS/iOS (`LSApplicationCategoryType`) |
| `PLUGIN_PRODUCT_NAME` / `PLUGIN_BUNDLE_ID` | Name and identifier of the plugin (and its standalone) |
| `PLUGIN_DESCRIPTION` | Plugin description |
| `PLUGIN_CODE` / `PLUGIN_MANUFACTURER_CODE` | Four-character AU/AAX codes (stable once shipped) |
| `PLUGIN_AAX_NATIVE_CODE` / `PLUGIN_AAX_AUDIOSUITE_CODE` | Four-character ids of the AAX native and AudioSuite variants |
| `RELEASE_PLATFORMS` | Platforms built and published by a tagged release; the others are skipped |
| `INSTALLER_GUID` | Windows installer AppId - generate your own (`powershell [guid]::NewGuid()`) and keep it stable |

`APP_PRODUCT_NAME` and `PLUGIN_PRODUCT_NAME` name the generated executables, so they must differ when
both targets are built. Neither may be the same as `PROJECT_NAME`, which is the name of the plugin
target: single-config Ninja would stop with `multiple rules generate <name>`. The configure step
checks all three.

The version lives in the `VERSION` file (`MAJOR.MINOR.PATCH`) and can be overridden with
`-DTARGET_VERSION=...`. The version parsing and the Apple deployment target detection are shared
macros in `cmake/utilities.cmake`.

Toggle targets, formats and features with CMake options, e.g. `-DPLUGIN_BUILD_VST3=OFF`:

`BUILD_APP`, `BUILD_PLUGIN`, `PLUGIN_BUILD_CLAP`, `PLUGIN_BUILD_VST3`, `PLUGIN_BUILD_AU`,
`PLUGIN_BUILD_AUV3`, `PLUGIN_BUILD_LV2`, `PLUGIN_BUILD_STANDALONE`, `PLUGIN_COPY_AFTER_BUILD`,
`BUILD_TESTS`, `BUILD_BENCHMARKS`, `ENABLE_COVERAGE`, `ENABLE_CODE_SIGNING`, `ENABLE_LTO`.

`ENABLE_LTO` (off by default) switches on link time optimisation for the Release configuration of the
application and of every plugin format. The packaging scripts read `BUILD_APP`, `BUILD_PLUGIN` and
the `PLUGIN_BUILD_*` options from the build folder and skip what was switched off.

### Embedded resources

Shaders, presets, fonts or images are compiled into the plugin with `yup_add_embedded_binary_resources`
or `yup_add_shader_bundle`. They are OBJECT libraries, so their objects must reach every plugin format
binary: add the targets to `PLUGIN_RESOURCE_TARGETS` in `CMakeLists.txt` (the *Embedded resources*
section holds a ready-to-uncomment example) and the plugin core, every format, the tests and the
benchmarks get them.

### Releases and pull requests

Pushing a `v*` tag runs `.github/workflows/release.yml`, which builds the platforms listed in
`RELEASE_PLATFORMS` and publishes their packages. Remove a platform from the list and it no longer
blocks the release. The build workflows run on every push, and on pull requests coming from forks
(branches of the repository itself are already built by their push).

## Project layout

```
.
├── CMakeLists.txt          # Project configuration, the application and plugin targets
├── VERSION                 # Single source of truth for the version
├── cmake/utilities.cmake   # Shared CMake helper macros
├── scripts/                # Project rename script
├── experiments/            # Python sketches of the ideas (not final)
├── assets/                 # Application icon (png/ico/icns)
├── source/
│   ├── app/                # Standalone application (YUPApplication + MainWindow)
│   ├── plugin/             # Plugin processor and editor
│   └── shared/             # Code shared by both targets
│       └── dsp/            # Header-only synth engine
├── tests/                  # GoogleTest suite
├── benchmarks/             # google/benchmark DSP micro-benchmarks
├── packaging/              # Installer scripts for every platform
├── .github/workflows/      # Per-platform CI
└── yup/                    # YUP framework (git submodule)
```

## License

Stomata is distributed under the terms of the [LICENSE](LICENSE) file. YUP has its own license;
see the [YUP repository](https://github.com/kunitoki/yup).
