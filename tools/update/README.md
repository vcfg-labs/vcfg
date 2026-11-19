# VCFG Beta Self-Update: Static Server Contract & Release Playbook

## 1. Static Server Layout (Plain HTTP)
Any static HTTP server (`nginx`, `Caddy`, `Apache`, `S3`) can serve `/vcfg/beta/`:

```text
/var/www/vcfg/beta/
  manifest.json            # UTF-8 JSON (<= 16 KiB), LF endings
  manifest.sig             # 64-byte raw Ed25519 signature over manifest.json bytes
  blobs/
    <64-char-sha256>       # Content-addressed FSELF .prx binaries (deduplicated)
```

Transport security is NOT relied upon: plain HTTP is safe by construction because the launcher verifies the Ed25519 signature over `manifest.json` against compiled-in public keys (`launcher/src/update_keys.h`) and verifies exact size + FSELF magic + SHA-256 of every downloaded blob before switching live files.

Example `nginx` snippet:
```nginx
location /vcfg/beta/ {
    alias /var/www/vcfg/beta/;
    autoindex off;
    default_type application/octet-stream;
    add_header Cache-Control "no-cache" always;
}
location /vcfg/beta/blobs/ {
    alias /var/www/vcfg/beta/blobs/;
    autoindex off;
    default_type application/octet-stream;
    add_header Cache-Control "public, max-age=31536000, immutable" always;
}
```

## 2. One-Time Key Generation (Outside Git!)
```powershell
python tools/update/keygen.py --out-dir C:\vcfg-keys
```
- Paste the generated `k_update_pk_primary[32]` and `k_update_pk_next[32]` arrays into `launcher/src/update_keys.h`.
- Move `C:\vcfg-keys\vcfg_update_next_priv.pem` **offline** (encrypted USB / password manager).
- Keep `C:\vcfg-keys\vcfg_update_primary_priv.pem` outside the repo with restricted ACLs.

## 3. Publishing a Beta Plugin Update
Always upload `blobs/` **before** `manifest.json` and `manifest.sig` so clients never observe a manifest referencing an unuploaded blob:
```powershell
python tools/update/publish.py `
  --tree E:\ngfg\work\release `
  --key C:\vcfg-keys\vcfg_update_primary_priv.pem `
  --seq 1 `
  --min-launcher-build 1795000000 `
  --changelog "Improved pacing stability on 2-buffer titles" `
  --changelog-ru "Улучшена стабильность темпа кадров в играх с 2 буферами" `
  --out C:\vcfg-publish `
  --state-file C:\vcfg-keys\publish_state.json
```

## 4. Key-Leak Response Procedure
If `vcfg_update_primary_priv.pem` leaks:
1. Retrieve offline `vcfg_update_next_priv.pem` (already trusted by Slot 1 in existing launchers).
2. Publish a clean update signed with `next` at `seq` higher than any attacker-signed manifest.
3. Ship a new launcher PKG that promotes `next` to `k_update_pk_primary` and installs a brand-new offline `k_update_pk_next` (revoking the leaked primary key permanently).
