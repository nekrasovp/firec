#!/usr/bin/env python3
"""Unit and PTY integration tests for the Omarchy firec frame bridge."""

from __future__ import annotations

import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BRIDGE_PATH = ROOT / "contrib" / "omarchy" / "firec_bridge.py"
PLUGIN_DIR = ROOT / "contrib" / "omarchy"
MANIFEST_PATH = ROOT / "manifest.json"
FAKE_RENDERER_PATH = ROOT / "tests" / "fixtures" / "fake_omarchy_renderer.py"
PROCESS_START_TIMEOUT = 10.0


def fail(message: str) -> None:
    raise AssertionError(message)


def load_bridge():
    spec = importlib.util.spec_from_file_location("firec_bridge", BRIDGE_PATH)
    if spec is None or spec.loader is None:
        fail("could not load firec_bridge.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_parser(module) -> None:
    terminal = module.Terminal(4, 2)
    terminal.feed(b"\x1b[2J\x1b[1;1H\x1b[38;2;255;64;0mAB")
    terminal.feed(b"\x1b[48;5;16m\x1b[2;2H\x1b[38;5;46mC")
    frame = terminal.frame(7)
    if frame["v"] != 1 or frame["seq"] != 7:
        fail("parser produced an invalid protocol envelope")
    if frame["cols"] != 4 or frame["rows"] != 2 or len(frame["data"]) != 2:
        fail("parser produced invalid frame geometry")
    first_row = "".join(run["t"] for run in frame["data"][0])
    second_row = "".join(run["t"] for run in frame["data"][1])
    if first_row != "AB  " or second_row != " C  ":
        fail(f"parser lost terminal cells: {first_row!r} / {second_row!r}")
    colors = {run["f"] for row in frame["data"] for run in row}
    if "#ff4000" not in colors or "#00ff00" not in colors:
        fail(f"parser lost truecolor/xterm colours: {colors}")

    complete = module.Terminal(2, 2)
    complete.feed(b"\x1b[1;1HAA\x1b[2;1H")
    if complete.take_completed_data() is not None:
        fail("parser published a partial terminal frame")
    complete.feed(b"BB")
    completed_data = complete.take_completed_data()
    if completed_data is None:
        fail("parser did not publish a complete terminal frame")
    completed_text = "".join(run["t"] for row in completed_data for run in row)
    if completed_text != "AABB":
        fail(f"complete frame snapshot is invalid: {completed_text!r}")


def test_read_wait_timeout(module) -> None:
    timeout = module.read_wait_timeout(
        now=10.0,
        next_frame=9.0,
        frame_deadline=15.0,
        has_pending_frame=False,
    )
    if not 0.0 < timeout <= module.MAX_SELECT_SECONDS:
        fail(f"stalled renderer wait became non-blocking: {timeout}")


def test_plugin_boundary() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if manifest.get("id") != "io.github.nekrasovp.firec":
        fail("plugin id must match the canonical GitHub repository owner")
    if manifest.get("kinds") != ["service"]:
        fail("spike must remain a service-only plugin")
    if manifest.get("firec", {}).get("mode") != "manual-preview":
        fail("plugin must preserve the manual-preview lifecycle contract")
    if manifest.get("entryPoints", {}).get("service") != "contrib/omarchy/Service.qml":
        fail("repository-root manifest must expose the nested service entry point")
    if manifest.get("firec", {}).get("binary") != "external-path-dependency":
        fail("manifest must disclose the external fire binary dependency")

    service = (PLUGIN_DIR / "Service.qml").read_text(encoding="utf-8")
    for forbidden in (
        "IdleMonitor",
        "omarchy-launch-screensaver",
        "omarchy-system-lock",
        "/usr/lib/omarchy-screensaver",
        'command: ["bash"',
        'command: ["pkill"',
    ):
        if forbidden in service:
            fail(f"manual plugin crossed the host-policy boundary: {forbidden}")
    for required in (
        'WlrLayershell.namespace: "org.firec.screensaver"',
        'pluginId: "io.github.nekrasovp.firec"',
        'target: "firec"',
        '"--binary", root.fireBinary',
        'pluginDir + "/contrib/omarchy/firec_bridge.py"',
        "property bool starting: false",
        'message.type === "ready"',
        '"--frame-timeout", String(root.rendererFrameTimeout)',
    ):
        if required not in service:
            fail(f"plugin boundary marker is missing: {required}")


def start_bridge(executable: Path, seconds: int) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [
            sys.executable,
            str(BRIDGE_PATH),
            "--binary",
            str(executable),
            "--columns",
            "48",
            "--rows",
            "14",
            "--fps",
            "5",
            "--seconds",
            str(seconds),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )


def stderr_text(process: subprocess.Popen[bytes]) -> str:
    if process.stderr is None:
        return ""
    return process.stderr.read().decode("utf-8", errors="replace")


def process_diagnostics(process: subprocess.Popen[bytes]) -> str:
    proc = Path("/proc") / str(process.pid)
    details = [f"pid={process.pid}", f"returncode={process.poll()}"]
    for name in ("wchan", "task/{}/children".format(process.pid)):
        try:
            value = (proc / name).read_text(encoding="utf-8").strip()
        except (FileNotFoundError, PermissionError, OSError):
            continue
        details.append(f"{name}={value or '<empty>'}")
    try:
        status = (proc / "status").read_text(encoding="utf-8")
    except (FileNotFoundError, PermissionError, OSError):
        pass
    else:
        for line in status.splitlines():
            if line.startswith(("State:", "Threads:")):
                details.append(line.replace("\t", " "))
    return ", ".join(details)


def read_message(process: subprocess.Popen[bytes], timeout: float) -> dict:
    if process.stdout is None:
        fail("bridge stdout was not captured")
    buffer = getattr(process, "_firec_stdout_buffer", None)
    if buffer is None:
        buffer = bytearray()
        setattr(process, "_firec_stdout_buffer", buffer)
    descriptor = process.stdout.fileno()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        newline = buffer.find(b"\n")
        if newline >= 0:
            line = bytes(buffer[:newline])
            del buffer[: newline + 1]
            return json.loads(line.decode("utf-8"))
        if process.poll() is not None:
            stderr = stderr_text(process)
            fail(f"bridge exited before a message: rc={process.returncode}, stderr={stderr}")
        import select

        readable, _, _ = select.select([descriptor], [], [], 0.05)
        if readable:
            chunk = os.read(descriptor, 64 * 1024)
            if chunk:
                buffer.extend(chunk)
    fail(f"timed out waiting for bridge output: {process_diagnostics(process)}")


def assert_process_gone(pid: int) -> None:
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.05)
    fail(f"firec child survived bridge shutdown: pid={pid}")


def test_live_frames(executable: Path) -> None:
    process = start_bridge(executable, 1)
    try:
        ready = read_message(process, PROCESS_START_TIMEOUT)
        if ready.get("type") != "ready" or not isinstance(ready.get("pid"), int):
            fail(f"bridge did not emit ready metadata: {ready}")
        frame = read_message(process, 3)
        while frame.get("type") != "frame":
            frame = read_message(process, 3)
        if frame.get("cols") != 48 or frame.get("rows") != 14:
            fail(f"bridge emitted unexpected geometry: {frame}")
        if any(sum(len(run["t"]) for run in row) != 48 for row in frame["data"]):
            fail("bridge published an incomplete live frame")
        text = "".join(run["t"] for row in frame["data"] for run in row)
        for metric in ("CPU", "RAM", "TEMP", "TIME"):
            if metric in text:
                fail(f"shellsaver bridge leaked monitoring data: {metric}")
        if not any(run["f"] != "#ffffff" for row in frame["data"] for run in row):
            fail("bridge frame contains no fireplace colours")
        _remaining_stdout, remaining_stderr = process.communicate(timeout=5)
        if process.returncode != 0:
            fail(
                f"timed bridge returned {process.returncode}: "
                f"{remaining_stderr.decode('utf-8', errors='replace')}"
            )
        assert_process_gone(ready["pid"])
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=2)


def test_signal_cleanup(executable: Path) -> None:
    process = start_bridge(executable, 30)
    try:
        ready = read_message(process, PROCESS_START_TIMEOUT)
        if ready.get("type") != "ready":
            fail(f"bridge did not start: {ready}")
        process.send_signal(signal.SIGTERM)
        process.wait(timeout=5)
        if process.returncode != 0:
            stderr = stderr_text(process)
            fail(f"signalled bridge returned {process.returncode}: {stderr}")
        assert_process_gone(ready["pid"])
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=2)


def test_stalled_renderer_timeout() -> None:
    with tempfile.TemporaryDirectory(prefix="firec-stalled-renderer-") as directory:
        temporary = Path(directory)
        pid_file = temporary / "renderer.pid"
        environment = os.environ.copy()
        environment["FIREC_TEST_PID_FILE"] = str(pid_file)
        environment["FIREC_TEST_RENDERER_MODE"] = "startup-stall"
        started = time.monotonic()
        process = subprocess.Popen(
            [
                sys.executable,
                str(BRIDGE_PATH),
                "--binary",
                str(FAKE_RENDERER_PATH),
                "--columns",
                "16",
                "--rows",
                "8",
                "--fps",
                "10",
                "--frame-timeout",
                "1",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=environment,
            start_new_session=True,
        )
        try:
            stdout, stderr = process.communicate(timeout=5)
            elapsed = time.monotonic() - started
            if process.returncode != 2:
                fail(
                    f"stalled bridge returned {process.returncode}: "
                    f"{stderr.decode('utf-8', errors='replace')}"
                )
            if stdout:
                fail(f"bridge activated overlay before the first complete frame: {stdout!r}")
            error = stderr.decode("utf-8", errors="replace")
            if "renderer startup timeout" not in error:
                fail(f"stalled bridge returned an unexpected error: {error!r}")
            if not 0.75 <= elapsed <= 4.0:
                fail(f"renderer timeout was not bounded: {elapsed:.3f}s")
            child_pid = int(pid_file.read_text(encoding="utf-8"))
            assert_process_gone(child_pid)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=2)


def test_post_start_frame_stall_timeout() -> None:
    with tempfile.TemporaryDirectory(prefix="firec-frame-stall-") as directory:
        temporary = Path(directory)
        pid_file = temporary / "renderer.pid"
        environment = os.environ.copy()
        environment["FIREC_TEST_PID_FILE"] = str(pid_file)
        environment["FIREC_TEST_RENDERER_MODE"] = "frame-stall"
        process = subprocess.Popen(
            [
                sys.executable,
                str(BRIDGE_PATH),
                "--binary",
                str(FAKE_RENDERER_PATH),
                "--columns",
                "16",
                "--rows",
                "8",
                "--fps",
                "10",
                "--frame-timeout",
                "1",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=environment,
            start_new_session=True,
        )
        try:
            stdout, stderr = process.communicate(timeout=5)
            messages = [json.loads(line) for line in stdout.splitlines()]
            if [message.get("type") for message in messages] != ["ready", "frame"]:
                fail(f"bridge did not publish exactly one complete startup frame: {messages}")
            if process.returncode != 2:
                fail(
                    f"frame-stalled bridge returned {process.returncode}: "
                    f"{stderr.decode('utf-8', errors='replace')}"
                )
            error = stderr.decode("utf-8", errors="replace")
            if "renderer frame-stall timeout" not in error:
                fail(f"frame-stalled bridge returned an unexpected error: {error!r}")
            child_pid = int(pid_file.read_text(encoding="utf-8"))
            assert_process_gone(child_pid)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=2)


def test_invalid_binary() -> None:
    result = subprocess.run(
        [sys.executable, str(BRIDGE_PATH), "--binary", "/definitely/missing/fire"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 2 or "binary not found" not in result.stderr:
        fail(f"missing binary contract changed: rc={result.returncode}, stderr={result.stderr!r}")


def main() -> None:
    executable = Path(sys.argv[1] if len(sys.argv) > 1 else "./fire").resolve()
    module = load_bridge()
    test_parser(module)
    test_read_wait_timeout(module)
    test_plugin_boundary()
    test_invalid_binary()
    test_live_frames(executable)
    test_signal_cleanup(executable)
    test_stalled_renderer_timeout()
    test_post_start_frame_stall_timeout()
    print("omarchy bridge tests: OK")


if __name__ == "__main__":
    main()
