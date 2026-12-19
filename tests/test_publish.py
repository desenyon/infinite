"""Use isolated directories only. No installed app or signing identity needed."""
import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def publisher(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("publish", Path(__file__).parents[1] / "app/scripts/publish.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.build = tmp_path / "build"
    module.installed = tmp_path / "Applications/Infinite.app"
    module.development_app = lambda path: (path / "version").is_file()
    module.verify = lambda path: None
    monkeypatch.setattr(module.subprocess, "check_output", lambda *a, **k: "")
    return module


def bundle(root, version):
    path = root / "Infinite.app"
    path.mkdir(parents=True)
    (path / "version").write_text(version)
    return path


def test_replace_only_development_bundles(publisher, tmp_path):
    p = publisher
    previous = bundle(p.installed.parent, "old")
    stale = bundle(p.build / "preview", "stale")
    release = bundle(p.build / "backlog" / "v1", "release")
    unrelated = p.build / "preview" / "keep.txt"
    unrelated.touch()
    link = p.build / "Infinite.app"
    link.symlink_to(previous)
    for version in ("one", "two"):
        source = bundle(tmp_path / "stage" / version, version)
        p.publish(source, p.installed, True)
        assert link.is_symlink() and link.resolve() == previous
        assert (previous / "version").read_text() == version
        assert not source.exists() and not stale.exists()
        assert release.exists() and unrelated.exists()
    with pytest.raises(SystemExit):
        p.publish(release, previous, True)


def test_active_or_failed_install_keeps_previous(publisher, tmp_path, monkeypatch):
    p = publisher
    previous = bundle(p.installed.parent, "old")
    source = bundle(p.build, "new")
    monkeypatch.setattr(p.subprocess, "check_output", lambda *a, **k: str(previous / "Contents/MacOS/Infinite"))
    with pytest.raises(SystemExit):
        p.publish(source, previous, True)
    monkeypatch.setattr(p.subprocess, "check_output", lambda *a, **k: "")

    def verify(path):
        if path == previous:
            raise ValueError("invalid")

    p.verify = verify
    with pytest.raises(ValueError):
        p.publish(source, previous, True)
    assert (previous / "version").read_text() == "old"
    assert (source / "version").read_text() == "new"
