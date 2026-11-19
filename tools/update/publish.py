#!/usr/bin/env python3
"""Publish a signed static beta plugin update directory for VCFG.

Produces a static tree ready to upload to any HTTP server (nginx, Caddy, Apache, S3):
  <out>/vcfg/beta/manifest.json
  <out>/vcfg/beta/manifest.sig          (64-byte raw Ed25519 signature over manifest.json)
  <out>/vcfg/beta/blobs/<sha256>        (content-addressed FSELF .prx blobs, deduplicated)

SAFETY REFUSALS (all enforced before writing anything to --out):
  1. Refuses dev builds (VERSION with dev/auto/dirty/test/wip/local, classic-dev paths, or dev-only markers).
  2. Refuses dirty git working trees (`git status --porcelain` must be empty).
  3. Refuses sequence numbers not strictly above the last published seq (--state-file and existing --out).
  4. Refuses private key files stored inside a git repository.
  5. Verifies PS4 FSELF magic (4f153d1d00010112) and size bounds on every PRX.
  6. Self-verifies manifest.sig against the derived Ed25519 public key before committing.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

FSELF_MAGIC = bytes.fromhex("4f153d1d00010112")
ED25519_SPKI_PREFIX = bytes.fromhex("302a300506032b6570032100")
MIN_BLOB = 64
MAX_BLOB = 32 * 1024 * 1024
MAX_MANIFEST = 16384

DEV_VERSION_RE = re.compile(r"(^|[-._])(dev|auto\d*|dirty|test\d*|wip|local)($|[-._])", re.IGNORECASE)
SAFE_VERSION_RE = re.compile(r"^[0-9A-Za-z._-]{1,31}$")
DEV_BINARY_MARKERS = (
    b"VCFG_DEV_BUILD",
    b"/data/bb_probe/remote.txt",
    b"remote_pad",
    b"/data/bb_probe/shot_req",
)

FILE_MAP = (
    ("vcfg16.prx", Path("build/vcfg/vcfg.prx")),
    ("vcfg_classic51.prx", Path("build/classic/vcfg_classic.prx")),
    ("vcfg_alt_16.prx", Path("build/classic/vcfg_classic.prx")),
)


def is_inside_git_repo(path: Path) -> bool:
    cur = path.resolve()
    for p in (cur, *cur.parents):
        if (p / ".git").exists():
            return True
    return False


def _find_openssl() -> str:
    exe = shutil.which("openssl")
    if exe:
        return exe
    for cand in (
        r"C:\Program Files\Git\mingw64\bin\openssl.exe",
        r"C:\Program Files\Git\usr\bin\openssl.exe",
    ):
        if Path(cand).is_file():
            return cand
    raise RuntimeError("Neither Python 'cryptography' nor 'openssl' CLI was found")


def sign_and_verify_ed25519(key_pem_path: Path, message: bytes) -> tuple[bytes, bytes]:
    """Return (sig_64_bytes, raw_pub_32_bytes) after signing AND self-verifying."""
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        priv = serialization.load_pem_private_key(key_pem_path.read_bytes(), password=None)
        if not isinstance(priv, Ed25519PrivateKey):
            raise RuntimeError("Private key is not an Ed25519 key")
        sig = priv.sign(message)
        pub = priv.public_key()
        pub.verify(sig, message)
        raw_pub = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        assert len(sig) == 64 and len(raw_pub) == 32
        return sig, raw_pub
    except ImportError:
        pass

    openssl = _find_openssl()
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        msg_p = td_p / "manifest.json"
        sig_p = td_p / "manifest.sig"
        pub_p = td_p / "pub.pem"
        pub_der_p = td_p / "pub.der"
        msg_p.write_bytes(message)

        subprocess.run(
            [openssl, "pkey", "-in", str(key_pem_path), "-pubout", "-out", str(pub_p)],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [openssl, "pkey", "-in", str(key_pem_path), "-pubout", "-outform", "DER", "-out", str(pub_der_p)],
            check=True,
            capture_output=True,
        )
        der = pub_der_p.read_bytes()
        if len(der) != 44 or not der.startswith(ED25519_SPKI_PREFIX):
            raise RuntimeError("Private key is not an Ed25519 key")
        raw_pub = der[12:]

        subprocess.run(
            [openssl, "pkeyutl", "-sign", "-inkey", str(key_pem_path), "-rawin",
             "-in", str(msg_p), "-out", str(sig_p)],
            check=True,
            capture_output=True,
        )
        sig = sig_p.read_bytes()
        if len(sig) != 64:
            raise RuntimeError(f"Expected 64-byte Ed25519 signature, got {len(sig)}")

        subprocess.run(
            [openssl, "pkeyutl", "-verify", "-pubin", "-inkey", str(pub_p), "-rawin",
             "-in", str(msg_p), "-sigfile", str(sig_p)],
            check=True,
            capture_output=True,
        )
        return sig, raw_pub


def check_git_clean(tree: Path) -> str:
    rev = subprocess.run(
        ["git", "-C", str(tree), "rev-parse", "--verify", "HEAD"],
        capture_output=True,
        text=True,
    )
    if rev.returncode != 0:
        raise RuntimeError(f"Not a valid git worktree: {tree} ({rev.stderr.strip()})")
    st = subprocess.run(
        ["git", "-C", str(tree), "status", "--porcelain"],
        capture_output=True,
        text=True,
    )
    if st.returncode != 0:
        raise RuntimeError(f"git status failed: {st.stderr.strip()}")
    if st.stdout.strip():
        raise RuntimeError(f"Refusing dirty git tree ({tree}):\n{st.stdout.strip()}")
    return rev.stdout.strip()


def validate_changelog(text: str, label: str) -> str:
    cleaned = text.strip()
    if not cleaned:
        raise RuntimeError(f"{label} must not be empty")
    if len(cleaned.encode("utf-8")) > 155:
        raise RuntimeError(f"{label} exceeds 155 UTF-8 bytes")
    if any(ord(c) < 0x20 for c in cleaned):
        raise RuntimeError(f"{label} must be a single line with no control characters")
    # Launcher TTF fonts cover U+0410..U+044F (А-Я, а-я) without Ё/ё; normalize safely.
    cleaned = cleaned.replace("\u0401", "\u0415").replace("\u0451", "\u0435")
    return cleaned


def read_last_seq(out_dir: Path, channel: str, state_file: Path | None) -> int:
    last = 0
    existing_manifest = out_dir / "vcfg" / channel / "manifest.json"
    if existing_manifest.is_file():
        try:
            doc = json.loads(existing_manifest.read_text(encoding="utf-8"))
            last = max(last, int(doc.get("seq", 0)))
        except Exception as exc:
            raise RuntimeError(f"Cannot parse existing manifest {existing_manifest}: {exc}") from exc
    if state_file and state_file.is_file():
        try:
            doc = json.loads(state_file.read_text(encoding="utf-8"))
            last = max(last, int(doc.get("last_seq", 0)))
        except Exception as exc:
            raise RuntimeError(f"Cannot parse state file {state_file}: {exc}") from exc
    return last


def publish(
    tree: Path,
    key_path: Path,
    seq: int,
    min_launcher_build: int,
    changelog_en: str,
    changelog_ru: str | None,
    out_dir: Path,
    channel: str = "beta",
    state_file: Path | None = None,
    allow_key_in_repo: bool = False,
) -> dict:
    tree = tree.resolve()
    key_path = key_path.resolve()
    out_dir = out_dir.resolve()

    if channel != "beta":
        raise RuntimeError(f"Unsupported channel '{channel}' (only 'beta' is supported)")
    if seq <= 0:
        raise RuntimeError(f"seq must be >= 1 (got {seq})")
    if min_launcher_build <= 0:
        raise RuntimeError(f"min_launcher_build must be > 0 (got {min_launcher_build})")
    if not key_path.is_file():
        raise RuntimeError(f"Private key file not found: {key_path}")
    if not allow_key_in_repo and is_inside_git_repo(key_path):
        raise RuntimeError(f"Refusing private key stored inside a git repository: {key_path}")

    git_rev = check_git_clean(tree)

    ver_file = tree / "VERSION"
    if not ver_file.is_file():
        raise RuntimeError(f"VERSION file missing in {tree}")
    version = ver_file.read_text(encoding="utf-8").strip()
    if not SAFE_VERSION_RE.fullmatch(version):
        raise RuntimeError(f"Invalid VERSION string: {version!r}")
    if DEV_VERSION_RE.search(version):
        raise RuntimeError(f"Refusing dev/auto/test build VERSION={version!r} for public channel '{channel}'")

    cl_en = validate_changelog(changelog_en, "--changelog")
    cl_ru = validate_changelog(changelog_ru if changelog_ru else cl_en, "--changelog-ru")

    last_seq = read_last_seq(out_dir, channel, state_file)
    if seq <= last_seq:
        raise RuntimeError(f"Refusing non-monotonic seq={seq} (must be strictly > last_seq={last_seq})")

    blobs: dict[str, bytes] = {}
    file_entries: list[dict] = []
    for target_name, rel_src in FILE_MAP:
        src = tree / rel_src
        if not src.is_file():
            raise RuntimeError(f"Built plugin missing: {src}")
        data = src.read_bytes()
        if len(data) < MIN_BLOB or len(data) > MAX_BLOB:
            raise RuntimeError(f"Plugin size out of range for {src}: {len(data)} bytes")
        if not data.startswith(FSELF_MAGIC):
            raise RuntimeError(
                f"FSELF magic check failed for {src}: got {data[:8].hex()}, expected {FSELF_MAGIC.hex()}"
            )
        for marker in DEV_BINARY_MARKERS:
            if marker in data:
                raise RuntimeError(f"Refusing dev-instrumented binary {src} (contains marker {marker!r})")
        sha = hashlib.sha256(data).hexdigest()
        blobs[sha] = data
        file_entries.append({"name": target_name, "size": len(data), "sha256": sha})

    manifest_obj = {
        "schema": "vcfg-update-v1",
        "channel": channel,
        "seq": seq,
        "version": version,
        "min_launcher_build": min_launcher_build,
        "changelog_en": cl_en,
        "changelog_ru": cl_ru,
        "files": file_entries,
    }
    manifest_bytes = (json.dumps(manifest_obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(manifest_bytes) > MAX_MANIFEST:
        raise RuntimeError(f"Manifest too large ({len(manifest_bytes)} > {MAX_MANIFEST} bytes)")

    sig_bytes, raw_pub = sign_and_verify_ed25519(key_path, manifest_bytes)

    chan_dir = out_dir / "vcfg" / channel
    blobs_dir = chan_dir / "blobs"
    blobs_dir.mkdir(parents=True, exist_ok=True)

    # Write blobs first (content-addressed, immutable), then manifest + sig atomically.
    for sha, data in blobs.items():
        bp = blobs_dir / sha
        if not bp.is_file() or hashlib.sha256(bp.read_bytes()).hexdigest() != sha:
            tmp = blobs_dir / f"{sha}.tmp"
            tmp.write_bytes(data)
            os.replace(tmp, bp)

    m_tmp = chan_dir / "manifest.json.tmp"
    s_tmp = chan_dir / "manifest.sig.tmp"
    m_tmp.write_bytes(manifest_bytes)
    s_tmp.write_bytes(sig_bytes)
    os.replace(m_tmp, chan_dir / "manifest.json")
    os.replace(s_tmp, chan_dir / "manifest.sig")

    if state_file:
        state_file = state_file.resolve()
        state_file.parent.mkdir(parents=True, exist_ok=True)
        st_obj = {
            "last_seq": seq,
            "version": version,
            "channel": channel,
            "git_rev": git_rev,
            "pubkey_hex": raw_pub.hex(),
            "published_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
        st_tmp = state_file.with_suffix(state_file.suffix + ".tmp")
        st_tmp.write_bytes((json.dumps(st_obj, indent=2) + "\n").encode("utf-8"))
        os.replace(st_tmp, state_file)

    return {
        "version": version,
        "seq": seq,
        "git_rev": git_rev,
        "pubkey_hex": raw_pub.hex(),
        "manifest_path": str(chan_dir / "manifest.json"),
        "sig_path": str(chan_dir / "manifest.sig"),
        "unique_blobs": len(blobs),
        "download_bytes": sum(len(d) for d in blobs.values()),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Publish a signed static VCFG beta update directory")
    ap.add_argument("--tree", required=True, help="Clean built git worktree (contains build/vcfg and build/classic)")
    ap.add_argument("--key", required=True, help="Path to Ed25519 private key PEM (outside git repo)")
    ap.add_argument("--seq", required=True, type=int, help="Monotonically increasing sequence number (> last_seq)")
    ap.add_argument("--min-launcher-build", required=True, type=int, help="Minimum VCFG_BUILD_EPOCH required")
    ap.add_argument("--changelog", required=True, help="Single-line English changelog")
    ap.add_argument("--changelog-ru", default="", help="Optional single-line Russian changelog")
    ap.add_argument("--out", required=True, help="Output directory to stage static files for upload")
    ap.add_argument("--channel", default="beta", help="Update channel (default: beta)")
    ap.add_argument("--state-file", default="", help="Optional publish state JSON tracking last_seq")
    args = ap.parse_args(argv)

    try:
        res = publish(
            tree=Path(args.tree),
            key_path=Path(args.key),
            seq=args.seq,
            min_launcher_build=args.min_launcher_build,
            changelog_en=args.changelog,
            changelog_ru=args.changelog_ru or None,
            out_dir=Path(args.out),
            channel=args.channel,
            state_file=Path(args.state_file) if args.state_file else None,
        )
    except Exception as exc:
        print(f"PUBLISH REFUSED: {exc}", file=sys.stderr)
        return 1

    mb = res["download_bytes"] / (1024 * 1024)
    print(f"[PUBLISH OK] version={res['version']} seq={res['seq']} git={res['git_rev'][:10]}")
    print(f"             pubkey={res['pubkey_hex']}")
    print(f"             blobs={res['unique_blobs']} unique ({mb:.2f} MB download)")
    print(f"             manifest={res['manifest_path']}")
    print(f"             sig={res['sig_path']}")
    print("Upload blobs BEFORE manifest+sig so clients never see a manifest pointing at missing blobs:")
    print(f"  rsync -av {Path(args.out).resolve() / 'vcfg' / args.channel / 'blobs'}/ <server>:/var/www/vcfg/{args.channel}/blobs/")
    print(f"  rsync -av {Path(args.out).resolve() / 'vcfg' / args.channel / 'manifest.json'} {Path(args.out).resolve() / 'vcfg' / args.channel / 'manifest.sig'} <server>:/var/www/vcfg/{args.channel}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
