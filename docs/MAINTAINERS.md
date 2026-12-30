# Package publishing and signing

SmartTar v1.1.0

This guide covers the SmartTar update channel. Normal installation and use are described in the [README](../README.md).

## Release model

SmartTar's source stays on `main`. The signed Pacman repository is published on the separate `packages` branch of the same GitHub repository. Package files and repository metadata live under `any/`.

The repository name is `smarttar`. The package server is:

```text
https://raw.githubusercontent.com/HaytamElbouhmidi/smarttar/packages/any
```

Publish only a deliberately selected stable version tag. The workflow can start when that tag is pushed or be started manually for the same existing tag. An ordinary commit to `main` is not published as a package update. Keep the application version, package version, README, and changelog consistent.

The current publication workflow accepts immutable `vX.Y.Z` application tags. Publish changed release contents under a new application version. A same-version package-only revision would need a deliberately reviewed release-selection convention as well as an increased `pkgrel`. Do not move an existing tag or silently overwrite an existing package to make that revision fit.

The `packages` branch is artifact-only. It contains the signed package, repository database, release manifest, and accompanying signatures, not a working copy of the application source. Published package versions are not overwritten, and older package files are retained for clients using a cached database. An already-current rerun verifies the existing signed release instead of replacing it.

Pacman distributes SmartTar updates during the user's normal system update. There is no SmartTar background service, update timer, or launch-time update request. This channel does not update third-party apps copied into place by SmartTar.

## Signing responsibilities

The public key is stored at `packaging/keys/smarttar.asc`. The pinned full fingerprint is:

```text
89EFC028E6A2EF984615453D47B7FD7E5F99031F
```

The bootstrap must compare the public key's full fingerprint with that pin before granting trust. Keep the pin and exported public key consistent. The public key can be committed. Its private counterpart must never be committed.

The private signing key is supplied through the repository's GitHub Actions secret `SMARTTAR_SIGNING_KEY`, which is already configured. It is not source code and must never be committed. Never print it in a workflow log or include it in a package, release asset, screenshot, or diagnostic artifact. The release job uses a private temporary keyring and removes it afterward. Retain any necessary recovery material outside the public repository.

Both the package files and the repository database require trusted signatures:

```ini
SigLevel = PackageRequired DatabaseRequired TrustedOnly
```

The public repository must never fall back to optional or disabled signature verification to get around a failed release.

Key replacement is a separate trust change. Document the old and new full fingerprints, update the bootstrap pin, and provide an explicit transition procedure. Do not silently trust a different key downloaded from the package server.

## Publish a release

The workflow is **Publish SmartTar packages**, defined in [publish-packages.yml](../.github/workflows/publish-packages.yml).

1. Finish reviewing the release, merge its changes into `main`, and check that application and package validation have passed for the intended source commit.
2. Complete the [version checklist](#version-checklist) and confirm that the application version, package recipe, and changelog agree. For version 1.1.0, the stable tag is `v1.1.0`.
3. Create and push that tag so it resolves to the reviewed commit on `main`. Record the full commit identifier. Do not move an existing published release tag to different code.
4. Open the repository's **Actions** tab and select **Publish SmartTar packages**. Pushing the tag starts it automatically. To start or repeat the release manually, select **Run workflow**, choose branch **main**, and enter the tag, for example `v1.1.0`, in **release_tag**. The tag must already exist.
5. Wait for the whole workflow to pass, including the checks of the published public repository. A completed build or signing step alone does not prove the update channel works.
6. Download the **smarttar-release-verification** artifact from the successful run and keep its release evidence. Only then announce that the package update is available.
7. Remove the note about the missing package under **Set it up once** in the README and the status line in the changelog, add the release record to `docs/releases/`, and create the release page on GitHub.

The workflow validates the stable tag, matching version, and trusted `main` ancestry before running the selected release code. It runs the application regression suite, builds as a non-root user, and tests a signed package upgrade with a disposable test key before the production signing key is made available.

`SMARTTAR_SIGNING_KEY` is passed only to the signing step. The tested package, database, and manifest are signed and checked before one non-force update publishes the complete artifact snapshot. Ordinary `main` pushes do not trigger this publication workflow.

For a rerun of an already-current release, leave the tag and package version unchanged. The publisher rechecks the retained signed files and reports that the release is already current. If the package contents need to change, prepare a new release using the rules above instead of overwriting the existing one.

### Version checklist

The current build and validation scripts intentionally pin the release they test. Updating only `smarttar.py` or the package recipe is not enough. Before creating a future tag, review these together:

| Location | Keep consistent |
| --- | --- |
| `smarttar.py`, `install.sh`, `uninstall.sh` | Application version, setup output, and current-version comments |
| `packaging/arch/PKGBUILD.in`, `packaging/arch/smarttar`, `packaging/arch/README.install` | `pkgver`, `pkgrel`, launcher label, and installed guide |
| `packaging/arch/smarttar-handler.desktop`, `packaging/arch/smarttar-right-click.desktop`, `packaging/arch/smarttar.svg` | Must match `handler_fields`, `right_click_action` and `SMARTTAR_ICON` in `smarttar.py`. A test compares them |
| `tools/build_package.sh` | `build_helper_version`, default `SOURCE_DATE_EPOCH`, bundled source files, expected package filename, and recorded `package_release` |
| `tools/test_arch_package.sh` | `test_version`, dependencies, allowed package files, target version, and recorded release number |
| `tools/test_live_repository.sh` | Accepted `SMARTTAR_EXPECTED_VERSION`, dependencies, the retained older package to update from, and expected release number |
| `.github/workflows/packages.yml`, `.github/workflows/publish-packages.yml` | Package filename, bundled source files, release examples, and workflow version labels |
| `docs/screenshots/` | New pictures from `tools/capture_screenshots.py` when windows changed |
| Other versioned tools and tests | Current helper versions, package filenames, and expected release records in `tools/` and `tests/` |
| README, changelog, and release evidence | Current version, new behavior, actual verification results, and release links |

Reset `pkgrel` to `1` for a new application version. If a package-only revision is deliberately supported later, update every hardcoded release-number check along with the recipe. Review version matches individually. Preserve older-version migration fixtures, historical benchmark records, and screenshot provenance instead of applying a blind replacement.

Run the full application matrix, the window walk-through and the Arch package checks after these edits. The live check installs the retained signed production package of version 1.0.0 and updates it with a normal `pacman -Syu`. The synthetic older-version test remains a separate regression check.

## Build and installed layout

The package recipe is `packaging/arch/PKGBUILD.in`. `tools/build_package.sh` bundles the selected local source, calculates its checksum, and prepares the recipe before invoking `makepkg` as a non-root user. Building a package alone does not sign or publish it.

From a clean, reviewed checkout in an Arch-compatible build environment:

```bash
bash tools/build_package.sh artifacts/package-v1.1.0
```

Use a new output directory. The helper refuses to overwrite its package output. Its `--prepare-only` option prepares the checksummed source and recipe without invoking `makepkg`.

The package owns `/usr/bin/smarttar`, `/usr/lib/smarttar/smarttar.py`, the menu entry, the icon and the right-click action, plus its license and short installation guide. The package does not own the user's installed third-party apps, application shortcuts, association rollback record, or legacy-script backups.

`install.sh` separates system setup from desktop migration. Its privileged repository helper installs the signed package, then `/usr/bin/smarttar --migrate` runs as the invoking normal user. Never run desktop migration from a root package hook. It must preserve each user's independent preferences.

## Verify the published repository

For each release, verify the published files, not just local build outputs:

- The public key matches the full fingerprint pinned by bootstrap.
- Pacman accepts the package and repository database with trusted signatures required for both.
- A missing or invalid package signature fails instead of being bypassed.
- A missing or invalid database signature fails instead of being bypassed.
- A clean installation receives SmartTar and its declared dependencies.
- Migration from an earlier per-user installation preserves its existing apps, shortcuts, and association rollback information.
- A real Pacman upgrade from the older synthetic package to the new package passes separately from the production-repository checks.
- Package removal restores the intended user associations without deleting installed third-party apps.
- Repository removal affects only the SmartTar-managed configuration, not unrelated Pacman settings.
- Existing archive and AppImage installation tests still pass.

Keep the repository's testing status honest. Automated installation in an isolated Arch environment is not the same as successful migration on the CachyOS laptop or graphical validation in KDE Plasma and DEsk.

The workflow checks actual public HTTPS downloads after publishing, including the package, repository database, manifest, and their signatures. `tools/test_live_repository.sh` then uses the real bootstrap helper in a disposable Arch container, installs from that public repository, and verifies normal-user migration and preservation of existing apps and preferences.

The live check then obtains the retained signed v1.0.0 package from the original distribution commit, checks its recorded SHA-256 and requires a trusted package signature in the disposable container. A normal Pacman system update has to bring it to the new version. The transition from a synthetic `0.3.0` package is tested separately with a disposable signing key. Version 0.4.1 was a source update only and was never published as a package.

### Verified v1.1.0 release

On December 30, 2026, the [publication workflow](https://github.com/HaytamElbouhmidi/smarttar/actions/runs/52864517216) verified all three public signatures, installed the signed package and checked all 23 files. A normal `pacman -Syu` upgraded the signed 1.0.0-1 package to 1.1.0-1. Running the account migration twice preserved apps, shortcuts, defaults and the restore record.

The [virtual KDE walkthrough](https://github.com/HaytamElbouhmidi/smarttar/actions/runs/52864140834) selected **All supported file types** and checked the desktop defaults for 7-Zip, Flatpak references, Java archives and shell scripts. The [verification record](releases/v1.1.0-verification.json) identifies the source, package and test environment. Testing on a physical CachyOS desktop is still open.

### Verified v1.0.0 release

The [production verification run](https://github.com/HaytamElbouhmidi/smarttar/actions/runs/51479730144) passed on December 24, 2026 (UTC). It verified the signatures of the public package, database and manifest, installed `1.0.0-1` with the setup helper and its real dependencies, checked all 23 package files and ran the migration of a normal user twice without losing apps, shortcuts or settings. It then installed the signed production package of version 0.4.0, and a normal `pacman -Syu` brought it to 1.0.0. This was the first update from one production version to the next.

- Source tag: `v1.0.0`, commit `3af1dc2cfd4c6504ddc41e4512a631b996596493`.
- Published package snapshot: `01cbc55e82af41c7bbe48f966a0233daf1dc4db5` on `packages`.

The [release verification record](releases/v1.0.0-verification.json) holds the package hash, the signing fingerprint, the workflow link and the scope. The release remains **Testing** until it has been checked on a real CachyOS laptop with KDE Plasma and DEsk.

### Verified v0.4.0 release

The [production verification run](https://github.com/HaytamElbouhmidi/smarttar/actions/runs/45696716737) passed on November 25, 2026. It verified public package, database, and manifest signatures, installed `0.4.0-1` with the real runtime dependencies, checked all 15 package files, and ran normal-user migration twice without losing existing apps, shortcuts, preferences, or the original rollback record. Only one legacy-script backup was created. The following full-system update completed with SmartTar already current.

- Source tag: `v0.4.0`, commit `b01f9045235a1ba8dd692390ddd8a06cd07078c3`.
- Published package snapshot: `9f33ae425b1ab6959601002e5a462221c77e14b9` on `packages`.
- Verification workflow revision: `1f2de85fb08e79255b1f6a2603b837c3369f5206`. Its post-tag correction initializes the disposable container's Pacman keyring. The released application is unchanged.

The [release verification record](releases/v0.4.0-verification.json) preserves the package hash, signing fingerprint, workflow link, and scope. Python 3.10, 3.12, and 3.14 validation and the Arch package checks passed separately. The source suite contains 306 tests with environment-dependent skips, and the Arch bootstrap checks include 69 tests. The release remains **Testing** until native CachyOS, KDE Plasma, and DEsk behavior is verified on the laptop.

## If publication fails

Do not announce an update before the signed repository is available and verified. Preserve the last complete working repository snapshot. A transient download or cache mismatch must fail safely and be retried after the publication is consistent, not worked around by weakening signature policy.

Do not republish changed package bytes under an already published version and package release. Use a new application version with the current tag workflow, or first establish the reviewed package-only revision procedure described above. Record what changed.

If the signing key might be exposed, stop publishing with it and handle key revocation and replacement as an explicit incident. Do not put the private key or recovery material in an issue or commit while investigating.

## Release evidence

Record the source revision, application version, package version and release, public signing fingerprint, package hash, workflow result, and published install or upgrade checks. The **smarttar-release-verification** artifact contains the validated release, build, signed-upgrade test, publication, live-signature, and live-system-test records. Keep private keys and credentials out of that evidence.

The pictures in `docs/screenshots/` show real windows with example apps. `capture.json` records the version, the source revision and the system they were made on. They do not demonstrate Pacman trust setup, repository publication, or an operating-system upgrade, and should not be used as evidence for those checks.
