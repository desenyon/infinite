"""Build a relocatable host from a uv-managed Python and locked runtime wheels."""
from pathlib import Path
import shutil
import subprocess
import sys

repo = Path(__file__).resolve().parents[2]
dest = Path(sys.argv[1]).resolve()
base = Path(sys.base_prefix)
version = f"python{sys.version_info.major}.{sys.version_info.minor}"
if not (base / "BUILD").is_file() or not (base / "bin" / version).is_file():
    sys.exit("Use a uv-managed CPython for the bundled runtime")
(dest / "bin").mkdir(parents=True)
shutil.copy2(base / "bin" / version, dest / "bin/python")
shutil.copytree(base / "lib", dest / "lib", symlinks=True,
                ignore=shutil.ignore_patterns("site-packages", "__pycache__", "*.a"))
site = dest / "lib" / version / "site-packages"
requirements = subprocess.check_output(
    ["uv", "export", "--locked", "--no-dev", "--no-emit-project", "--extra", "macos", "--extra", "web"],
    cwd=repo)
subprocess.run(["uv", "pip", "install", "--target", str(site), "--python", sys.executable,
                "--require-hashes", "--no-deps", "--link-mode", "copy", "-r", "-"],
               cwd=repo, check=True, input=requirements)
shutil.rmtree(site / "bin", ignore_errors=True)
shutil.copytree(repo / "src/infinite", site / "infinite", ignore=shutil.ignore_patterns("__pycache__"))
launcher = dest / "infinite"
launcher.write_text("""#!/bin/sh
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
exec "$here/bin/python" -I -B -u -m infinite.cli "$@"
""")
launcher.chmod(0o755)
subprocess.run([dest / "bin/python", "-IB", "-c",
                "import sys, infinite, Quartz, Vision, jwt, playwright, cryptography; "
                "assert infinite.__file__.startswith(sys.argv[1])", str(site)], cwd="/", check=True,
               env={"PATH":"/bin:/usr/bin"})
