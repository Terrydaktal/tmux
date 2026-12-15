import base64
import subprocess
import sys
from pathlib import Path

import pytest


def test_short_right_edge_erase_keeps_native_copy_of_shell_continuation(backend):
    width = 85
    command = "printf " + "x" * (width - 2 - len("printf ") - 2) + " \\"
    next_line = "  continuation-marker"
    source = (command + "\n" + next_line).encode()
    wrapped = ("z" * (width - 2) + "  " + "soft-wrap-marker").encode()
    subprocess.run(
        [*backend.prefix, "-f", "/dev/null", "new-session", "-d", "-s", "test",
         "-x", str(width), "-y", "10", "--", sys.executable, "-c",
         "import sys, time; print(sys.argv[1], flush=True); time.sleep(30)",
         (source + b"\n" + wrapped).decode()],
        env=backend.env, timeout=5, check=True, stdin=subprocess.DEVNULL,
    )
    backend.run("set-option", "-g", "status", "off")
    app = backend.attach("vte", existing=True, cols=width, rows=10)
    try:
        state = app.until(lambda state: b"soft-wrap-marker" in state["text"])
        backing = backend.run("capture-pane", "-pJ", "-t", "=test:.").stdout
        assert source in backing
        assert source in state["text"]
        assert wrapped in backing
        assert wrapped in state["text"]
    finally:
        app.close()


@pytest.mark.parametrize(
    "table,key",
    [
        ("root", "WheelUpPane"),
        ("copy-mode", "WheelUpPane"),
        ("copy-mode", "WheelDownPane"),
    ],
)
def test_history_wheel_bindings_request_a_complete_frame(backend, table, key):
    app = backend.attach()
    try:
        app.until(lambda state: b"READY" in state["screen"])
        bindings = backend.run("list-keys", "-T", table).stdout.splitlines()
        binding = next(line for line in bindings if key.encode() in line.split())
        assert b"refresh-client" in binding
        assert b"-N 5" in binding
        if table == "root":
            assert b"mouse_any_flag" in binding
            assert b"send-keys -M" in binding
    finally:
        app.close()


def visible_rows(data):
    return [line.rstrip() for line in data.decode().splitlines()]


def emulator_rows(state, kind):
    if kind == "termux":
        return [base64.b64decode(row).decode().rstrip() for row in state["lines"]]
    # VTE joins soft wraps. Split these single-cell ASCII fixtures back into
    # physical rows before comparing with capture-pane (without -J).
    width = state["cols"]
    return [
        line[start : start + width].rstrip()
        for line in state["screen"].decode().splitlines()
        for start in range(0, max(1, len(line)), width)
    ]


@pytest.mark.parametrize("kind", ["vte", "termux"])
def test_one_wheel_tick_keeps_visible_live_rows_current_without_moving(backend, kind):
    app = backend.attach(kind)
    try:
        app.until(lambda state: b"READY" in state["screen"])
        tty = Path(backend.field("pane_tty").decode())

        def write(output):
            with tty.open("wb", buffering=0) as sink:
                sink.write(output)

        write(b"pad\r\n" * 48 + b"\x1b[8;1HWORKING 10s")
        app.until(lambda state: b"WORKING 10s" in state["screen"])
        app.send(b"\x1b[<64;2;8M")
        app.until(lambda state: backend.field("scroll_position") == b"5")
        history = backend.field("history_size")
        old = emulator_rows(app.term.state, kind)

        write(b"\x1b[?2026h\x1b[8;1HWORKING 11s")
        assert b"WORKING 11s" not in app.pump(0.1)["screen"]
        write(b"\x1b[?2026l")
        new = app.until(lambda state: b"WORKING 11s" in state["screen"])
        assert emulator_rows(new, kind) == [
            line.replace("WORKING 10s", "WORKING 11s") for line in old
        ]
        assert backend.field("scroll_position") == b"5"
        assert backend.field("history_size") == history

        backend.run("send-keys", "-X", "begin-selection")
        assert backend.field("selection_active") == b"1"
        write(b"\x1b[8;1HWORKING 12s")
        assert b"WORKING 11s" in app.pump(0.1)["screen"]
        backend.run("send-keys", "-X", "select-range", "0", "12", "11", "12")
        assert backend.field("selection_present") == b"1"
        write(b"\x1b[8;1HWORKING 13s")
        assert b"WORKING 11s" in app.pump(0.1)["screen"]
        assert backend.field("scroll_position") == b"5"
    finally:
        app.close()


@pytest.mark.parametrize("kind", ["vte", "termux"])
def test_fast_styled_history_scroll_matches_the_stored_viewport(backend, kind):
    app = backend.attach(kind, cols=137, rows=66)
    try:
        app.until(lambda state: b"READY" in state["screen"])
        app.send(b"C")
        app.until(lambda state: b"COLORED-HISTORY-END" in state["screen"])
        for _ in range(12):
            for direction, count in [(64, 12), (65, 8)]:
                app.send(f"\x1b[<{direction};2;8M".encode() * count)
                app.pump(0.15)
                assert backend.field("pane_in_mode") == b"1"
                offset = int(backend.field("scroll_position"))
                # Mode capture exposes the backing grid, not its scrolled viewport.
                expected = backend.run(
                    "capture-pane",
                    "-p",
                    "-M",
                    "-S",
                    str(-offset),
                    "-E",
                    str(65 - offset),
                    "-t",
                    "=test:.",
                ).stdout
                app.until(
                    lambda state, expected=expected: (
                        emulator_rows(state, kind) == visible_rows(expected)
                    ),
                    timeout=1,
                )
        position = backend.field("scroll_position")
        app.send(b"\x1b[<0;2;5M\x1b[<32;12;5M\x1b[<0;12;5m")
        app.until(lambda state: backend.field("selection_present") == b"1")
        assert backend.field("scroll_position") == position
        assert backend.field("pane_in_mode") == b"1"
    finally:
        app.close()
