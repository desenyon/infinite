"""Use isolated directories only. No installed app or signing identity needed."""
import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def publisher(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "app/scripts"))
    spec = importlib.util.spec_from_file_location("publish", Path(__file__).parents[1] / "app/scripts/publish.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.build = tmp_path / "build"
    module.installed = tmp_path / "Applications/Infinite.app"
    monkeypatch.setattr(module.signing, "PIN", tmp_path / "pin")
    monkeypatch.setattr(module.signing, "signer", lambda path: "-" if (path / "version").is_file() else None)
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


def test_migrate_adhoc_once_then_reject_downgrade_or_changed_identity(publisher, tmp_path, monkeypatch):
    p = publisher
    pin = "A" * 40
    p.signing.PIN.write_text(pin + "\n")
    monkeypatch.setattr(p.signing, "signer", lambda path: (path / "version").read_text())
    previous = bundle(p.installed.parent, "-")
    source = bundle(tmp_path / "stage", pin)
    p.publish(source, previous, True)
    assert (previous / "version").read_text() == pin
    for incoming in ["-", "B" * 40]:
        source = bundle(tmp_path / incoming, incoming)
        with pytest.raises(SystemExit, match="identity"):
            p.publish(source, previous, True)
        assert source.exists() and (previous / "version").read_text() == pin
    p.signing.PIN.unlink()
    with pytest.raises(SystemExit):
        p.publish(tmp_path / "-" / "Infinite.app", previous, True)
    assert (previous / "version").read_text() == pin


def test_setup_never_regenerates_a_missing_key(publisher, monkeypatch):
    s = publisher.signing
    s.PIN.write_text("A" * 40)
    monkeypatch.setattr(s, "identities", lambda: set())
    monkeypatch.setattr(s, "create_identity", lambda: pytest.fail("Rotated the signing key"))
    with pytest.raises(SystemExit, match="unavailable"):
        s.setup()
    with pytest.raises(SystemExit, match="unavailable"):
        s.sign(publisher.installed)
    s.PIN.write_text("invalid")
    with pytest.raises(SystemExit, match="invalid"):
        s.configured()


def test_designated_requirement_uses_the_bound_identifier(tmp_path, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "app/scripts"))
    import signing
    pin = "0A" * 20
    requirement = f'designated => identifier "dev.infinite.app" and certificate leaf = H"{pin.lower()}"'
    result = SimpleNamespace(returncode=0, stderr="Identifier=dev.infinite.app\n", stdout=requirement)
    monkeypatch.setattr(signing.subprocess, "run", lambda *args, **kwargs: result)
    assert signing.signer(tmp_path) == pin
    for malformed in [requirement + " or true", requirement.replace("dev.infinite.app", "example.app"),
                      'designated => identifier "dev.infinite.app"', ""]:
        result.stdout = malformed
        assert signing.signer(tmp_path) is None
    result.stdout = requirement
    result.stderr = "Identifier=other.app\n"
    assert signing.signer(tmp_path) is None
