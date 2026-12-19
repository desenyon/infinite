"""One local, non-distribution signing identity for Infinite development builds."""
import fcntl
import hashlib
import os
from pathlib import Path
import re
import secrets
import ssl
import subprocess
import sys

NAME = "Infinite Local Development"
BUNDLE = "dev.infinite.app"
KEYCHAIN = Path.home() / "Library/Keychains/login.keychain-db"
PIN = Path.home() / "Library/Application Support/Infinite/development-signing.sha1"
CODESIGN = "/usr/bin/codesign"
SECURITY = "/usr/bin/security"
OPENSSL = "/usr/bin/openssl"


def configured():
    if PIN.is_symlink():
        raise SystemExit("Expected a regular Infinite signing identity file.")
    try:
        value = PIN.read_text().strip()
    except FileNotFoundError:
        return None
    if not re.fullmatch(r"[A-F0-9]{40}", value):
        raise SystemExit("The Infinite signing identity file is invalid. Keeping the installed build.")
    return value


def identities():
    # Self-signed development certificates do not need system trust. Only
    # accept this app's explicitly configured identity, never another app's.
    listing = subprocess.check_output([SECURITY, "find-identity", "-p", "codesigning", KEYCHAIN], text=True)
    pattern = r'^\s*\d+\) ([A-F0-9]{40}) "' + re.escape(NAME) + r'"'
    return set(re.findall(pattern, listing, flags=re.MULTILINE))


def create_identity():
    # Key material stays in anonymous pipes and the login Keychain. No
    # persistent private-key files or trust store edits. The importer requires
    # a nonempty PKCS#12 envelope password even over an anonymous pipe.
    result = subprocess.run([
        OPENSSL, "req", "-x509", "-newkey", "rsa:3072", "-sha256", "-nodes",
        "-config", "/dev/stdin", "-keyout", "/dev/stdout", "-days", "3650",
        "-subj", f"/CN={NAME}", "-addext", "basicConstraints=critical,CA:FALSE",
        "-addext", "keyUsage=critical,digitalSignature", "-addext", "extendedKeyUsage=critical,codeSigning",
    ], input=b"[req]\ndistinguished_name=dn\n[dn]\n", capture_output=True, check=True)
    pem = result.stdout
    start = pem.index(b"-----BEGIN CERTIFICATE-----")
    cert = ssl.PEM_cert_to_DER_cert(pem[start:].decode("ascii"))
    # codesign uses the certificate's SHA-1 fingerprint as a selector.
    fingerprint = hashlib.sha1(cert).hexdigest().upper()
    wrapper = secrets.token_hex(24)
    bundle = subprocess.run([OPENSSL, "pkcs12", "-export", "-name", NAME, "-passout", "pass:" + wrapper],
                            input=pem, stdout=subprocess.PIPE, check=True).stdout
    subprocess.run([SECURITY, "import", "/dev/stdin", "-f", "pkcs12", "-k", KEYCHAIN,
                    "-x", "-P", wrapper, "-T", CODESIGN], input=bundle, check=True)
    return fingerprint


def setup():
    pinned = configured()
    matches = identities()
    if pinned:
        if pinned not in matches:
            raise SystemExit("The original Infinite signing key is unavailable. No replacement was created.")
        print("Infinite's signing identity is already configured.")
        return
    if len(matches) > 1:
        raise SystemExit("Multiple Infinite development identities exist. Cannot safely choose one.")
    installed = Path.home() / "Applications/Infinite.app"
    if installed.exists() and signer(installed) not in matches | {"-"}:
        raise SystemExit("The installed app has a different signing identity. No replacement was created.")
    identity = next(iter(matches)) if matches else create_identity()
    if identity not in identities():
        raise SystemExit("The new Infinite identity could not be read from the login Keychain.")
    PIN.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with os.fdopen(os.open(PIN, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
        out.write(identity + "\n")
    print("Configured Infinite Local Development in your login Keychain.")


def signer(path):
    """Recognize only the exact local certificate requirement, or legacy ad hoc."""
    result = subprocess.run([CODESIGN, "-dvv", "-r-", path], capture_output=True, text=True)
    lines = result.stderr.splitlines() + result.stdout.splitlines()
    if result.returncode or f"Identifier={BUNDLE}" not in lines:
        return None
    if "Signature=adhoc" in lines:
        return "-"
    requirement = next((line for line in lines if line.startswith("designated => ")), "")
    match = re.fullmatch(r'designated => identifier "' + re.escape(BUNDLE)
                         + r'" and certificate leaf = H"([A-Fa-f0-9]{40})"', requirement)
    return match[1].upper() if match else None


def sign(path):
    identity = configured()
    command = [CODESIGN, "--force", "--identifier", BUNDLE, "--timestamp=none"]
    if identity:
        if identity not in identities():
            raise SystemExit("Infinite's pinned signing key is unavailable. No ad hoc fallback.")
        command += ["--keychain", KEYCHAIN]
    else:
        existing = Path.home() / "Applications/Infinite.app"
        if existing.exists() and signer(existing) != "-":
            raise SystemExit("Missing signing pin for installed Infinite. Run signing.py setup with the original key.")
    subprocess.run([*command, "--sign", identity or "-", path], check=True)
    if signer(path) != (identity or "-"):
        raise SystemExit("Unexpected Infinite code identity. Keeping the installed build.")


if __name__ == "__main__":
    if sys.argv[1:] == ["setup"]:
        with open(__file__, "rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            setup()
    elif len(sys.argv) == 3 and sys.argv[1] == "sign" and Path(sys.argv[2]).name == "Infinite.app":
        sign(Path(sys.argv[2]))
    else:
        sys.exit("Usage: signing.py setup | sign path/to/Infinite.app")
