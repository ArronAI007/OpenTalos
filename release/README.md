# OpenTalos Release Builds

Current v1 release target: **macOS** (`x86_64` and `arm64`). Linux and Windows
desktop packaging are deferred for now.

The M8 release pipeline builds one self-contained desktop application per
platform. PyInstaller runs the Python API, Gateway, and desktop shell from one
executable. Next.js runs from its standalone output with the bundled Node.js
executable.

## Build Locally

macOS:

```bash
uv sync --group dev --extra eval
pnpm -C apps/web install --frozen-lockfile
uv run python scripts/build_release.py
```

The default output is `dist/releases/OpenTalos-0.1.1-macos-<arch>.dmg`.
Each build also writes a version-independent `latest/download` alias, such as
`OpenTalos-macos-<arch>.dmg`, with its own `.sha256` file.

Linux and Windows use the same command on their native build hosts (currently
deferred for v1; packaging requires `dpkg-deb` on Linux and Inno Setup 6 on
Windows). Without a paid Apple Developer Program account, build with
`ALLOW_UNSIGNED`/`-unsigned.` tag as an unsigned preview; see `UNSIGNED_NOTICE`.

Useful options:

```text
--skip-web-build       reuse apps/web/.next/standalone
--skip-python          only refresh the platform package from dist/OpenTalos
--sign-macos           code-sign the app and DMG
--notarize-macos       submit the signed artifacts to Apple
```

## Smoke Test the Build

Build into a throwaway directory so `dist/` stays untouched, then run the
packaged app end to end. These steps were last verified on macOS (x86_64)
with PyInstaller 6.22 and Node 24.

```bash
# 1. Full build (web -> PyInstaller -> dmg), ~6 minutes on a laptop.
uv run python scripts/build_release.py \
  --version 0.1.1-smoke --build-number 99 \
  --dist-dir /tmp/ot-release/dist --work-dir /tmp/ot-release/work

# Rebuilding after a Python-only change can reuse the Next.js output (~3 min):
#   ... --skip-web-build
```

Check the artifacts:

```bash
cd /tmp/ot-release/dist
ls -lh releases/                      # dmg, .sha256, version-independent alias
shasum -a 256 -c releases/OpenTalos-0.1.1-smoke-macos-$(uname -m | sed 's/x86_64/x86_64/').dmg.sha256
codesign --verify --deep --strict OpenTalos.app        # adhoc signature is fine
cat OpenTalos.app/Contents/Resources/version.json      # 0.1.1-smoke
```

Mount the DMG and confirm the installer payload:

```bash
hdiutil attach -nobrowse -readonly -mountpoint /tmp/ot-release/mnt \
  releases/OpenTalos-0.1.1-smoke-macos-x86_64.dmg
ls /tmp/ot-release/mnt                 # OpenTalos.app, Applications, Uninstall command
sh -n "/tmp/ot-release/mnt/Uninstall OpenTalos.command"
hdiutil detach /tmp/ot-release/mnt
```

Run the frozen app on isolated ports and data (never the real
`~/Library/Application Support/OpenTalos`):

```bash
mkdir -p /tmp/ot-release/data

# Startup smoke: services -> window -> exit, ~20s, expect exit code 0.
OPENTALOS_DATA_DIR=/tmp/ot-release/data \
API_PORT=19400 GATEWAY_PORT=14421 AGENTEVAL_PORT=19440 WEB_PORT=14010 \
  /tmp/ot-release/dist/OpenTalos.app/Contents/MacOS/OpenTalos \
  --smoke-test --no-tray
echo "exit=$?"

# Live check: keep the window hidden, then probe the bundled services.
OPENTALOS_DATA_DIR=/tmp/ot-release/data2 \
API_PORT=19401 GATEWAY_PORT=14422 AGENTEVAL_PORT=19441 WEB_PORT=14011 \
  /tmp/ot-release/dist/OpenTalos.app/Contents/MacOS/OpenTalos \
  --tray-only --no-tray &
curl -sf  http://127.0.0.1:19401/health          # {"status": "ok"}
curl -sf  http://127.0.0.1:14422/health          # {"status": "ok", "service": "gateway"}
curl -sf  http://127.0.0.1:19441/health          # {"status": "ok"}
curl -sf  http://127.0.0.1:19441/capabilities    # Inspect agent evaluation
curl -sf -o /dev/null http://127.0.0.1:14011/usage   # 200 from bundled Next.js
```

Expected timings on a warm machine: API healthy in 6-9s, web 200 within ~20s,
`--smoke-test` total ~20s.

Finally verify shutdown does not orphan services (regression: SIGTERM used to
leave API/gateway/web running):

```bash
pkill -TERM -f "OpenTalos.app/Contents/MacOS/OpenTalos --tray-only"
sleep 8
lsof -nP -iTCP:19401 -iTCP:14422 -iTCP:19441 -iTCP:14011 -sTCP:LISTEN   # must be empty
```

Clean up:

```bash
rm -rf /tmp/ot-release
```

What these steps do **not** cover (run them on real release candidates):

- `--sign-macos` / `--notarize-macos` with Apple credentials, and the Windows
  (`Inno Setup`) or Linux (`dpkg-deb`) packages.
- Installing from the DMG into `/Applications`, Gatekeeper first launch, and
  the auto-update manifest flow.
- Running `--uninstall`: it touches Agent-owned configuration snapshots, so
  only exercise it against a disposable home directory.

## Update Signing

Generate an update signing key once, then keep the private key outside the
repository:

```bash
uv run python scripts/sign_release_manifest.py \
  --generate-key-dir /secure/path/opentalos-update-keys
```

The release workflow derives `release/update-public-key.pem` from the private
key stored in the release secret `OPENTALOS_UPDATE_PRIVATE_KEY`, then embeds
that public key in the app. Do not commit the private key.

Create a signed manifest:

```bash
uv run python scripts/sign_release_manifest.py \
  --artifact dist/releases/OpenTalos-0.1.1-macos-x86_64.dmg \
  --version 0.1.1 \
  --platform darwin \
  --arch x86_64 \
  --url https://example.com/OpenTalos-0.1.1-macos-x86_64.dmg \
  --private-key /secure/path/update-private-key.pem \
  --output dist/releases/OpenTalos-update-darwin-x86_64.json
```

The installed app checks
`https://github.com/ArronAI007/OpenTalos/releases/latest/download/OpenTalos-update-<platform>-<arch>.json`
using the public key embedded at `runtime/update-public-key.pem`.
`OPENTALOS_UPDATE_MANIFEST_URL` can override that URL for staging.

## Signing Secrets

macOS:

- `OPENTALOS_MACOS_SIGNING_IDENTITY`
- `APPLE_CERTIFICATE_P12_BASE64`
- `APPLE_CERTIFICATE_PASSWORD`
- `APPLE_ID`
- `APPLE_APP_PASSWORD`
- `APPLE_TEAM_ID`

Windows:

- `OPENTALOS_WINDOWS_CERT_PFX_BASE64`
- `OPENTALOS_WINDOWS_CERT_PASSWORD`

The workflow imports the Windows certificate and supplies its thumbprint to
the signing script automatically.

## v1.0 Release Gate (minimum)

- At least **one** target platform must publish a downloadable installer that has passed the smoke flow above (install/upgrade/rollback verification).
- Other platforms may publish signed installers or clearly marked `unsigned-preview` artifacts; unsigned previews MUST include `UNSIGNED_NOTICE` and `.sha256` checksums and MUST NOT be described as signed/notarized.
- Platforms not covered in a release must be documented as source-run/coming later rather than linked to a missing signed installer.
- Keep `runtime/version.json`, artifact names, `.sha256`, update manifests, Release notes, and `README.md`/`docs/quickstart.md` consistent.

## User Data and Uninstall

Installed builds store writable data in:

- macOS: `~/Library/Application Support/OpenTalos`
- Windows: `%LOCALAPPDATA%/OpenTalos`
- Linux: `$XDG_DATA_HOME/OpenTalos`

Uninstall while preserving data:

```bash
OpenTalos --uninstall --keep-data --yes
```

Uninstall and remove application data:

```bash
OpenTalos --uninstall --purge --yes
```

Uninstall always attempts to restore Agent-managed configuration snapshots
before application data is deleted.
