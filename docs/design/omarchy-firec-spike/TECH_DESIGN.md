# firec Omarchy 4.6 integration spike

Status: **Ready for experimental branch publication**
Scope: `firec` only; no marketplace submission, idle takeover, public release, or
external repository mutation.
Requirements source: owner-approved implementation plan and
[`firec #2`](https://github.com/nekrasovp/firec/issues/2). Issue #2 is research
context, not authorization to publish or to implement the candidate portable
profile.

## 1. Outcome and decision

The first Omarchy increment is a **manual service-plugin preview**. It preserves
the canonical video-derived C fireplace by running `fire --shellsaver` in a
bounded pseudo-terminal. A small Python bridge converts only firec's known ANSI
output into versioned JSON cell frames. The Omarchy QML service draws those
frames on one native `wlr-layer-shell` surface per output.

Omarchy remains the sole owner of idle detection, lock, wake and inhibitor
policy. This increment neither replaces nor terminates the stock screensaver.
Idle takeover is outside the accepted Docker-only integration scope.

```text
manual IPC: omarchy-shell firec start/stop/status
                    |
                    v
        third-party Service.qml (omarchy-shell)
          |                         |
          | Process + JSONL         +-- PanelWindow per output
          v                                (layer-shell overlay)
     firec_bridge.py ----------------------> Canvas cell renderer
          |
          | bounded PTY, no shell interpolation
          v
     fire --shellsaver

Omarchy idle/lock/wake/inhibitors remain outside this path.
```

## 2. Verified upstream baseline

The spike was designed against these exact local snapshots:

| Component | Revision | Relevant contract |
|---|---|---|
| firec | `4c3a2004edcf336ba75e16f33bed7b15093bf829` | `fire --shellsaver` owns TTY lifecycle and excludes monitoring |
| Omarchy `quattro` | `7efcaf1359c8d35720708692a5b4d3c2297a2489` | schema-v1 third-party plugins; service loading; Quickshell layer surfaces; idle service owns lock deadline |
| `omacom/omarchy-screensaver` | `b3026b63999908bf424eae62194aa95df5e4d24c` | native Wayland overlay, one surface per output; no external executable-renderer provider hook |
| accepted ANSI plugin 2.0.1 | `bf89aa43b4b5268f8f587f590db3fb77fe2af51d` | service plugins can implement layer surfaces, but safe idle takeover is materially more complex than rendering |

Important correction to the older research ledger: current Omarchy 4.6 uses a
native Wayland screensaver, not a terminal-window renderer. Its stock binary
accepts text input for its own effects but exposes no process/frame adapter for
an external animated renderer.

## 3. Requirements and non-goals

### In scope

- Reuse the canonical C animation; no second fireplace implementation.
- Use Omarchy's supported schema-v1 third-party plugin boundary.
- Draw one fullscreen layer surface per current output.
- Stop on keyboard, pointer button, wheel or pointer motion.
- Bound frame rate, grid dimensions, frame size and parser input.
- Leave lock, wake, idle and inhibitor semantics unchanged.
- Provide local validation and repeatable tests.

### Out of scope for this increment

- Automatic idle activation or replacement of the stock screensaver.
- Lock/authentication behavior.
- Marketplace publication, new public repository, tag or release.
- A neutral terminal-screensaver specification.
- Configuration UI, presets, network access or downloaded assets.
- `mandalac`; it can reuse the compatibility boundary as a separate increment.

## 4. Component design

### 4.1 Canonical renderer

`fire --shellsaver` remains unchanged. It sees an interactive PTY of `96x28`,
uses the existing frame data and colour/intensity logic, reads no CPU/RAM/time or
temperature data, and exits on input, timeout or handled signals.

The fixed logical grid prevents renderer work from scaling with HiDPI pixel
count. The QML layer scales cells per output while preserving a terminal-like
character aspect ratio.

### 4.2 PTY/frame bridge

`firec_bridge.py` is standard-library-only and performs four bounded operations:

1. resolve an explicit executable without a shell;
2. launch `fire --shellsaver` in its own PTY/session;
3. parse the cursor, clear-screen and colour sequences emitted by firec;
4. snapshot only after every logical row is complete, then emit newline-delimited
   protocol-v1 messages at no more than 10 FPS.

The bridge accepts no scene text or network input. Its ANSI parser is deliberately
not a general terminal emulator. Unsupported control sequences are ignored;
overlong incomplete controls are rejected.

Frame envelope:

```json
{
  "v": 1,
  "type": "frame",
  "seq": 42,
  "cols": 96,
  "rows": 28,
  "data": [
    [{"t": " ... ", "f": "#ff8700", "b": "#000000"}]
  ]
}
```

Rows contain colour runs covering the logical row from left to right. Limits:

- columns: `16..240`;
- rows: `8..120`;
- total cells: at most `12,000`;
- bridge output: at most `512 KiB` per JSON line;
- FPS: `1..30`, default `10`;
- firec subprocess shutdown grace: 2 seconds, then process-group kill.

### 4.3 Omarchy service

The repository-root `manifest.json` declares only `kind: service`, points to
`contrib/omarchy/Service.qml` and exposes a narrow IPC target:

- `omarchy-shell firec start`;
- `omarchy-shell firec stop`;
- `omarchy-shell firec status`.

On start it maps a black overlay on every `Quickshell.screens` entry, starts the
bridge as an argv array, parses bounded JSON lines and repaints a `Canvas`. The
same logical frame is rendered independently at each output's size. No terminal
window is opened, so there is no application window focus/fullscreen transition.

Input is armed 500 ms after mapping to avoid dismissing on the mapping event
itself. Thereafter keyboard and pointer input terminate the bridge and unmap all
plugin surfaces. Surface namespace: `org.firec.screensaver`.

### 4.4 Process ownership

The QML `Process` owns the bridge; the bridge owns the firec process group. On
plugin stop/destruction, QML stops the bridge, which forwards termination and
waits for firec. Tests assert that the child does not survive normal timeout or
bridge termination.

The plugin never uses `pkill`, process-name matching, shell interpolation,
systemd units, `sudo`, or writes to Omarchy configuration.

## 5. Lifecycle flows

### Start

1. IPC rejects a duplicate start.
2. QML launches `/usr/bin/python3 firec_bridge.py ...` without mapping a surface.
3. Bridge resolves `FIREC_BIN` or `fire`, opens the PTY and launches canonical
   shellsaver mode.
4. Only the bridge `ready` message maps black layer surfaces for current outputs.
5. The first valid protocol frame replaces the black surface content.

### User input

1. A mapped surface receives keyboard or pointer input after the arm delay.
2. QML marks the stop as expected and stops the bridge.
3. Bridge terminates/reaps the firec process group.
4. QML unmaps every output surface.

### Failure

- Missing/non-executable firec: bridge exits with code 2 and a bounded stderr
  diagnostic before QML maps surfaces; `status` retains the error.
- Malformed/oversized protocol input: QML counts violations and stops after
  three malformed lines.
- Unexpected bridge exit: surfaces are unmapped and `status` exposes the last
  diagnostic.
- Monitor add/remove: `Variants` reconciles surfaces against
  `Quickshell.screens`.

## 6. Security, performance and operational constraints

- Third-party Omarchy QML is unsandboxed. The implementation therefore has no
  network code, install hook, privilege escalation, arbitrary command string or
  mutable configuration.
- Dynamic data is never bound to rich-text QML. It is parsed as bounded JSON and
  drawn as individual ASCII cells on Canvas.
- Fixed logical resolution caps both firec generation cost and QML paint work.
- 10 FPS matches the existing preview path and avoids the known failure mode of
  high-FPS screensavers heating multi-monitor/HiDPI machines.
- One bridge feeds all monitors; firec is not multiplied per output.

## 7. Alternatives considered

| Alternative | Decision | Reason |
|---|---|---|
| Fullscreen terminal per monitor | Rejected | Window mapping/focus can affect idle state, lock deadlines and multi-monitor behavior |
| Reimplement the fireplace in QML/ttfx | Rejected | Loses the visually accepted canonical animation and creates renderer drift |
| Feed firec to stock `omarchy-screensaver --input` | Rejected | The input is text for stock effects, not an executable/frame-provider interface |
| Duplicate Omarchy's idle monitor now | Deferred | Competes with host policy and requires real lock/inhibitor/failure evidence |
| Native C Wayland renderer | Production candidate | Lower per-frame serialization/Canvas overhead, but materially larger surface/lifecycle/security scope; decide only after profiling the spike |

## 8. Validation and acceptance

The required gate is `make test-omarchy-docker`. It builds a dedicated image
from a digest-pinned Arch Linux base, downloads the exact Omarchy validator
listed in section 2 with checksum verification, compiles as an unprivileged
user and executes the container without network access, Linux capabilities or
a writable root filesystem. Docker's minimal init is enabled so repeated PTY
process-group tests run under an explicit subreaper instead of `make` as PID 1.

Checks executed by the gate:

- ANSI parser truecolour/xterm-colour and cursor-position tests;
- live bridge-to-firec PTY frames with monitoring-exclusion assertion;
- bridge timeout and SIGTERM child-reaping tests;
- missing-binary failure contract;
- repository-root manifest and nested entry-point contract;
- upstream Omarchy manifest validator;
- C11 build with warnings treated as errors.

## 9. Rollout and rollback

The spike is reviewed from a local branch/clone. No commit, push or release is
part of this increment. The Docker gate is the accepted local review boundary.

To install the preview, install `fire` into `PATH`, run `omarchy plugin
add https://github.com/nekrasovp/firec.git --enable`, and invoke the IPC target
manually. Rollback is `omarchy plugin disable
io.github.nekrasovp.firec`; because the plugin owns no persistent state and
does not edit Omarchy policy, disabling it restores the prior state directly.

The existing `firec` repository is the distribution repository. Its root
manifest keeps discovery, installation traffic and stars on the canonical
project while nested entry points keep host-specific code under
`contrib/omarchy`. A dedicated plugin repository is unnecessary.

## 10. Open decisions

- The plugin deliberately depends on an installed `fire` executable and
  performs no network/install action. A separate Arch/AUR package can remove
  that manual prerequisite without expanding the unsandboxed QML trust surface.
- Idle takeover remains out of scope unless a new explicit design decision
  justifies reopening it.
- Marketplace metadata and Arch/AUR packaging remain publication decisions.
