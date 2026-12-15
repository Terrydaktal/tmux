import os
import re
from pathlib import Path

import pytest

from loopback_harness import Session
from terminal_harness import Attachment


COOKIE = "0123456789abcdef0123456789abcdef"
FRAME = re.compile(rb"\x1b\[200~tmux-quit:([0-9a-f]{32}):(\d+):(\d+):([ce])\x1b\[201~")


def test_explicit_quit_tracks_the_two_real_viewers(backend):
    desktop = backend.attach(kind="vte")
    try:
        desktop.until(lambda state: b"READY" in state["screen"])
        phone = backend.attach(existing=True)
        try:
            phone.until(lambda state: b"READY" in state["screen"])
            pane = backend.field("pane_id").decode()
            pid = backend.field("pane_pid").decode()
            command = ("pane-viewer-quit", "-t", pane)
            # A normal pane sends ordinary keystrokes with no registration.
            desktop.send(b"\r")
            desktop.until(lambda _: backend.received() == b"\r")
            assert backend.run(*command, "-r", COOKIE, "1", check=False).returncode != 0
            assert backend.run(*command, "-r", COOKIE, pid).stdout == b"ready\n"

            # Each Enter/Ctrl+C carries its own origin. Sending a real paste is unchanged.
            paste = b"\x1b[200~/exit\n\x1b[201~"
            desktop.send(paste)
            desktop.until(lambda _: backend.received() == b"\r" + paste)
            desktop.send(b"\x03")
            desktop.until(lambda _: len(FRAME.findall(backend.received())) == 1)
            phone.send(b"\r")
            phone.until(lambda _: len(FRAME.findall(backend.received())) == 2)
            desk, mobile = FRAME.findall(backend.received())
            assert desk[0] == mobile[0] == COOKIE.encode()
            assert desk[1] == mobile[1]
            assert desk[2] != mobile[2]
            assert (desk[3], mobile[3]) == (b"c", b"e")

            # Even though the phone typed most recently, quit from the desktop detaches only it.
            request = (*command, COOKIE, desk[1].decode(), desk[2].decode())
            assert backend.run(*request).stdout == b"detached\n"
            assert backend.run(*request, check=False).returncode != 0
            assert backend.run("list-clients", "-F", "#{client_pid}").stdout.split() == [
                str(phone.pid).encode()
            ]
            assert backend.field("pane_pid") == pid.encode()
            last = backend.run(*command, COOKIE, mobile[1].decode(), mobile[2].decode())
            assert last.stdout == b"last\n"
            assert backend.field("pane_pid") == pid.encode()  # Codex, not tmux, owns shutdown.
        finally:
            phone.close()
    finally:
        desktop.close()


def offline_codex(backend):
    codex = os.environ.get("TEST_CODEX")
    if not codex:
        pytest.skip("set TEST_CODEX to a rebuilt Codex binary for the cross-fork PTY test")
    path = Path(codex).resolve(strict=True)
    work = backend.socket.parent
    codex_home = work / "codex-home"
    codex_home.mkdir()
    (codex_home / "config.toml").write_text(
        'model = "gpt-6-sol"\nmodel_provider = "test"\n'
        'skip_update_check_on_startup = true\nanalytics.enabled = false\n'
        'features.daemon_auto_start = false\n'
        f'[projects."{work}"]\ntrust_level = "trusted"\n'
        '[model_providers.test]\nname = "Offline test"\n'
        'base_url = "http://127.0.0.1:1/v1"\nwire_api = "responses"\n'
        'requires_openai_auth = false\nsupports_websockets = false\n'
    )
    backend.env.update(
        CODEX_HOME=str(codex_home),
        PATH=str(backend.entrypoint.parent) + os.pathsep + backend.env["PATH"],
    )
    return [str(path), "--no-alt-screen"]


@pytest.mark.parametrize("phone_uses_ctrl_c", [False, True])
def test_codex_slash_exit_and_ctrl_c_over_two_viewers(backend, phone_uses_ctrl_c):
    argv = offline_codex(backend)
    backend.env["CODEX_TMUX_VIEWER_QUIT"] = "1"
    desktop = Attachment(
        backend,
        kind="vte",
        argv=backend.cli("new-session", "-s", "test", "--", *argv),
    )
    try:
        desktop.until(lambda state: b"Ask Codex" in state["screen"], timeout=20)
        pane_pid = backend.field("pane_pid")
        assert backend.field("E:@agent-ctrl-ready") == b"1"
        assert backend.field("E:@codex-desktop-copy") == b"1"
        desktop.send(b"\x03")
        desktop.send(b"draft to discard")
        desktop.until(lambda state: b"draft to discard" in state["screen"])
        desktop.send(b"\x03")
        desktop.send(b"!")
        desktop.until(lambda state: b"draft to discard!" in state["screen"])
        desktop.send(b"\x1b[99;6u")
        desktop.until(lambda state: b"Ask Codex" in state["screen"])
        phone = backend.attach(existing=True)
        try:
            phone.until(lambda state: b"Ask Codex" in state["screen"])
            if phone_uses_ctrl_c:
                phone.send(b"\x03")
            else:
                # The pane, not tmux, interprets the edits and submits the slash command.
                phone.send(b"/exot")
                phone.until(lambda state: b"/exot" in state["screen"])
                phone.send(b"\x7f\x7fit")
                phone.until(lambda state: b"/exit" in state["screen"])
                phone.send(b"\r")
            desktop.until(
                lambda _: backend.run(
                    "list-clients", "-F", "#{client_pid}", check=False
                ).stdout.split()
                == [str(desktop.pid).encode()]
            )
            assert backend.field("pane_pid") == pane_pid
        finally:
            phone.close()
        # Repeated Copy at an empty prompt must not detach the last viewer.
        desktop.send(b"\x03\x03")
        desktop.pump(0.2)
        assert backend.field("session_attached") == b"1"
        desktop.send(b"\x1b[99;6u")
        desktop.until(lambda _: desktop.exited)
        assert backend.field("session_attached") == b"0"
        resumed = backend.attach(kind="vte", existing=True)
        try:
            resumed.until(lambda state: b"Ask Codex" in state["screen"])
            assert backend.field("pane_pid") == pane_pid
            if phone_uses_ctrl_c:
                resumed.send(b"/exit")
                resumed.until(lambda state: b"/exit" in state["screen"])
                resumed.send(b"\r")
            else:
                # Ctrl+Alt+C still hands Ctrl+C to Codex itself.
                resumed.send(b"\x1b\x03")
            resumed.until(
                lambda _: backend.run("has-session", "-t", "=test", check=False).returncode != 0
            )
        finally:
            resumed.close()
    finally:
        desktop.close()


def test_direct_codex_exit_still_exits(backend):
    desktop = Attachment(backend, kind="vte", argv=offline_codex(backend))
    try:
        desktop.until(lambda state: b"Ask Codex" in state["screen"], timeout=20)
        desktop.send(b"/exit")
        desktop.until(lambda state: b"/exit" in state["screen"])
        desktop.send(b"\r")
        desktop.until(lambda _: desktop.exited)
    finally:
        desktop.close()


@pytest.mark.parametrize("title", ["pi", "\u03c0", "\u03c0\u0332", "\u03c0\u0336"])
def test_unregistered_pi_ignores_ctrl_c_and_gets_native_clear_on_shift(backend, title):
    desktop = backend.attach(kind="vte")
    try:
        desktop.until(lambda state: b"READY" in state["screen"])
        backend.run("select-pane", "-T", title + " - ~/project")
        desktop.send(b"draft")
        desktop.until(lambda _: backend.received() == b"draft")
        if title == "pi":
            backend.run("copy-mode")
            assert backend.field("selection_present") == b"0"
        desktop.send(b"\x03\x03!")
        desktop.until(lambda _: backend.received() == b"draft!")
        assert backend.field("session_attached") == b"1"
        desktop.send(b"\x1b[99;6u")
        desktop.until(lambda _: backend.received() == b"draft!\x03")
        assert backend.field("session_attached") == b"1"
    finally:
        desktop.close()


@pytest.mark.parametrize("title", ["agy", "a\u0336g\u0336y\u0336", "codex"])
def test_unregistered_agent_ctrl_c_detaches_even_the_last_viewer(backend, title):
    desktop = backend.attach(kind="vte")
    try:
        desktop.until(lambda state: b"READY" in state["screen"])
        phone = backend.attach(existing=True)
        try:
            phone.until(lambda state: b"READY" in state["screen"])
            backend.run("select-pane", "-T", title + " - ~/project")
            pane = backend.field("pane_pid")
            if title != "codex":
                phone.send(b"\x1b[99;6u")
            # Explicit interrupt without detaching; a regular Ctrl+C from
            # the other viewer must not send another byte to the application.
            phone.send(b"\x1b\x03")
            desktop.until(lambda _: backend.received() == b"\x03")
            desktop.send(b"\x1b[99;6u" if title == "codex" else b"\x03")
            phone.until(lambda _: backend.field("session_attached") == b"1")
            assert backend.run("list-clients", "-F", "#{client_pid}").stdout.split() == [
                str(phone.pid).encode()
            ]
            assert backend.field("pane_pid") == pane
            assert backend.received() == b"\x03"
            phone.send(b"\x03")
            phone.until(lambda _: phone.exited)
            assert backend.field("session_attached") == b"0"
            assert backend.received() == b"\x03"
            resumed = backend.attach(existing=True)
            try:
                resumed.until(lambda state: b"READY" in state["screen"])
                assert backend.field("pane_pid") == pane
                resumed.send(b"\x1b\x03")
                resumed.until(lambda _: backend.received() == b"\x03\x03")
            finally:
                resumed.close()
        finally:
            phone.close()
    finally:
        desktop.close()


def test_pi_ignores_ctrl_c_and_gets_viewer_identity_on_shift(backend):
    desktop = backend.attach(kind="vte")
    try:
        desktop.until(lambda state: b"READY" in state["screen"])
        backend.run("select-pane", "-T", "\u03c0 - ~/project")
        token = "pi-" + COOKIE
        backend.run("set-option", "-p", "@agent-control", token)
        phone = backend.attach(existing=True)
        try:
            phone.until(lambda state: b"READY" in state["screen"])
            assert backend.field("E:@agent-ctrl-ready") == b"1"
            pane = backend.field("pane_pid")
            desktop.send(b"draft\x03\x03!")
            desktop.until(lambda _: backend.received() == b"draft!")
            assert backend.field("session_attached") == b"2"
            clients = backend.run("list-clients", "-F", "#{client_pid}:#{client_created}").stdout.split()
            expected = b"draft!"
            for viewer in (desktop, phone):
                identity = next(row for row in clients if row.startswith(f"{viewer.pid}:".encode()))
                expected += b"\x1b[200~agent-ctrl:" + token.encode() + b":" + identity + b"\x1b[201~"
                viewer.send(b"\x1b[99;6u")
                desktop.until(lambda _: backend.received() == expected)
            assert backend.field("pane_pid") == pane
            assert backend.field("session_attached") == b"2"
        finally:
            phone.close()
    finally:
        desktop.close()


@pytest.mark.parametrize("app", ["codex", "agy", "pi"])
def test_mosh_viewer_interrupt_keeps_agent_alive(backend, app):
    mosh_client = os.environ.get("TEST_MOSH_CLIENT")
    mosh_server = os.environ.get("TEST_MOSH_SERVER")
    if not mosh_client or not mosh_server:
        pytest.skip("set TEST_MOSH_CLIENT and TEST_MOSH_SERVER for the UDP loopback check")
    if app == "codex":
        argv = offline_codex(backend)
        backend.env["CODEX_TMUX_VIEWER_QUIT"] = "1"
        ready = b"Ask Codex"
    else:
        # Use the raw-input recorder with an agent argv[0] and no title
        # marker. Direct launches must work without an agent-specific shell.
        argv = backend.program()
        executable = backend.socket.parent / app
        executable.symlink_to(argv[0])
        argv[0] = str(executable)
        ready = b"READY"
    desktop = Attachment(
        backend,
        kind="vte",
        argv=backend.cli("new-session", "-s", "test", "--", *argv),
    )
    try:
        desktop.until(lambda state: ready in state["screen"], timeout=20)
        if app != "codex":
            assert backend.field("pane_current_command") == app.encode()
        pane = backend.field("pane_pid")
        remote = Session(
            backend.socket.parent,
            client=mosh_client,
            server=mosh_server,
            program=[
                "/bin/sh", "-c", '"$@"; printf "\\nMOSH-SHELL-READY\\n"; exec /bin/sh -i',
                "viewer-quit-test", *backend.cli("attach-session", "-t", "=test"),
            ],
        )
        try:
            phone = remote.attachment
            phone.until(lambda state: ready in state["screen"], timeout=15)
            phone.send(b"\x1b[99;6u" if app == "pi" else b"\x03")
            if app == "pi":
                phone.until(lambda _: backend.received() == b"\x03")
                assert backend.field("session_attached") == b"2"
                assert backend.field("pane_pid") == pane
                return
            phone.until(lambda state: b"MOSH-SHELL-READY" in state["screen"])
            assert not phone.exited
            assert backend.field("pane_pid") == pane
            if app != "codex":
                assert backend.received() == b""
            assert backend.run("list-clients", "-F", "#{client_pid}").stdout.split() == [
                str(desktop.pid).encode()
            ]
        finally:
            remote.close()
    finally:
        desktop.close()
