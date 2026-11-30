"""Indexed colour identity must survive a real client PTY round trip."""

import re
import sys

import pytest


@pytest.mark.parametrize("channel", [38, 48])
@pytest.mark.parametrize("bold", [False, True])
def test_indexed_ansi_palette_is_not_rewritten_as_legacy_sgr(backend, channel, bold):
    app = backend.attach("vte")
    try:
        app.until(lambda state: b"READY" in state["text"])
        backend.run("set-option", "-g", "status", "off")
        app.pump(0.1)
        app.wire.clear()
        payload = (
            "".join(
                f"\x1b[{1 if bold else 0};{channel};5;{index}mINDEX-{index:02d}\x1b[0m\r\n"
                for index in range(16)
            )
            + "\x1b[36mLEGACY-CYAN\x1b[0m\r\nINDEX-END\r\n"
        )
        backend.run(
            "respawn-pane",
            "-k",
            "-t",
            "=test:.",
            sys.executable,
            "-c",
            "import time;time.sleep(.2);print("
            + repr(payload)
            + ",end='',flush=True);time.sleep(30)",
        )
        app.until(lambda state: b"INDEX-END" in state["text"])
        sgr = re.findall(rb"\x1b\[([0-9;:]*)m", bytes(app.wire))
        for index in range(16):
            expected = f"{channel};5;{index}".encode()
            assert expected in sgr, (channel, bold, index, sgr)
        assert b"36" in sgr, "Legacy ANSI output should retain its original semantics"
    finally:
        app.close()


def test_low_colour_client_does_not_receive_indexed_colour_sequences(backend):
    backend.env["TERM"] = "vt100"
    app = backend.attach("vte")
    try:
        app.until(lambda state: b"READY" in state["text"])
        app.wire.clear()
        payload = "\x1b[1;38;5;6mLOW-COLOUR-READY\x1b[0m\r\n"
        backend.run(
            "respawn-pane",
            "-k",
            "-t",
            "=test:.",
            sys.executable,
            "-c",
            "import time;time.sleep(.2);print("
            + repr(payload)
            + ",end='',flush=True);time.sleep(30)",
        )
        app.until(lambda state: b"LOW-COLOUR-READY" in state["text"])
        assert not re.search(rb"\x1b\[(?:38|48);5;", bytes(app.wire))
    finally:
        app.close()
