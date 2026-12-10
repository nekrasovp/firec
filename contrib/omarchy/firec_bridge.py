#!/usr/bin/env python3
"""Run firec in a PTY and stream bounded, host-renderable JSON frames."""

from __future__ import annotations

import argparse
import errno
import fcntl
import json
import os
import pty
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import time
from pathlib import Path
from typing import Any


DEFAULT_COLUMNS = 96
DEFAULT_ROWS = 28
DEFAULT_FPS = 10
DEFAULT_FRAME_TIMEOUT_SECONDS = 5
MAX_CELLS = 12_000
MAX_LINE_BYTES = 512 * 1024
READ_SIZE = 1 << 20
MAX_SELECT_SECONDS = 0.05


def xterm_color(index: int) -> tuple[int, int, int]:
    """Return the RGB value of a valid xterm-256 colour."""
    if not 0 <= index <= 255:
        return 255, 255, 255
    base = (
        (0, 0, 0),
        (128, 0, 0),
        (0, 128, 0),
        (128, 128, 0),
        (0, 0, 128),
        (128, 0, 128),
        (0, 128, 128),
        (192, 192, 192),
        (128, 128, 128),
        (255, 0, 0),
        (0, 255, 0),
        (255, 255, 0),
        (0, 0, 255),
        (255, 0, 255),
        (0, 255, 255),
        (255, 255, 255),
    )
    if index < 16:
        return base[index]
    if index < 232:
        levels = (0, 95, 135, 175, 215, 255)
        offset = index - 16
        return (
            levels[offset // 36],
            levels[(offset // 6) % 6],
            levels[offset % 6],
        )
    gray = 8 + (index - 232) * 10
    return gray, gray, gray


def color_hex(color: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*color)


class Terminal:
    """Minimal ANSI terminal covering only sequences emitted by firec."""

    def __init__(self, columns: int, rows: int) -> None:
        self.columns = columns
        self.rows = rows
        self.characters = [[" "] * columns for _ in range(rows)]
        self.foreground = [[(255, 255, 255)] * columns for _ in range(rows)]
        self.background = [[(0, 0, 0)] * columns for _ in range(rows)]
        self.row = 0
        self.column = 0
        self.current_foreground = (255, 255, 255)
        self.current_background = (0, 0, 0)
        self.pending = bytearray()
        self.dirty = False
        self.completed_rows: set[int] = set()
        self.completed_data: list[list[dict[str, str]]] | None = None

    def clear(self) -> None:
        for row in range(self.rows):
            self.characters[row] = [" "] * self.columns
            self.foreground[row] = [(255, 255, 255)] * self.columns
            self.background[row] = [(0, 0, 0)] * self.columns
        self.dirty = True
        self.completed_rows.clear()

    def mark_row_complete(self) -> None:
        self.completed_rows.add(self.row)
        if len(self.completed_rows) == self.rows:
            self.completed_data = self.encode_rows()
            self.completed_rows.clear()

    def apply_sgr(self, parameters: list[int]) -> None:
        if not parameters:
            parameters = [0]
        index = 0
        while index < len(parameters):
            value = parameters[index]
            if value == 0:
                self.current_foreground = (255, 255, 255)
                self.current_background = (0, 0, 0)
                index += 1
                continue
            if value in (38, 48) and index + 2 < len(parameters):
                target = value
                mode = parameters[index + 1]
                if mode == 2 and index + 4 < len(parameters):
                    channels = parameters[index + 2 : index + 5]
                    if all(0 <= channel <= 255 for channel in channels):
                        color = tuple(channels)
                    else:
                        color = (255, 255, 255)
                    index += 5
                elif mode == 5:
                    color = xterm_color(parameters[index + 2])
                    index += 3
                else:
                    index += 1
                    continue
                if target == 38:
                    self.current_foreground = color
                else:
                    self.current_background = color
                continue
            index += 1

    @staticmethod
    def _values(parameters: bytes) -> list[int]:
        text = parameters.decode("ascii", errors="ignore").lstrip("?")
        values: list[int] = []
        for part in text.split(";"):
            try:
                values.append(int(part) if part else 0)
            except ValueError:
                values.append(0)
        return values

    def apply_control(self, parameters: bytes, command: int) -> None:
        values = self._values(parameters)
        if command in (ord("H"), ord("f")):
            row = values[0] if values and values[0] else 1
            column = values[1] if len(values) > 1 and values[1] else 1
            self.row = min(max(row - 1, 0), self.rows - 1)
            self.column = min(max(column - 1, 0), self.columns - 1)
        elif command == ord("J") and values and values[0] == 2:
            self.clear()
            self.row = 0
            self.column = 0
        elif command == ord("K"):
            for column in range(self.column, self.columns):
                self.characters[self.row][column] = " "
                self.foreground[self.row][column] = self.current_foreground
                self.background[self.row][column] = self.current_background
            self.dirty = True
        elif command == ord("m"):
            self.apply_sgr(values)

    def feed(self, data: bytes) -> None:
        self.pending.extend(data)
        position = 0
        while position < len(self.pending):
            byte = self.pending[position]
            if byte == 0x1B:
                if position + 1 >= len(self.pending):
                    break
                if self.pending[position + 1] != ord("["):
                    if self.pending[position + 1] in (ord("("), ord(")")):
                        if position + 2 >= len(self.pending):
                            break
                        position += 3
                    else:
                        position += 2
                    continue
                end = position + 2
                while end < len(self.pending) and not 0x40 <= self.pending[end] <= 0x7E:
                    end += 1
                if end == len(self.pending):
                    break
                self.apply_control(bytes(self.pending[position + 2 : end]), self.pending[end])
                position = end + 1
                continue
            if byte == 0x0D:
                self.column = 0
            elif byte == 0x0A:
                self.row = min(self.row + 1, self.rows - 1)
            elif 0x20 <= byte <= 0x7E and self.column < self.columns:
                self.characters[self.row][self.column] = chr(byte)
                self.foreground[self.row][self.column] = self.current_foreground
                self.background[self.row][self.column] = self.current_background
                self.column += 1
                self.dirty = True
                if self.column == self.columns:
                    self.mark_row_complete()
            position += 1
        del self.pending[:position]
        if len(self.pending) > 1024:
            raise RuntimeError("firec emitted an overlong ANSI control sequence")

    def encode_rows(self) -> list[list[dict[str, str]]]:
        encoded_rows: list[list[dict[str, str]]] = []
        for row in range(self.rows):
            runs: list[dict[str, str]] = []
            start = 0
            while start < self.columns:
                foreground = self.foreground[row][start]
                background = self.background[row][start]
                end = start + 1
                while (
                    end < self.columns
                    and self.foreground[row][end] == foreground
                    and self.background[row][end] == background
                ):
                    end += 1
                runs.append(
                    {
                        "t": "".join(self.characters[row][start:end]),
                        "f": color_hex(foreground),
                        "b": color_hex(background),
                    }
                )
                start = end
            encoded_rows.append(runs)
        return encoded_rows

    def take_completed_data(self) -> list[list[dict[str, str]]] | None:
        data = self.completed_data
        self.completed_data = None
        return data

    def frame(
        self,
        sequence: int,
        data: list[list[dict[str, str]]] | None = None,
    ) -> dict[str, Any]:
        return {
            "v": 1,
            "type": "frame",
            "seq": sequence,
            "cols": self.columns,
            "rows": self.rows,
            "data": data if data is not None else self.encode_rows(),
        }


def bounded_int(value: str, minimum: int, maximum: int, name: str) -> int:
    try:
        result = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{name} must be an integer") from error
    if not minimum <= result <= maximum:
        raise argparse.ArgumentTypeError(f"{name} must be between {minimum} and {maximum}")
    return result


def resolve_binary(value: str) -> Path:
    candidate = shutil.which(value) if "/" not in value else value
    if not candidate:
        raise FileNotFoundError(f"firec binary not found: {value}")
    try:
        path = Path(candidate).expanduser().resolve(strict=True)
    except FileNotFoundError as error:
        raise FileNotFoundError(f"firec binary not found: {value}") from error
    if not path.is_file() or not os.access(path, os.X_OK):
        raise PermissionError(f"firec binary is not an executable regular file: {path}")
    return path


def write_message(message: dict[str, Any]) -> None:
    payload = json.dumps(message, ensure_ascii=True, separators=(",", ":"))
    encoded = payload.encode("utf-8")
    if len(encoded) > MAX_LINE_BYTES:
        raise RuntimeError(f"frame exceeds protocol limit of {MAX_LINE_BYTES} bytes")
    sys.stdout.write(payload + "\n")
    sys.stdout.flush()


def read_wait_timeout(
    now: float,
    next_frame: float,
    frame_deadline: float,
    has_pending_frame: bool,
) -> float:
    """Return a bounded blocking wait for renderer input."""
    deadline = next_frame if has_pending_frame else frame_deadline
    return min(MAX_SELECT_SECONDS, max(0.0, deadline - now))


def terminate_child(process: subprocess.Popen[bytes], grace_seconds: float = 2.0) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + grace_seconds
    while process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.02)
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        pass


def run(args: argparse.Namespace) -> int:
    if args.columns * args.rows > MAX_CELLS:
        raise ValueError(f"grid exceeds the {MAX_CELLS}-cell limit")
    binary = resolve_binary(args.binary)
    terminal = Terminal(args.columns, args.rows)
    master, slave = pty.openpty()
    fcntl.ioctl(
        slave,
        termios.TIOCSWINSZ,
        struct.pack("HHHH", args.rows, args.columns, 0, 0),
    )
    environment = os.environ.copy()
    environment["TERM"] = "xterm-256color"
    command = [str(binary), "--shellsaver"]
    if args.seconds:
        command.extend(["--seconds", str(args.seconds)])
    process = subprocess.Popen(
        command,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
        env=environment,
        start_new_session=True,
    )
    os.close(slave)
    os.set_blocking(master, False)

    stopping = False

    def request_stop(_signal_number: int, _frame: Any) -> None:
        nonlocal stopping
        stopping = True

    previous_handlers = {
        signum: signal.signal(signum, request_stop)
        for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    }
    interval = 1.0 / args.fps
    next_frame = time.monotonic()
    frame_deadline = next_frame + args.frame_timeout
    sequence = 0
    pending_frame: list[list[dict[str, str]]] | None = None
    ready_sent = False
    try:
        while not stopping:
            now = time.monotonic()
            if pending_frame is None and now >= frame_deadline:
                phase = "startup" if not ready_sent else "frame-stall"
                raise RuntimeError(
                    f"renderer {phase} timeout: no complete frame for "
                    f"{args.frame_timeout} seconds"
                )
            timeout = read_wait_timeout(
                now,
                next_frame,
                frame_deadline,
                pending_frame is not None,
            )
            readable, _, _ = select.select([master], [], [], timeout)
            if readable:
                try:
                    data = os.read(master, READ_SIZE)
                    if data:
                        terminal.feed(data)
                        completed = terminal.take_completed_data()
                        if completed is not None:
                            pending_frame = completed
                            frame_deadline = time.monotonic() + args.frame_timeout
                            if not ready_sent:
                                write_message(
                                    {
                                        "v": 1,
                                        "type": "ready",
                                        "pid": process.pid,
                                        "cols": args.columns,
                                        "rows": args.rows,
                                        "fps": args.fps,
                                    }
                                )
                                ready_sent = True
                except BlockingIOError:
                    pass
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
            now = time.monotonic()
            if pending_frame is not None and now >= next_frame:
                sequence += 1
                write_message(terminal.frame(sequence, pending_frame))
                pending_frame = None
                next_frame = now + interval
            if process.poll() is not None:
                if pending_frame is not None:
                    sequence += 1
                    write_message(terminal.frame(sequence, pending_frame))
                return process.returncode or 0
        return 0
    except BrokenPipeError:
        return 0
    finally:
        terminate_child(process)
        os.close(master)
        for signum, previous in previous_handlers.items():
            signal.signal(signum, previous)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--binary",
        default=os.environ.get("FIREC_BIN", "fire"),
        help="firec executable path or command name (default: FIREC_BIN or fire)",
    )
    parser.add_argument(
        "--columns",
        type=lambda value: bounded_int(value, 16, 240, "columns"),
        default=DEFAULT_COLUMNS,
    )
    parser.add_argument(
        "--rows",
        type=lambda value: bounded_int(value, 8, 120, "rows"),
        default=DEFAULT_ROWS,
    )
    parser.add_argument(
        "--fps",
        type=lambda value: bounded_int(value, 1, 30, "fps"),
        default=DEFAULT_FPS,
    )
    parser.add_argument(
        "--frame-timeout",
        type=lambda value: bounded_int(value, 1, 60, "frame timeout"),
        default=DEFAULT_FRAME_TIMEOUT_SECONDS,
        help="stop after this many seconds without a complete frame",
    )
    parser.add_argument(
        "--seconds",
        type=lambda value: bounded_int(value, 1, 86_400, "seconds"),
        default=0,
        help="optional lifetime used by tests and previews",
    )
    return parser.parse_args(argv)


def main() -> int:
    try:
        return run(parse_args())
    except (FileNotFoundError, PermissionError, ValueError, RuntimeError) as error:
        print(f"firec-bridge: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
