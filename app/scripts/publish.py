"""Keep one verified development build. Only published releases belong in backlog."""
from contextlib import suppress
import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import signing

build = Path(__file__).resolve().parents[1] / "build"
installed = (Path.home() / "Applications").resolve() / "Infinite.app"


def development_app(path, *, incoming=False):
    identity = signing.signer(path)
    if identity == "-":
        # An existing ad hoc development bundle may be migrated once.
        # Never allow an incoming ad hoc build to undo the migration.
        return not incoming or signing.configured() is None
    return identity is not None and identity == signing.configured()


def verify(path):
    subprocess.run([signing.CODESIGN, "--verify", "--deep", "--strict", path], check=True)


def previous_builds():
    for folder, dirs, _ in os.walk(build):
        for name in list(dirs):
            if name.lower() == "backlog" or name.endswith(".app"):
                dirs.remove(name)
            if name == "Infinite.app":
                yield Path(folder) / name


def publish(source, target, install):
    for path in (source, target):
        if build in path.parents and any(part.lower() == "backlog" for part in path.relative_to(build).parts):
            sys.exit("The backlog is reserved for published releases.")
    if install and source == build / "Infinite.app" and source.is_symlink() and source.resolve() == target:
        if not development_app(target, incoming=True):
            sys.exit("Installed Infinite does not match your configured identity.")
        verify(target)
        return
    if source.is_symlink() or not development_app(source, incoming=True):
        sys.exit(f"Expected an Infinite development bundle matching the configured signing identity at {source}")
    verify(source)
    if not install and (source == installed or target == installed):
        sys.exit("Use --install to update ~/Applications/Infinite.app")
    if source in target.parents or target in source.parents:
        sys.exit("Refusing to nest app bundles")
    if source == target:
        return
    if source.name != "Infinite.app" or target.name != "Infinite.app":
        sys.exit("Expected an Infinite.app bundle")

    stale = []
    if install or build in target.parents:
        for path in previous_builds():
            if path in (source, target):
                continue
            if path.is_symlink() and path.resolve() != installed:
                continue
            if path.is_symlink() or development_app(path):
                stale.append(path)

    link = build / "Infinite.app"
    if install and link != source and (link.exists() or link.is_symlink()) and link not in stale:
        sys.exit(f"Cannot create a link over {link}")
    if target.is_symlink() and (install or target.resolve() != installed):
        sys.exit(f"Refusing to replace an unrelated link at {target}")
    if target.exists() and not target.is_symlink() and not development_app(target):
        sys.exit(f"Refusing to replace a non-development bundle at {target}")
    running = subprocess.check_output(["ps", "-axo", "comm="], text=True).splitlines()
    for path in [source, target, *stale]:
        if not path.is_symlink() and str(path / "Contents/MacOS/Infinite") in running:
            sys.exit(f"Quit {path} before updating.")

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        old = Path(temp) / "previous"
        if target.exists() or target.is_symlink():
            target.rename(old)
        try:
            source.rename(target)
            verify(target)
        except BaseException:
            if not source.exists() and target.exists():
                target.rename(source)
            if old.exists() or old.is_symlink():
                old.rename(target)
            raise

    for path in stale:
        if path.is_symlink():
            path.unlink()
        else:
            shutil.rmtree(path)
    if install:
        build.mkdir(exist_ok=True)
        link.symlink_to(target)
        print(f"Installed {target}")

    # Retire empty preview directories, leaving any unrelated files alone.
    for path in [source, *stale]:
        if build in path.parent.parents:
            with suppress(OSError):
                path.parent.rmdir()


if __name__ == "__main__":
    source = Path(sys.argv[1])
    install = sys.argv[2] == "--install"
    target = installed if install else Path(sys.argv[2])
    # Serialize swaps and pruning across simultaneous local builds.
    with open(__file__, "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        publish(source.parent.resolve() / source.name, target.parent.resolve() / target.name, install)
