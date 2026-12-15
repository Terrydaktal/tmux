import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import CONFIG_ROOT, ROOT
from terminal_harness import Attachment

CONFIG_REPO = CONFIG_ROOT.parent


def user_config(backend):
    return Path(backend.env["HOME"]) / ".tmux.conf"


def test_config_changed_tracks_loaded_contents_and_includes(backend, tmp_path):
    config = user_config(backend)
    config.unlink()
    main = tmp_path / "main.conf"
    include = tmp_path / "extra.conf"
    include.write_text("set -g @included before\n")
    main.write_text(f"source-file {include}\n")
    config.symlink_to(main)
    subprocess.run(
        backend.cli("new-session", "-d", "-s", "test", "sleep 60"),
        env=backend.env, timeout=5, check=True,
    )

    def expect(value):
        deadline = time.monotonic() + 3
        while backend.field("config_changed") != value:
            assert time.monotonic() < deadline, backend.field("config_changed")
            time.sleep(0.1)

    expect(b"0")
    include.write_text("set -g @included after!\n")
    expect(b"1")
    backend.run("source-file", "-n", str(include))
    assert backend.field("config_changed") == b"1"
    assert backend.run("show-options", "-gv", "@included").stdout == b"before\n"
    backend.run("source-file", str(include))
    expect(b"0")
    include.write_text("not-a-tmux-command\n")
    expect(b"1")
    assert backend.run("source-file", str(include), check=False).returncode != 0
    assert backend.field("config_changed") == b"1"
    include.write_text("set -g @included after!\n")
    expect(b"0")
    main.write_text(f"source-file {include}\nset -g @extra 1\n")
    expect(b"1")
    backend.run("source-file", str(main))
    expect(b"0")
    include.write_text("")
    expect(b"1")
    backend.run("source-file", str(include))
    expect(b"0")


def test_native_tmux_loads_the_canonical_user_config(backend):
    config = user_config(backend)
    config.unlink()
    config.write_text(
        (ROOT / "tmux-simple.conf").read_text() + "\nset -g @config-origin native\n"
    )
    app = backend.attach()
    try:
        app.until(lambda state: b"READY" in state["screen"])
        assert (
            backend.run("show-options", "-gv", "@config-origin").stdout == b"native\n"
        )
        assert backend.run("show-options", "-gv", "scroll-on-input").stdout == b"on\n"
        assert backend.run("show-options", "-gv", "status").stdout == b"off\n"
    finally:
        app.close()


@pytest.mark.parametrize("kind", ["vte", "termux"])
def test_active_pane_title_spinners_and_attention_reach_each_terminal(backend, kind):
    def title_sequences(wire):
        return re.findall(rb"\x1b\][02];([^\x07\x1b]*)(?:\x07|\x1b\\)", wire)

    def await_title(viewer, title, start=0):
        viewer.until(lambda state: title in title_sequences(viewer.wire[start:]))

    app = backend.attach(kind)
    second = None
    try:
        app.until(lambda state: b"READY" in state["screen"])
        assert backend.run("show-options", "-gv", "set-titles").stdout == b"on\n"
        second = backend.attach(kind, existing=True)
        second.until(lambda state: b"READY" in state["screen"])
        for title in [
            "\u280b Working | test",
            "\u2819 Working | test",
            "[ ! ] Action Required | test",
            "[ . ] Action Required | test",
            "Idle | test",
        ]:
            starts = [len(viewer.wire) for viewer in (app, second)]
            backend.run("select-pane", "-t", "=test:.", "-T", title)
            for viewer, start in zip((app, second), starts, strict=True):
                await_title(
                    viewer,
                    b"tmux: test - " + title.replace(" | ", " - ").encode(),
                    start,
                )
            assert backend.field("pane_title") == title.encode()

        original = backend.field("pane_id").decode()
        other = (
            backend.run(
                "split-window", "-h", "-P", "-F", "#{pane_id}", "--", *backend.program()
            )
            .stdout.strip()
            .decode()
        )
        backend.run("select-pane", "-t", other, "-T", "Other pane")
        for viewer in (app, second):
            await_title(viewer, b"tmux: test - Other pane")
        starts = [len(viewer.wire) for viewer in (app, second)]
        backend.run("select-pane", "-t", original)
        for viewer, start in zip((app, second), starts, strict=True):
            await_title(viewer, b"tmux: test - Idle - test", start)

        starts = [len(viewer.wire) for viewer in (app, second)]
        backend.run("rename-session", "-t", "=test", "renamed")
        for viewer, start in zip((app, second), starts, strict=True):
            await_title(viewer, b"tmux: renamed - Idle - test", start)
    finally:
        if second:
            second.close()
        app.close()


def test_chat_title_shortens_home_without_affecting_other_directories(backend):
    home = Path(backend.env["HOME"])
    project = home / "project"
    other = home.with_name(home.name + "-other")
    project.mkdir()
    other.mkdir()
    for name, cwd, expected in (
        ("~-agy", home, "~"),
        ("~/project-agy", project, "~/project"),
        ("/other-agy", other, str(other)),
    ):
        subprocess.run(
            backend.cli(
                "new-session", "-d", "-s", name, "-c", str(cwd), "/bin/sleep", "30"
            ),
            env=backend.env,
            capture_output=True,
            timeout=5,
            check=True,
        )
        backend.run("select-pane", "-t", f"={name}:", "-T", f"agy - {expected}")
        title = backend.run(
            "display-message", "-p", "-t", f"={name}:", "#{E:set-titles-string}"
        )
        assert title.stdout == f"tmux - agy - {expected}\n".encode()


@pytest.mark.parametrize("kind", ["vte", "termux"])
def test_directory_named_chat_titles_use_app_and_real_directory(backend, kind):
    cwd = Path(backend.env["HOME"]) / "tasks" / "phone.management"
    cwd.mkdir(parents=True)
    subprocess.run(
        backend.cli(
            "new-session", "-d", "-s", "test", "-c", str(cwd), "--", *backend.program()
        ),
        env=backend.env,
        capture_output=True,
        timeout=5,
        check=True,
    )
    app = backend.attach(kind, existing=True)
    try:
        app.until(lambda state: b"READY" in state["screen"])
        session = "test"
        for name, title_app in (
            ("~/tasks/phone%2Emanagement-agy", "agy"),
            ("~/tasks/phone%2Emanagement-codex", "codex"),
            ("/other/work-pi", "π"),
        ):
            start = len(app.wire)
            backend.run("rename-session", "-t", f"={session}", name)
            backend.run(
                "select-pane",
                "-t",
                f"={name}:.",
                "-T",
                f"{title_app} - ~/tasks/phone.management",
            )
            expected = f"tmux - {title_app} - ~/tasks/phone.management".encode()
            app.until(lambda state: expected in app.wire[start:])
            session = name
            marked_app = "".join(f"{char}\u0336" for char in title_app)
            pane_title = f"{marked_app} - ~/tasks/phone.management"
            if title_app == "codex":
                pane_title = f"[ ! ] Action Required - ⠋ {pane_title}"
            start = len(app.wire)
            backend.run("select-pane", "-t", f"={session}:.", "-T", pane_title)
            spinner = " ⠋" if title_app == "codex" else ""
            marked_title = f"tmux - {marked_app}{spinner} - ~/tasks/phone.management".encode()
            app.until(lambda state: marked_title in app.wire[start:])
            start = len(app.wire)
            backend.run("select-pane", "-t", f"={session}:.", "-T", "u̶nknown - Ready")
            command = (
                backend.run(
                    "display-message",
                    "-p",
                    "-t",
                    f"={session}:.",
                    "#{pane_current_command}",
                )
                .stdout.strip()
                .decode()
            )
            fallback = f"tmux - {command} - ~/tasks/phone.management".encode()
            app.until(lambda state: fallback in app.wire[start:])
        backend.run("rename-session", "-t", f"={session}", "my-manual-pi")
        start = len(app.wire)
        backend.run(
            "select-pane", "-t", "=my-manual-pi:.", "-T", "My task | My project"
        )
        app.until(
            lambda state: (
                b"tmux: my-manual-pi - My task - My project" in app.wire[start:]
            )
        )
    finally:
        app.close()


@pytest.mark.parametrize("suffix", ["codex", "agy", "pi"])
def test_generated_title_returns_to_shell_without_using_the_session_app(
    backend, suffix
):
    home = Path(backend.env["HOME"])
    fish = home / "fish"
    fish.symlink_to("/usr/bin/sleep")
    session = f"~/project-{suffix}"
    subprocess.run(
        backend.cli(
            "new-session", "-d", "-s", session, "-c", str(home), "--", str(fish), "30"
        ),
        env=backend.env,
        capture_output=True,
        timeout=5,
        check=True,
    )
    target = f"={session}:."
    assert (
        backend.run(
            "display-message", "-p", "-t", target, "#{pane_current_command}"
        ).stdout
        == b"fish\n"
    )
    for app in ["pi", "π"] if suffix == "pi" else [suffix]:
        for marked in [False, True]:
            label = "".join(f"{char}\u0336" for char in app) if marked else app
            backend.run("select-pane", "-t", target, "-T", f"{label} - ~")
            expected = label if marked else ("π" if app == "pi" else app)
            assert (
                backend.run(
                    "display-message", "-p", "-t", target, "#{E:set-titles-string}"
                ).stdout
                == f"tmux - {expected} - ~\n".encode()
            )
    # An interactive shell replaces the pane's application title on returning to its prompt.
    backend.run("select-pane", "-t", target, "-T", "fish ~")
    assert (
        backend.run(
            "display-message", "-p", "-t", target, "#{E:set-titles-string}"
        ).stdout
        == b"tmux - fish - ~\n"
    )
    assert (
        backend.run("display-message", "-p", "-t", target, "#{session_name}")
        .stdout.strip()
        .decode()
        == session
    )


@pytest.mark.parametrize("agent", ["codex", "agy", "pi"])
def test_generated_title_tracks_a_program_exiting_to_a_real_fish_prompt(backend, agent):
    fish = shutil.which("fish")
    if fish is None:
        pytest.skip("Fish is required for the real prompt title transition")
    home = Path(backend.env["HOME"])
    program = home / agent
    label = "π" if agent == "pi" else agent
    title = f"\x1b]2;{label} - ~\x07".encode()
    program.write_text(
        f"#!{sys.executable}\n"
        "import os, time\n"
        f"os.write(1, {title!r})\n"
        "time.sleep(1.5)\n"
    )
    program.chmod(0o700)
    app = Attachment(
        backend,
        argv=backend.cli(
            "new-session",
            "-s",
            f"~/project-{agent}",
            "-c",
            str(home),
            "--",
            fish,
            "--no-config",
            "--interactive",
        ),
    )
    try:
        app.until(lambda state: b"tmux - fish - ~" in app.wire)
        start = len(app.wire)
        app.send(f"{program}\r".encode())
        app.until(lambda state: f"tmux - {label} - ~".encode() in app.wire[start:])
        start = len(app.wire)
        app.until(lambda state: b"tmux - fish - ~" in app.wire[start:])
    finally:
        app.close()


@pytest.mark.parametrize("kind", ["vte", "termux"])
def test_codex_native_titles_use_real_cwd_then_task_and_preserve_activity(
    backend, kind
):
    home = Path(backend.env["HOME"])
    cwd = home / "tasks" / "diet"
    cwd.mkdir(parents=True)
    program = backend.program()
    codex = home / "codex"
    codex.symlink_to(program[0])
    app = Attachment(
        backend,
        kind=kind,
        argv=backend.cli(
            "new-session", "-s", "test", "-c", str(cwd), "--", str(codex), *program[1:]
        ),
    )
    second = None
    try:
        app.until(lambda state: b"READY" in state["screen"])
        assert backend.field("pane_current_command") == b"codex"
        second = backend.attach(kind, existing=True)
        second.until(lambda state: b"READY" in state["screen"])
        last_expected = None
        for title, context in [
            (
                "Check ChatGPT link access | diet",
                "~/tasks/diet - Check ChatGPT link access",
            ),
            (
                "\u280b Check ChatGPT link access | diet",
                "\u280b ~/tasks/diet - Check ChatGPT link access",
            ),
            (
                "\u2819 Check ChatGPT link access | diet",
                "\u2819 ~/tasks/diet - Check ChatGPT link access",
            ),
            (
                "[ ! ] Action Required | Check ChatGPT link access | diet",
                "[ ! ] Action Required ~/tasks/diet - Check ChatGPT link access",
            ),
            (
                "[ . ] Action Required | Check ChatGPT link access | diet",
                "[ . ] Action Required ~/tasks/diet - Check ChatGPT link access",
            ),
            (
                "codex | ~/tasks/diet | Check ChatGPT link access",
                "~/tasks/diet - Check ChatGPT link access",
            ),
            (
                "codex \u280b ~/tasks/diet | Check ChatGPT link access",
                "\u280b ~/tasks/diet - Check ChatGPT link access",
            ),
            (
                "[ ! ] Action Required | codex | ~/tasks/diet | Check ChatGPT link access",
                "[ ! ] Action Required ~/tasks/diet - Check ChatGPT link access",
            ),
            ("codex | ~/tasks/diet | Task | literal", "~/tasks/diet - Task - literal"),
            ("codex | ~/truncated/cwd... | Task", "~/tasks/diet - Task"),
            ("codex - ~/tasks/diet - Task - literal", "~/tasks/diet - Task - literal"),
            (
                "codex \u280b ~/tasks/diet - Task - literal",
                "\u280b ~/tasks/diet - Task - literal",
            ),
            (
                "[ ! ] Action Required - codex - ~/tasks/diet - Task",
                "[ ! ] Action Required ~/tasks/diet - Task",
            ),
            (
                "[ . ] Action Required - codex - ~/tasks/diet - Task",
                "[ . ] Action Required ~/tasks/diet - Task",
            ),
            ("codex - ~", "~/tasks/diet"),
            ("Task | literal | diet", "~/tasks/diet - Task - literal"),
            ("codex repair | diet", "~/tasks/diet - codex repair"),
            ("diet | diet", "~/tasks/diet - diet"),
            ("diet", "~/tasks/diet"),
            ("\u280b diet", "\u280b ~/tasks/diet"),
            *[
                (frame + " Task | diet", frame + " ~/tasks/diet - Task")
                for frame in "\u280b\u2819\u2839\u2838\u283c\u2834\u2826\u2827\u2807\u280f"
            ],
        ]:
            starts = [len(viewer.wire) for viewer in (app, second)]
            backend.run("select-pane", "-t", "=test:.", "-T", title)
            expected = ("tmux: test - codex: " + context).encode()
            assert (
                backend.run(
                    "display-message", "-p", "-t", "=test:.", "#{E:set-titles-string}"
                ).stdout.strip()
                == expected
            )
            for viewer, start in zip((app, second), starts, strict=True):
                if expected == last_expected:
                    continue  # tmux correctly avoids resending an unchanged title.
                viewer.until(
                    lambda state, viewer=viewer, start=start: (
                        expected
                        in re.findall(
                            rb"\x1b\][02];([^\x07\x1b]*)(?:\x07|\x1b\\)",
                            viewer.wire[start:],
                        )
                    )
                )
            assert backend.field("pane_title") == title.encode()
            last_expected = expected
        assert (
            "#("
            not in backend.run(
                "display-message", "-p", "#{E:set-titles-string}"
            ).stdout.decode()
        )
    finally:
        if second:
            second.close()
        app.close()


def test_existing_server_does_not_reload_config_when_attaching_or_creating_sessions(
    backend,
):
    config = user_config(backend)
    config.unlink()
    config.write_text(
        (ROOT / "tmux-simple.conf").read_text() + "\nset -g @config-origin original\n"
    )
    first = backend.attach()
    second = third = None
    try:
        first.until(lambda state: b"READY" in state["screen"])
        config.write_text("set -g @config-origin unexpectedly-reloaded\n")
        second = backend.attach(existing=True)
        second.until(lambda state: b"READY" in state["screen"])
        third = Attachment(
            backend,
            argv=backend.cli("new-session", "-s", "second", "--", *backend.program()),
        )
        third.until(lambda state: b"READY" in state["screen"])
        assert (
            backend.run("show-options", "-gv", "@config-origin").stdout == b"original\n"
        )
    finally:
        if third:
            third.close()
        if second:
            second.close()
        first.close()


@pytest.mark.parametrize("kind", ["vte", "termux"])
@pytest.mark.parametrize("command", ["codex", "node"])
def test_struck_codex_titles_keep_task_and_outdated_app_marker(backend, kind, command):
    home = Path(backend.env["HOME"])
    cwd = home / "tasks" / "electromagneticfields"
    cwd.mkdir(parents=True)
    program = backend.program()
    executable = home / command
    executable.symlink_to(program[0])
    app = Attachment(
        backend,
        kind=kind,
        argv=backend.cli(
            "new-session",
            "-s",
            "test",
            "-c",
            str(cwd),
            "--",
            str(executable),
            *program[1:],
        ),
    )
    struck = "".join(character + "\u0336" for character in "codex")
    task = "Model real-world battery physics"
    expected_cwd = "~/tasks/electromagneticfields"
    cases = [
        (f"{struck} - {expected_cwd} - {task}", struck, f"{expected_cwd} - {task}"),
        (f"{struck} | {expected_cwd} | {task}", struck, f"{expected_cwd} - {task}"),
        (f"{struck} {expected_cwd} | {task}", struck, f"{expected_cwd} - {task}"),
        (f"{struck} - ~/truncated/cwd... - {task}", struck, f"{expected_cwd} - {task}"),
        (f"{struck} - ~", struck, expected_cwd),
        (
            f"{struck} - {expected_cwd} - Task | literal",
            struck,
            f"{expected_cwd} - Task - literal",
        ),
        *[
            (
                f"{struck} {frame} {expected_cwd} - {task}",
                struck,
                f"{frame} {expected_cwd} - {task}",
            )
            for frame in "\u280b\u2819\u2839\u2838\u283c\u2834\u2826\u2827\u2807\u280f"
        ],
        *[
            (
                f"{attention} {separator} {struck} {separator} {expected_cwd} {separator} {task}",
                struck,
                f"{attention} {expected_cwd} - {task}",
            )
            for attention in ("[ ! ] Action Required", "[ . ] Action Required")
            for separator in ("|", "-")
        ],
        # A stale marker within the task is content, not an outdated app prefix.
        (
            f"codex | {expected_cwd} | Repair {struck}",
            "codex",
            f"{expected_cwd} - Repair {struck}",
        ),
        (
            f"codex | {expected_cwd} | {struck} notes",
            "codex",
            f"{expected_cwd} - {struck} notes",
        ),
    ]
    try:
        app.until(lambda state: b"READY" in state["screen"])
        assert backend.field("pane_current_command") == command.encode()
        previous = None
        for title, expected_app, context in cases:
            start = len(app.wire)
            backend.run("select-pane", "-t", "=test:.", "-T", title)
            expected = f"tmux: test - {expected_app}: {context}".encode()
            assert (
                backend.run(
                    "display-message", "-p", "-t", "=test:.", "#{E:set-titles-string}"
                ).stdout.strip()
                == expected
            ), title
            if expected != previous:
                app.until(
                    lambda state: (
                        expected
                        in re.findall(
                            rb"\x1b\][02];([^\x07\x1b]*)(?:\x07|\x1b\\)",
                            app.wire[start:],
                        )
                    )
                )
            assert backend.field("pane_title") == title.encode()
            previous = expected
    finally:
        app.close()


def test_integration_only_reload_preserves_controls_and_running_program(backend):
    app = backend.attach()
    try:
        app.until(lambda state: b"READY" in state["screen"])
        backend.run("bind-key", "-T", "root", "F12", "display-message", "retained")
        keys = backend.run("list-keys", "-T", "root").stdout
        server = backend.run("display-message", "-p", "#{pid}").stdout
        pane = backend.field("pane_pid")
        backend.run("set-option", "-g", "@unrelated", "retained")
        backend.run("source-file", str(CONFIG_REPO / "tmux/integration.conf"))
        assert backend.run("list-keys", "-T", "root").stdout == keys
        assert backend.run("display-message", "-p", "#{pid}").stdout == server
        assert backend.field("pane_pid") == pane
        assert backend.run("show-options", "-gv", "@unrelated").stdout == b"retained\n"
        app.send(b"hello")
        app.until(lambda state: b"hello" in backend.received())
    finally:
        app.close()


def test_titles_only_reload_preserves_controls_and_running_program(backend):
    app = backend.attach()
    try:
        app.until(lambda state: b"READY" in state["screen"])
        backend.run("bind-key", "-T", "root", "F12", "display-message", "retained")
        keys = backend.run("list-keys", "-T", "root").stdout
        server = backend.run("display-message", "-p", "#{pid}").stdout
        pane = backend.field("pane_pid")
        backend.run("set-option", "-g", "@unrelated", "retained")
        backend.run("set-option", "-g", "set-titles-string", "old-title")
        titles = "\n".join(
            line
            for line in (ROOT / "tmux-simple.conf").read_text().splitlines()
            if line.startswith(
                ("set -g @codex-title-", "set -g @agent-title-", "set -g set-titles")
            )
        )
        subprocess.run(
            [*backend.prefix, "-N", "source-file", "-"],
            input=(titles + "\n").encode(),
            env=backend.env,
            capture_output=True,
            timeout=5,
            check=True,
        )
        assert backend.run("list-keys", "-T", "root").stdout == keys
        assert backend.run("display-message", "-p", "#{pid}").stdout == server
        assert backend.field("pane_pid") == pane
        assert backend.run("show-options", "-gv", "@unrelated").stdout == b"retained\n"
        assert backend.run(
            "display-message", "-p", "-t", "=test:", "#{E:set-titles-string}"
        ).stdout.startswith(b"tmux: test - ")
    finally:
        app.close()


@pytest.fixture
def config_installer(backend):
    repo = backend.socket.parent / "config repo"
    directory = repo / "tmux"
    directory.mkdir(parents=True)
    for name in ("link.sh", "tmux.conf", "tmux.fish", "integration.conf"):
        shutil.copy2(CONFIG_ROOT / name, directory / name)
    user_config(backend).unlink()

    def install():
        return subprocess.run(
            ["bash", str(directory / "link.sh")],
            env=backend.env,
            capture_output=True,
            timeout=5,
        )

    return repo, install


@pytest.mark.parametrize("legacy", ["managed", "archived", "absent"])
def test_config_installer_migrates_managed_links_and_installs_fish_idempotently(
    backend, config_installer, legacy
):
    repo, install = config_installer
    old = user_config(backend)
    if legacy == "managed":
        old.symlink_to(repo / "tmux-simple/tmux.conf")
    elif legacy == "archived":
        old.symlink_to(repo / "legacy/tmux/tmux.conf")
    config_home = Path(backend.env["XDG_CONFIG_HOME"])
    for _ in range(2):
        result = install()
        assert result.returncode == 0, result.stderr
        assert old.resolve() == repo / "tmux/tmux.conf"
        assert (config_home / "tmux-simple/tmux.conf").resolve() == old.resolve()
        assert (
            config_home / "fish/functions/tmux.fish"
        ).resolve() == repo / "tmux/tmux.fish"


def test_config_installer_migrates_every_renamed_config_link(backend, config_installer):
    repo, install = config_installer
    config_home = Path(backend.env["XDG_CONFIG_HOME"])
    targets = [
        user_config(backend),
        config_home / "tmux-simple/tmux.conf",
        config_home / "fish/functions/tmux.fish",
    ]
    names = ["tmux.conf", "tmux.conf", "tmux.fish"]
    for target, name in zip(targets, names, strict=True):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(repo / "tmux-simple" / name)
    for _ in range(2):
        result = install()
        assert result.returncode == 0, result.stderr
        assert not (repo / "tmux-simple").exists()
        for target, name in zip(targets, names, strict=True):
            assert target.resolve(strict=True) == repo / "tmux" / name
    assert not (config_home / "tmux/tmux.conf").exists()


@pytest.mark.parametrize("conflict", ["file", "symlink", "broken-link", "fish-file"])
def test_config_installer_refuses_foreign_files_before_changing_any_link(
    backend, config_installer, conflict
):
    repo, install = config_installer
    config = user_config(backend)
    if conflict == "fish-file":
        config.symlink_to(repo / "tmux/tmux.conf")
        target = Path(backend.env["XDG_CONFIG_HOME"]) / "fish/functions/tmux.fish"
        target.parent.mkdir(parents=True)
        target.write_text("keep my function")
    elif conflict == "file":
        config.write_text("keep my config")
    else:
        config.symlink_to(config.with_name("foreign.conf"))
        if conflict == "symlink":
            config.with_name("foreign.conf").write_text("keep my config")
    before = config.readlink() if config.is_symlink() else config.read_bytes()
    result = install()
    assert result.returncode != 0
    assert b"Refusing to replace" in result.stderr
    assert (config.readlink() if config.is_symlink() else config.read_bytes()) == before
    assert not (Path(backend.env["XDG_CONFIG_HOME"]) / "tmux-simple/tmux.conf").exists()


def test_bootstrap_uses_the_canonical_config_installer():
    bootstrap = (CONFIG_REPO / "bootstrap.sh").read_text()
    assert 'bash "$REPO_DIR/tmux/link.sh"' in bootstrap
