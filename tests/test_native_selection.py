import time

import pytest
from test_interaction import history, scroll
from test_rectangle_selection import viewport


@pytest.mark.parametrize("keys", ["emacs", "vi"])
@pytest.mark.parametrize("rectangle", [False, True])
def test_native_range_survives_scrolling_without_copying(backend, keys, rectangle):
    app = backend.attach("vte")
    try:
        history(backend, app)
        scroll(backend, app)
        backend.run("set-option", "-w", "mode-keys", keys)
        backend.run("set-option", "-s", "set-clipboard", "off")
        rows = viewport(backend)
        expected = (
            b"\n".join(row[8:12] for row in rows[4:7]) + b"\n"
            if rectangle
            else b"\n".join([rows[4][8:], rows[5], rows[6][:12]])
        )
        before = backend.field("scroll_position")
        backend.run("set-buffer", "unchanged")
        command = ["select-range", *(["-r"] if rectangle else []), "8", "4", "12", "6"]
        backend.run("send-keys", "-t", "=test:.", "-X", *command)
        assert backend.field("selection_native") == b"1"
        assert backend.field("selection_active") == b"0"
        assert backend.field("scroll_position") == before
        assert backend.run("show-buffer").stdout == b"unchanged"
        for direction in ("scroll-up", "scroll-down"):
            backend.run("send-keys", "-t", "=test:.", "-X", "-N", "400", direction)
            assert backend.field("pane_in_mode") == b"1"
            assert backend.field("selection_present") == b"1"
            backend.run("send-keys", "-t", "=test:.", "-X", "copy-selection-no-clear")
            assert backend.run("show-buffer").stdout == expected
        backend.run("send-keys", "-t", "=test:.", "-X", "clear-selection")
        assert backend.field("selection_native") == b"0"
    finally:
        app.close()


def attachment_name(backend, app):
    clients = backend.run("list-clients", "-F", "#{client_pid} #{client_name}").stdout
    return next(
        line.split(maxsplit=1)[1].decode()
        for line in clients.splitlines()
        if int(line.split()[0]) == app.pid
    )


@pytest.mark.parametrize("kind", ["vte", "termux"])
@pytest.mark.parametrize("flags", ["-db", "-d", "-drb", "-drbR", "-dr", "-drR"])
def test_delegated_drag_autoscrolls_and_retains_its_anchor(backend, kind, flags):
    app = backend.attach(kind)
    try:
        history(backend, app)
        scroll(backend, app)
        client = attachment_name(backend, app)
        down = "b" not in flags
        initial = int(backend.field("scroll_position"))
        coordinates = ("8", "2", "12", "23") if down else ("8", "0", "12", "4")
        anchor_fields = (
            "#{selection_start_x}:#{selection_start_y}"
            if down
            else "#{selection_end_x}:#{selection_end_y}"
        )
        backend.run("set-buffer", "unchanged")
        # Even a stock auto-copy release binding must not consume this gesture.
        backend.run(
            "bind-key",
            "-T",
            "copy-mode",
            "MouseDragEnd1Pane",
            "send-keys",
            "-X",
            "copy-selection-and-cancel",
        )
        backend.run(
            "send-keys", "-c", client, "-X", "select-range", flags, *coordinates
        )
        anchor = backend.run("display-message", "-p", anchor_fields).stdout
        app.until(
            lambda s: (
                (int(backend.field("scroll_position")) - initial) * (-1 if down else 1)
                >= 3
            )
        )
        assert backend.field("selection_active") == b"1"
        app.send(b"\x1b[<32;14;12M")
        app.until(lambda s: backend.field("copy_cursor_y") == b"11")
        offset = backend.field("scroll_position")
        app.pump(0.2)
        assert backend.field("scroll_position") == offset
        app.send(b"\x1b[<0;14;12m")
        app.until(lambda s: backend.field("selection_active") == b"0")
        assert backend.run("display-message", "-p", anchor_fields).stdout == anchor
        assert backend.field("selection_present") == b"1"
        assert backend.field("selection_native") == b"1"
        assert backend.field("scroll_position") == offset
        assert backend.run("show-buffer").stdout == b"unchanged"
        assert backend.received() == b"H"
    finally:
        app.close()


def test_delegated_edge_drag_stops_when_the_viewer_disconnects(backend):
    app = backend.attach("vte")
    try:
        history(backend, app)
        scroll(backend, app)
        client = attachment_name(backend, app)
        backend.run(
            "send-keys", "-c", client, "-X", "select-range", "-db", "8", "0", "12", "4"
        )
        assert backend.field("selection_active") == b"1"
        backend.run("detach-client", "-t", client)
        deadline = time.monotonic() + 2
        while backend.field("selection_active") != b"0" and time.monotonic() < deadline:
            time.sleep(0.02)
        assert backend.field("selection_active") == b"0"
        offset = backend.field("scroll_position")
        time.sleep(0.2)
        assert backend.field("scroll_position") == offset
        assert backend.field("selection_present") == b"1"
    finally:
        app.close()


@pytest.mark.parametrize(
    "coordinates",
    [
        ("-1", "0", "2", "0"),
        ("0", "5", "2", "4"),
        ("0", "0", "9999999999999", "0"),
        ("0", "0", "0", "0"),
    ],
)
def test_invalid_native_range_does_not_replace_a_selection(backend, coordinates):
    app = backend.attach("vte")
    try:
        history(backend, app)
        scroll(backend, app)
        backend.run("send-keys", "-X", "select-range", "0", "0", "5", "0")
        fields = "#{selection_start_x}:#{selection_start_y}:#{selection_end_x}:#{selection_end_y}"
        before = backend.run("display-message", "-p", fields).stdout
        backend.run("send-keys", "-X", "select-range", "--", *coordinates)
        assert backend.run("display-message", "-p", fields).stdout == before
        backend.run("send-keys", "-X", "select-range", "-r", "0", "0", "1", "0")
        assert backend.field("selection_present") == b"1"
        last = viewport(backend)[23]
        backend.run("set-option", "-s", "set-clipboard", "off")
        backend.run("send-keys", "-X", "select-range", "0", "23", "0", "24")
        backend.run("send-keys", "-X", "copy-selection-no-clear")
        assert backend.run("show-buffer").stdout == last + b"\n"
    finally:
        app.close()
