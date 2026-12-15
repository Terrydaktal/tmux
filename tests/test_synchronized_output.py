"""The same session can be viewed from SilkVTE and an ordinary xterm."""

from terminal_harness import Attachment


def test_synchronized_output_is_local_to_the_attached_terminal(backend):
    backend.env.update(TERM="xterm-256color", VTE_VERSION="8401", SILKVTE_SYNC="1")
    backend.env.pop("STY", None)
    desktop = Attachment(
        backend,
        kind="vte",
        argv=[
            *backend.prefix,
            "-f",
            "/dev/null",
            "new-session",
            "-s",
            "test",
            "--",
            *backend.program(),
        ],
    )
    other = None
    try:
        desktop.until(lambda state: b"READY" in state["screen"])
        assert b"SILKVTE_SYNC=" not in backend.run("show-environment", "-g").stdout
        backend.env.pop("SILKVTE_SYNC")
        other = Attachment(backend, kind="vte")
        other.until(lambda state: b"READY" in state["screen"])
        desktop.pump()
        desktop.wire.clear()
        other.wire.clear()
        desktop.send(b"B")
        for client in (desktop, other):
            client.until(lambda state: b"BOX-READY" in state["screen"])
        begin, end = b"\x1b[?2026h", b"\x1b[?2026l"
        assert desktop.wire.count(begin) == desktop.wire.count(end) > 0
        before, _, after = desktop.wire.partition(b"BOX-READY")
        assert before.rfind(begin) > before.rfind(end) and end in after
        assert begin not in other.wire and end not in other.wire
    finally:
        if other is not None:
            other.close()
        desktop.close()
