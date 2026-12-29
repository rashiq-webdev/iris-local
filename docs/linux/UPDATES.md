# Updates on Linux

Nothing updates by itself. No timer, no service, no check at start-up. You run a command; it does what it says.

## Check and download

    python3 scripts/linux/check_update.py check    --manifest https://example.org/iris/manifest.json
    python3 scripts/linux/check_update.py download --manifest https://example.org/iris/manifest.json

The manifest URL comes from `--manifest`, else `$IRIS_UPDATE_MANIFEST`, else the setting `linux_update_manifest_url` in
`DATA/settings.json`. **There is no default.** With none of them set the script says so and exits 0 without any network call.

Manifest (JSON, at most 64 KiB): `{"version": "2.1.0", "url": "iris-2.1.0.tar.gz", "sha256": "<64 hex>", "notes": "..."}`.
A beta is written `2.0.0-beta.6`; the order is the one in `jarvis_core/version.py`. `url` may be relative to the manifest. Allowed: `https://`, `file://`, and `http://` only to localhost (tests).

`download` fetches the archive (at most 1 GiB) to `DATA/updates/`, computes its SHA-256 and compares it to the manifest.
On a mismatch it deletes the file and exits 3. It never installs. The checksum protects against a damaged or tampered
download, not against a compromised release server (the manifest and archive come from the same place; there is no
signature yet).

## Install, keep the old version, roll back

    scripts/linux/install.sh --update --manifest URL        # download + verify + install
    scripts/linux/install.sh --update --source FILE.tar.gz  # a tarball you already have
    scripts/linux/install.sh --rollback                     # swap back to the previous version

`--update` needs an explicit source; it refuses to run with neither. The old app moves to `DATA/app.prev` (one
generation). `--rollback` swaps `app` and `app.prev` and restarts the user service. Python packages and your data are not
rolled back; if an older version needs older packages, update to its tarball again. `uninstall.sh` removes `app.prev` and
`updates/` too. Evidence: unit tests (`tests/test_linux_update.py`, loopback and file:// fixtures, no internet); the
installer's `--update` and `--rollback` paths are syntax-checked and dry-run only, not run against a real install.
