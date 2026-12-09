# firec for Omarchy — experimental plugin

This is an **experimental manual preview**, not a released plugin. The firec
repository itself is the plugin: its root `manifest.json` points to the service
in this directory. The service preserves the
canonical `fire --shellsaver` renderer by running it in a bounded PTY and drawing
the resulting cell frames on one native Wayland layer surface per output.

## Docker compatibility gate

The required acceptance gate runs in a pinned Arch Linux container and needs no
Omarchy installation:

```sh
make test-omarchy-docker
```

It builds `firec` with warnings as errors, exercises the real PTY/frame bridge,
checks child-process cleanup and validates the plugin with the official Omarchy
validator pinned to the revision documented in the technical design. The test
container runs under a minimal init/reaper, without network access, Linux
capabilities or a writable root filesystem.

## Installation contract

The plugin intentionally has no install hook and does not download or execute a
binary from the network. Install `fire` into `PATH` from a trusted checkout,
then add the repository through Omarchy:

```sh
make
make install PREFIX="$HOME/.local"
command -v fire
omarchy plugin add https://github.com/nekrasovp/firec.git --enable
```

`FIREC_BIN` can point at an explicit executable for development. If neither it
nor `fire` resolves to an executable, startup fails before mapping the overlay
and `omarchy-shell firec status` reports the bridge error.

Remove the plugin with:

```sh
omarchy plugin remove io.github.nekrasovp.firec
```

The standalone `fire` executable is intentionally left in place.

Start, inspect and stop the preview through the plugin IPC target:

```sh
omarchy-shell firec start
omarchy-shell firec status
omarchy-shell firec stop
```

Any keyboard or pointer input stops the preview.

## Deliberate boundary

The spike does **not** take over Omarchy's idle service and does not replace or
terminate `/usr/lib/omarchy-screensaver/omarchy-screensaver`. Lock, wake,
inhibitors and idle deadlines remain entirely owned by Omarchy. Idle takeover
is outside this integration.
