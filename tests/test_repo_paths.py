"""Repository relocation must not require moving config or restarting sessions."""

import os
import shutil
import subprocess

import pytest
from conftest import ROOT


@pytest.mark.parametrize("old_alias", [False, True])
@pytest.mark.parametrize("previous", ["absent", "renamed", "foreign"])
def test_installer_resolves_config_and_legacy_repository_alias(
    tmp_path, old_alias, previous
):
    repo = tmp_path / "repos/tmux"
    config = tmp_path / "Dev/config/tmux"
    home = tmp_path / "home"
    (repo / "scripts").mkdir(parents=True)
    (repo / "build/runtime").mkdir(parents=True)
    config.mkdir(parents=True)
    home.mkdir()
    shutil.copyfile(ROOT / "scripts/link.sh", repo / "scripts/link.sh")
    for name in ("clipboard.sh", "attach-environment.sh"):
        (repo / "scripts" / name).write_text("fixture")
    (repo / "build/runtime/tmux").write_text("fixture")
    (config / "tmux.conf").write_text("fixture")
    (config / "integration.conf").write_text("fixture")
    (repo / "tmux-simple.conf").symlink_to("../../Dev/config/tmux/tmux.conf")
    alias = tmp_path / "Dev/tmux-simple"
    alias.symlink_to(repo, target_is_directory=True)
    invocation = alias if old_alias else repo
    integration = home / ".local/libexec/tmux/integration.conf"
    if previous != "absent":
        integration.parent.mkdir(parents=True)
        old_target = (
            config.parent / "tmux-simple/integration.conf"
            if previous == "renamed"
            else home / "foreign.conf"
        )
        integration.symlink_to(old_target)
    for _ in range(2):
        result = subprocess.run(
            ["bash", str(invocation / "scripts/link.sh")],
            env=os.environ | {"HOME": str(home)},
            capture_output=True,
            timeout=5,
            check=False,
        )
        if previous == "foreign":
            assert result.returncode != 0
            assert b"Refusing to replace" in result.stderr
            assert integration.readlink() == old_target
            assert not (home / ".local/bin/tmux").exists()
            return
        assert result.returncode == 0, result.stderr
    assert (home / ".local/bin/tmux").readlink() == repo / "build/runtime/tmux"
    assert not (home / ".local/bin/tmux-mosh").exists()
    assert (home / ".local/libexec/tmux/integration.conf").readlink() == (
        config / "integration.conf"
    )
    assert not (tmp_path / "repos/config").exists()
