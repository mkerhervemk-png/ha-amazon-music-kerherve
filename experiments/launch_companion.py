"""One-time local setup for the experimental, read-only browser companion.

Run as the owner of the dedicated workstation, outside Home Assistant.
Never needs administrator/root access; does not change firewall, start
services automatically, sign in, store Amazon credentials or export cookies.
"""
from __future__ import annotations

import argparse
import ipaddress
import os
import secrets
import ssl
import subprocess
import sys
import venv
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REQUIREMENTS = ("aiohttp>=3.9,<4", "playwright>=1.50,<2", "cryptography>=42,<51")


def default_root() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ADRIA" / "AmazonMusic"
    return Path.home() / ".local" / "share" / "adria-amazon"


def check_host(host: str) -> str:
    ip = ipaddress.ip_address(host)
    local_ranges = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
    if not (ip.is_loopback or any(ip in ipaddress.ip_network(net) for net in local_ranges)):
        raise ValueError("Provide a specific, local/private IP address, not a wildcard.")
    return str(ip)


def private_root(root: Path) -> Path:
    root = root.expanduser()
    if root.is_symlink():
        raise ValueError("The private data directory must not be a symbolic link.")
    root = root.resolve()
    if root == REPO or REPO in root.parents:
        raise ValueError("Private session data must be outside the Git repository.")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not root.is_dir():
        raise ValueError("Private data location is not a directory.")
    if os.name == "posix" and (root.stat().st_mode & 0o077 or root.stat().st_uid != os.getuid()):
        raise ValueError("The session directory must be owned by you and private (0700).")
    return root


def private_file(path: Path) -> None:
    if path.is_symlink():
        raise ValueError("Refusing symbolic links for pairing material.")
    if path.exists():
        if not path.is_file():
            raise ValueError("Pairing material must be a regular file.")
        if os.name == "posix" and (path.stat().st_mode & 0o077 or path.stat().st_uid != os.getuid()):
            raise ValueError("Pairing material must be private and user-owned (0600).")


def write_new(path: Path, data: bytes) -> None:
    """Create exactly once, with private permissions; never replace credentials."""
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)


def prepare_material(root: Path, host: str) -> str:
    """Create pairing only once and return the public SHA-256 TLS fingerprint."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    address = ipaddress.ip_address(check_host(host))
    root = private_root(root)
    tokenfile, certfile, keyfile = (root / n for n in ("pairing.token", "bridge.crt", "bridge.key"))
    for path in (tokenfile, certfile, keyfile):
        private_file(path)
    # Detect interrupted/manual certificate setup before writing anything.
    if certfile.exists() != keyfile.exists():
        raise ValueError("Certificate/key pair is incomplete; recover it manually, never regenerate silently.")
    if tokenfile.exists():
        token = tokenfile.read_text(encoding="utf-8").strip()
        if len(token) < 32 or any(ord(c) < 33 or ord(c) > 126 for c in token):
            raise ValueError("Invalid existing pairing token; manual recovery required.")
    if certfile.exists():
        cert = x509.load_pem_x509_certificate(certfile.read_bytes())
        now = datetime.now(timezone.utc)
        if not cert.not_valid_before_utc <= now < cert.not_valid_after_utc:
            raise ValueError("Existing certificate is not valid now; renew and re-pair explicitly.")
        # Require the key actually corresponds to the certificate.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certfile, keyfile)
    else:
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "adria-amazon-local")])
        now = datetime.now(timezone.utc)
        cert = (
            x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256())
        )
        write_new(keyfile, key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        write_new(certfile, cert.public_bytes(serialization.Encoding.PEM))
    if not tokenfile.exists():
        write_new(tokenfile, (secrets.token_hex(32) + "\n").encode())
    return cert.fingerprint(hashes.SHA256()).hex()


def environment_python(root: Path) -> Path:
    environment = root / "venv"
    if environment.is_symlink():
        raise ValueError("The virtual environment must not be a symbolic link.")
    executable = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not executable.is_file():
        if environment.exists():
            raise ValueError("Incomplete virtual environment: inspect it before creating another.")
        venv.EnvBuilder(with_pip=True).create(environment)
    return executable


def run_command(args: list[str], *, quiet: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=True,
                          stdout=subprocess.DEVNULL if quiet else None,
                          stderr=subprocess.DEVNULL if quiet else None)


def dependency_probe(python: Path) -> bool:
    try:
        run_command([str(python), "-c", "import aiohttp, playwright, cryptography"], quiet=True)
        return True
    except subprocess.CalledProcessError:
        return False


def browser_probe(python: Path) -> bool:
    snippet = (
        "import os; from playwright.sync_api import sync_playwright; "
        "p=sync_playwright().start(); ok=os.path.isfile(p.chromium.executable_path); "
        "p.stop(); raise SystemExit(0 if ok else 1)"
    )
    try:
        run_command([str(python), "-c", snippet], quiet=True)
        return True
    except subprocess.CalledProcessError:
        return False


def host_url(host: str, port: int) -> str:
    addr = ipaddress.ip_address(host)
    return f"https://[{host}]:{port}" if addr.version == 6 else f"https://{host}:{port}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=default_root())
    parser.add_argument("--host", default="127.0.0.1", help="Specific local IP; loopback by default")
    parser.add_argument("--port", type=int, default=8643)
    parser.add_argument("--prepare-only", action="store_true", help="Install dependencies and generate pairing; do not launch")
    parser.add_argument("--headless", action="store_true", help="Use only after manual sign-in")
    parser.add_argument("--browser-executable", default=None, help="Optional trusted Chromium on this workstation")
    parser.add_argument("--dry-run", action="store_true", help="Show the plan without changing files or network")
    parser.add_argument("--setup-finished", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        host = check_host(args.host)
        if not 1024 <= args.port <= 65535:
            raise ValueError("Use a non-privileged port between 1024 and 65535.")
        if args.dry_run:
            print("DRY RUN — venv/browser setup, private pairing, optional launch; no writes.")
            print("Listen on:", host_url(host, args.port))
            print("No Amazon credential prompts, firewall changes, or system restart.")
            return
        if os.name == "posix" and os.geteuid() == 0:
            raise ValueError("Run as the regular workstation user, not root.")
        if sys.version_info < (3, 10):
            raise ValueError("Python 3.10+ is required.")
        root = private_root(args.root)
        if not args.setup_finished:
            python = environment_python(root)
            if not dependency_probe(python):
                run_command([str(python), "-m", "pip", "install", *REQUIREMENTS])
            if not args.browser_executable and not browser_probe(python):
                run_command([str(python), "-m", "playwright", "install", "chromium"])
            # Continue in the prepared environment, with precisely the same arguments.
            run_command([str(python), str(Path(__file__).resolve()), *sys.argv[1:], "--setup-finished"])
            return
        fingerprint = prepare_material(root, host)
        print("\nAdresse HTTPS :", host_url(host, args.port), flush=True)
        print("Empreinte SHA-256 du certificat :", fingerprint, flush=True)
        print("Jeton d'appairage : ouvrir localement", root / "pairing.token", flush=True)
        print("Ne jamais envoyer le jeton, le profil ou la clé privée dans un chat.", flush=True)
        if ipaddress.ip_address(host).is_loopback:
            print("Mode test local : HA distant ne peut pas joindre cette adresse.", flush=True)
        if args.prepare_only:
            return
        command = [
            sys.executable, str(REPO / "experiments" / "browser_companion.py"),
            "--profile", str(root / "profile"), "--token-file", str(root / "pairing.token"),
            "--tls-cert", str(root / "bridge.crt"), "--tls-key", str(root / "bridge.key"),
            "--host", host, "--port", str(args.port),
        ]
        if args.headless:
            command.append("--headless")
        if args.browser_executable:
            command.extend(("--browser-executable", args.browser_executable))
        print("Le navigateur va ouvrir le site officiel Amazon : connectez-vous vous-même.", flush=True)
        run_command(command)
    except KeyboardInterrupt:
        return
    except (ValueError, OSError, subprocess.CalledProcessError):
        print("Préparation impossible. Vérifier Python, accès réseau, profil privé, certificat et Chromium. Aucun secret n'est affiché.", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
