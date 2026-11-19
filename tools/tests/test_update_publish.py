#!/usr/bin/env python3
"""Host tests for tools/update/keygen.py and tools/update/publish.py (offline, zero network).

Covers:
  1. keygen.py refuses writing private keys inside any git repository.
  2. keygen.py generates primary + standby next Ed25519 keypairs and C header snippet outside git.
  3. publish.py refuses private key inside git repo.
  4. publish.py refuses dev/auto/dirty/test VERSION strings.
  5. publish.py refuses dev-instrumented PRX binaries (remote_pad / VCFG_DEV_BUILD markers).
  6. publish.py refuses dirty git trees.
  7. publish.py refuses non-FSELF PRX binaries.
  8. publish.py publishes valid static layout (/vcfg/beta/manifest.json + manifest.sig + deduplicated blobs),
     normalizes Ё/ё in Russian changelog, and signature verifies with OpenSSL pkeyutl -verify.
  9. publish.py refuses same or lower seq (both via --state-file and via existing manifest.json in --out).
 10. publish.py succeeds on seq + 1 and with standby `next` rotation key.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "update"))
import keygen  # noqa: E402
import publish as pub  # noqa: E402

FSELF = bytes.fromhex("4f153d1d00010112")


def init_clean_repo(path: pathlib.Path, version: str) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(path), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "test@local"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Test"], check=True)
    (path / ".gitignore").write_bytes(b"build/\n")
    (path / "VERSION").write_bytes((version + "\n").encode("utf-8"))
    subprocess.run(["git", "-C", str(path), "add", ".gitignore", "VERSION"], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-q", "-m", "init"], check=True)


def write_built_prx(repo: pathlib.Path, new_bytes: bytes, classic_bytes: bytes) -> None:
    (repo / "build" / "vcfg").mkdir(parents=True, exist_ok=True)
    (repo / "build" / "classic").mkdir(parents=True, exist_ok=True)
    (repo / "build" / "vcfg" / "vcfg.prx").write_bytes(new_bytes)
    (repo / "build" / "classic" / "vcfg_classic.prx").write_bytes(classic_bytes)


def expect_fail(fn, contains: str) -> None:
    try:
        fn()
    except Exception as exc:
        assert contains.lower() in str(exc).lower(), f"Expected {contains!r} in error: {exc}"
        return
    raise AssertionError(f"Expected failure containing {contains!r}, but succeeded")


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        base = pathlib.Path(td)
        keys_dir = base / "keys_outside_git"
        repo = base / "worktree"
        out_dir = base / "static_out"
        state_file = keys_dir / "publish_state.json"

        # 1. keygen refuses inside git repo
        init_clean_repo(repo, "2.37-beta16")
        rc_bad = keygen.main(["--out-dir", str(repo / "badkeys")])
        assert rc_bad != 0, "keygen must refuse writing private keys inside a git repo"
        assert not (repo / "badkeys").exists()

        # 2. keygen succeeds outside git repo (primary + next)
        rc_ok = keygen.main(["--out-dir", str(keys_dir)])
        assert rc_ok == 0
        prim_priv = keys_dir / "vcfg_update_primary_priv.pem"
        next_priv = keys_dir / "vcfg_update_next_priv.pem"
        prim_pub = keys_dir / "vcfg_update_primary_pub.pem"
        next_pub = keys_dir / "vcfg_update_next_pub.pem"
        assert prim_priv.is_file() and next_priv.is_file()
        assert len((keys_dir / "vcfg_update_primary_pub.hex").read_text().strip()) == 64
        assert len((keys_dir / "vcfg_update_next_pub.hex").read_text().strip()) == 64
        snip = (keys_dir / "update_keys_snippet.h").read_text()
        assert "k_update_pk_primary[32]" in snip and "k_update_pk_next[32]" in snip

        prx_new = FSELF + b"NEW_ENGINE_PAYLOAD" * 80
        prx_cls = FSELF + b"CLASSIC_ENGINE_PAYLOAD" * 120
        write_built_prx(repo, prx_new, prx_cls)

        # 3. publish refuses key inside git repo
        bad_key = repo / "leaked.pem"
        bad_key.write_bytes(prim_priv.read_bytes())
        expect_fail(
            lambda: pub.publish(repo, bad_key, 1, 1795000000, "test", None, out_dir),
            "inside a git repository",
        )
        bad_key.unlink()

        # 4. publish refuses dirty git tree
        (repo / "dirty.txt").write_bytes(b"untracked\n")
        expect_fail(
            lambda: pub.publish(repo, prim_priv, 1, 1795000000, "test", None, out_dir),
            "dirty git tree",
        )
        (repo / "dirty.txt").unlink()

        # 5. publish refuses dev/auto/test VERSION
        for bad_ver in ("2.37-auto10", "2.37-dev", "2.37-dirty", "2.37-test1"):
            (repo / "VERSION").write_bytes((bad_ver + "\n").encode("utf-8"))
            subprocess.run(["git", "-C", str(repo), "commit", "-am", f"ver {bad_ver}", "-q"], check=True)
            expect_fail(
                lambda: pub.publish(repo, prim_priv, 1, 1795000000, "test", None, out_dir),
                "dev/auto/test",
            )
        (repo / "VERSION").write_bytes(b"2.37-beta16\n")
        subprocess.run(["git", "-C", str(repo), "commit", "-am", "beta16", "-q"], check=True)

        # 6. publish refuses dev-instrumented PRX binary
        write_built_prx(repo, prx_new, FSELF + b"xxx/data/bb_probe/remote.txtxxx" * 20)
        expect_fail(
            lambda: pub.publish(repo, prim_priv, 1, 1795000000, "test", None, out_dir),
            "dev-instrumented",
        )

        # 7. publish refuses bad FSELF magic
        write_built_prx(repo, b"\x7fELF" + b"A" * 500, prx_cls)
        expect_fail(
            lambda: pub.publish(repo, prim_priv, 1, 1795000000, "test", None, out_dir),
            "FSELF magic",
        )
        write_built_prx(repo, prx_new, prx_cls)

        # 8. clean publish (seq=1) + deduplicated blobs + Ё->Е normalization + OpenSSL independent verify
        res1 = pub.publish(
            repo,
            prim_priv,
            seq=1,
            min_launcher_build=1795000000,
            changelog_en="Beta 16 pacing fix",
            changelog_ru="Надёжный автооткат",
            out_dir=out_dir,
            state_file=state_file,
        )
        assert res1["seq"] == 1 and res1["unique_blobs"] == 2
        assert res1["download_bytes"] == len(prx_new) + len(prx_cls)

        chan = out_dir / "vcfg" / "beta"
        man_bytes = (chan / "manifest.json").read_bytes()
        sig_bytes = (chan / "manifest.sig").read_bytes()
        assert len(sig_bytes) == 64
        man = json.loads(man_bytes.decode("utf-8"))
        assert man["schema"] == "vcfg-update-v1"
        assert man["channel"] == "beta"
        assert man["seq"] == 1
        assert man["version"] == "2.37-beta16"
        assert man["min_launcher_build"] == 1795000000
        assert "\u0451" not in man["changelog_ru"] and "Надежный" in man["changelog_ru"]
        assert len(man["files"]) == 3
        sha_new = hashlib.sha256(prx_new).hexdigest()
        sha_cls = hashlib.sha256(prx_cls).hexdigest()
        assert (chan / "blobs" / sha_new).read_bytes() == prx_new
        assert (chan / "blobs" / sha_cls).read_bytes() == prx_cls

        openssl = pub._find_openssl()
        subprocess.run(
            [openssl, "pkeyutl", "-verify", "-pubin", "-inkey", str(prim_pub), "-rawin",
             "-in", str(chan / "manifest.json"), "-sigfile", str(chan / "manifest.sig")],
            check=True,
            capture_output=True,
        )

        # 9. refuses same or lower seq (both via state_file and via existing manifest in out_dir)
        expect_fail(
            lambda: pub.publish(repo, prim_priv, 1, 1795000000, "dup", None, out_dir, state_file=state_file),
            "non-monotonic",
        )
        expect_fail(
            lambda: pub.publish(repo, prim_priv, 1, 1795000000, "dup", None, out_dir, state_file=None),
            "non-monotonic",
        )

        # 10. seq=2 signed with standby `next` rotation key
        (repo / "VERSION").write_bytes(b"2.37-beta17\n")
        subprocess.run(["git", "-C", str(repo), "commit", "-am", "beta17", "-q"], check=True)
        res2 = pub.publish(
            repo,
            next_priv,
            seq=2,
            min_launcher_build=1795000000,
            changelog_en="Key rotation release",
            changelog_ru="Релиз со сменным ключом",
            out_dir=out_dir,
            state_file=state_file,
        )
        assert res2["seq"] == 2
        subprocess.run(
            [openssl, "pkeyutl", "-verify", "-pubin", "-inkey", str(next_pub), "-rawin",
             "-in", str(chan / "manifest.json"), "-sigfile", str(chan / "manifest.sig")],
            check=True,
            capture_output=True,
        )

    print("test_update_publish: keygen, publish refusals (dev/dirty/seq/FSELF/key-in-repo), dedup blobs, OpenSSL Ed25519 verify & rotation: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
