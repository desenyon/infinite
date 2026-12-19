"""Try simultaneous direct launches only while the installed app owns its lock."""
import fcntl
from pathlib import Path
import subprocess


home = Path.home()
executable = home / "Applications/Infinite.app/Contents/MacOS/Infinite"
lock = home / "Library/Application Support/Infinite/app.lock"


def owners():
    processes = subprocess.check_output(["ps", "-axo", "pid=,comm="], text=True)
    return [row.split(None, 1)[0] for row in processes.splitlines()
            if row.strip().endswith("/Contents/MacOS/Infinite")]


with lock.open("rb") as handle:
    try:
        fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        pass
    else:
        raise SystemExit("Open the latest installed app first.")

before = owners()
assert len(before) == 1, before
children = []
try:
    for _ in range(8):
        children.append(subprocess.Popen([executable, "-handsFree", "NO"], stderr=subprocess.PIPE,
                                         stdout=subprocess.DEVNULL, text=True))
    for child in children:
        _, message = child.communicate(timeout=6)
        assert child.returncode == 0 and "Infinite is already running" in message, message
    assert owners() == before
    print("Eight duplicate launches declined. Original UI owner unchanged.")
finally:
    for child in children:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=5)
