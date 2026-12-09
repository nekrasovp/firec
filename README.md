# firec

A cozy, full-screen ASCII fireplace with Linux monitoring and a portable
shellsaver mode, written in C.

![Animated firec terminal preview](assets/fireplace.gif)

The animation is embedded in the executable, so playback does not need a
video file, Python, or FFmpeg. The last terminal row shows live CPU usage,
memory usage, the local time, and the CPU package temperature when a suitable
Linux hwmon sensor is available.

The fireplace exposure stays bright enough to keep the masonry visible. When
CPU temperature is available, only the flame becomes brighter and shifts from
red toward a yellow-white core as the processor approaches its critical
temperature. The frame rate does not increase, so the effect does not create a
load feedback loop. Systems without a suitable sensor use a neutral flame and
simply omit temperature from the status line.

## Requirements

- Linux with `/proc/stat` and `/proc/meminfo` for monitoring mode
- Optional CPU temperature through Linux `/sys/class/hwmon`
- Linux or macOS for monitoring-free shellsaver mode
- A terminal with 24-bit color support
- A C11 compiler and `make`

## Build and run

```sh
make
./fire
```

Press `Ctrl+C` to stop. The scene automatically adapts to terminal resizing.

To run the same fireplace as a terminal screensaver, without monitoring:

```sh
./fire --shellsaver
./fire --shellsaver --seconds 30
```

Shellsaver mode uses the full terminal, exits on any key, and reads no CPU,
RAM, temperature, or clock data. It owns and restores the alternate screen,
cursor state, and terminal input mode.

You can also build it directly:

```sh
cc -O2 -std=c11 -Wall -Wextra -Wpedantic \
  fire.c temperature.c ui.c -o fire
```

## Temperature selection

`firec` displays one CPU temperature. It prefers package-level sensors such as
`Package id`, `Tctl`, `Tdie`, `CPU`, or `Die`. On multi-socket systems it uses
the hottest package. If only per-core CPU sensors are available, it uses the
hottest core. Unrelated sensors such as NVMe temperatures are ignored.

Invalid, unavailable, or faulted sensors are hidden rather than displayed as
zero. Sensor discovery is retried automatically if a selected hwmon source
temporarily disappears.

## Tests

```sh
make test
```

CI validates the shellsaver lifecycle on Linux and macOS x86_64/arm64. The
monitoring mode remains Linux-specific.

## Release packaging

Build a deterministic archive containing the executable, Oh My Zsh launcher,
README files, MIT license, and the required CC BY 3.0 frame provenance:

```sh
make dist VERSION=v0.3.0 PLATFORM=linux-x86_64
```

The archive preserves the executable bit and is accompanied by a `.sha256`
file. Tagged releases build Linux and macOS archives for x86_64 and arm64.

## Regenerating the embedded frames

This is optional and only needed when replacing the source video. It requires
Python 3 and FFmpeg:

```sh
python3 generate_fireplace_frames.py input.webm fireplace_frames.h
make
```

The checked-in `fireplace_frames.h` already contains everything required for
normal builds.

To regenerate the README animation, install Pillow and run:

```sh
make preview
```

## Oh My Zsh Shellsaver adapter

An experimental community adapter lives in
[`contrib/oh-my-zsh`](contrib/oh-my-zsh). It is intentionally a thin launcher,
not a Zsh reimplementation: it executes `fire --shellsaver`, preserving the
same embedded frames, renderer, proportions, colors, and timing as the C app.

This requires the `firec` project executable (`fire` in this repository). The
launcher adds no rendering dependency and the shellsaver path adds no
monitoring dependency.

![Animated Oh My Zsh fireplace preview](assets/omz-fireplace.gif)

Validate the adapter and terminal lifecycle with:

```sh
make test-omz
```

## Omarchy compatibility adapter

An experimental manual service plugin lives in
[`contrib/omarchy`](contrib/omarchy). It keeps the C renderer canonical: a
bounded PTY bridge converts `fire --shellsaver` output into versioned cell
frames for Omarchy Shell instead of reimplementing the fireplace in QML.

The repository root is also the plugin root. Its only external runtime
dependency is the `fire` executable from this project. On Omarchy 4.6+,
install the binary into `PATH` and then add this repository directly:

```sh
make
make install PREFIX="$HOME/.local"
command -v fire
omarchy plugin add https://github.com/nekrasovp/firec.git --enable
```

The plugin has no install hook, does not download executables and fails before
mapping its overlay when `fire` is unavailable. The binary prerequisite can be
packaged separately for Arch/AUR without changing the plugin contract.

Remove the Omarchy plugin with:

```sh
omarchy plugin remove io.github.nekrasovp.firec
```

This leaves `fire` installed because it is also the standalone terminal
application. If it was installed only for this plugin, remove
`$HOME/.local/bin/fire` separately.

The required compatibility gate runs entirely in Docker on a pinned Arch Linux
base and uses Omarchy's official plugin validator:

```sh
make test-omarchy-docker
```

This verifies the build, manifest, frame protocol and process cleanup. The
plugin does not take over Omarchy's idle, lock or wake policy.

## Credits and licenses

The source code is available under the [MIT License](LICENSE).

The embedded fireplace frames are adapted from a video by **free video
library**, licensed under CC BY 3.0. Full attribution and transformation
details are recorded in [FIREPLACE_SOURCE.md](FIREPLACE_SOURCE.md). The MIT
License does not replace the CC BY 3.0 terms for those frames.
