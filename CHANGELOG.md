# Changelog

## 1.1.0

The [signed update](https://github.com/HaytamElbouhmidi/smarttar/actions/runs/52864517216) passed a clean install and an upgrade from 1.0.0-1 on Arch Linux on December 30, 2026.

- Choose **SmartTar** > **Default app for downloads** > **All supported file types** to open additional formats such as `.7z`, `.rar`, `.flatpakref` and `.jar` with SmartTar. This choice applies to your account and includes Linux programs and shell scripts.
- Switch back to **Common downloads** to keep the original 14 MIME names, or choose **Restore previous defaults** to return to your earlier apps.
- Run `smarttar --setup-all` to opt in from the terminal. Running `smarttar --setup` again keeps that choice. Otherwise it sets up common downloads.

## Setup 1.0.1

The one-line installer now identifies packages involved in a blocked update and shows how to check what uses them. The signed SmartTar package stayed at 1.0.0-1 for this installer change.

On a first install, you can choose a copy for your account if Pacman stops at a dependency conflict and the required tools are present. Run the normal setup again once the conflict is resolved to get updates through Pacman.

## 1.0.0

**Testing.** The signed package, a clean installation and the update from version 0.4.0 passed [the check of the public update source on December 24, 2026 (UTC)](https://github.com/HaytamElbouhmidi/smarttar/actions/runs/51479730144).

The first full version. It is made for people who are new to Linux: open a download, click Install, and find the app in the menu.

**More downloads**

- Install apps from `.tar.xz`, `.tar.bz2`, `.tar.zst`, `.tar`, `.zip`, `.7z`, `.rar` and other archives, not only from `.tar.gz`.
- Take apps out of `.deb` and `.rpm` packages without running their install scripts. This includes packages made with RPM 6, which `bsdtar` cannot read yet.
- Install `.flatpakref` files with Flatpak, Arch packages with Pacman, Java apps from `.jar` files and plain Linux programs without an ending.
- Open `.run` and `.sh` installers only after a warning, with a choice to read them first.
- Continue with the real download when it is packed inside another archive.
- Explain downloads that cannot be installed: Windows, Mac, Android and Snap files, source code, themes, fonts, Java itself, Steam tools, web pages with the wrong name, checksum files, and unfinished, empty or damaged files.
- Recognize files by their contents, so a wrong or missing ending does not matter.

**Easier to use**

- One question with an Install button instead of a list of technical choices. Everything else is under More options.
- Apps get their real name, version, icon and menu section, also from inside AppImages.
- Well-known downloads without a menu file, such as Firefox and Telegram, still land in the right section of the menu. Web browsers and mail apps can be chosen as default apps.
- When a package needs parts deep in the system, as Steam does, the version from the system's own software source is offered first.
- A SmartTar window in the app menu to open and remove apps, choose a download, look up which file to download and change what a double-click does.
- Updates replace the old version and keep the menu entry. Old versions and removed apps go to the Trash.
- A right-click action, Install with SmartTar, for AppImages and all other downloads.
- A progress window with a Cancel button for large downloads.
- Offers to install missing system parts, Java, Flatpak or FUSE 2, and explains in plain words why an app did not start.
- Setup with one short line. It also works on a Steam Deck, for one account and without system changes.

**Safer**

- Every new format goes through the same checks as before: no paths or links that leave the app's folder, size limits, and no changes between looking and unpacking.
- Links that lead out of the app's folder or to nowhere are corrected or left out. Earlier versions refused the whole download.
- A failed installation or update brings the previous version back.
- Closing any window with Escape or its X button now counts as Cancel. Earlier versions showed an error for some windows.

**For developers**

- New commands: `--install`, `--list`, `--remove`.
- About 500 tests on Python 3.10 to 3.14 and on Arch Linux, and an automatic walk through the real windows on a virtual KDE desktop.
- A check with 235 real downloads of popular programs. The [technical guide](docs/TECHNICAL.md#check-with-real-downloads) lists the results.

Setup worked on a CachyOS laptop after resolving a dependency conflict with `wlroots0.18`. The full desktop test and the Steam Deck test are still pending.

## 0.4.1

Status: Source update only. It was never published as a package, and version 1.0.0 includes all of its changes.

- Explain unsuccessful system updates in plain language and give recovery instructions for CachyOS mirror and dependency problems.
- Keep the original Pacman output and exit failure. Do not silently skip packages, bypass signatures, force partial updates, or migrate desktop settings after failed setup.
- Retain the existing repository rollback behavior and previously configured update sources.
- Add regressions for failed upgrades, older signed metadata, and errors outside the upgrade step.
- Add a disposable-container check that upgrades the retained signed production 0.4.0 package to 0.4.1 through a normal full system update.

## 0.4.0

Status: Testing. The signed update channel, clean installation, and normal-user migration passed [production verification on November 25, 2026](https://github.com/HaytamElbouhmidi/smarttar/actions/runs/45696716737). Native CachyOS, KDE Plasma, and DEsk testing is still needed.

- Added a package-managed setup route so deliberately published SmartTar releases can be included in normal CachyOS and Arch system updates.
- Added a project-maintained repository with trusted signatures required for both packages and the repository database.
- Added `smarttar --migrate` to move the earlier per-user setup to the packaged command, preserve installed apps and current preferences, and keep the earlier script in a legacy backup.
- Retained `--manual` setup for users who do not want to add the repository. Manual installations do not receive Pacman updates.
- Kept everyday app installation user-level, with no background updater or new startup service. SmartTar's package updates do not update apps installed through SmartTar.
- Verified the public package, database, and manifest signatures, repeated migration, and a normal system update with SmartTar already current. A signed synthetic older-package upgrade passed separately. A production-to-production upgrade awaits a later release.

## 0.3.0

Status: Testing. AppImage installation and menu launching still need verification on the laptop.

- Added installation of `.AppImage` files, including lowercase `.appimage` filenames, alongside `.tar.gz` and `.tgz` archives.
- Added a flow that copies supported AppImages into a permanent user-owned folder, makes only the installed copy executable, and adds an application-menu shortcut without running the download.
- Added lightweight AppImage header and native-processor checks, bounded copying, source-change checks, and rollback on installation failure.
- Added AppImage-specific file associations while preserving earlier archive preferences and later user choices.
- Added AppImage regression tests and plain-language setup, update, and troubleshooting guidance. No background service or additional Python dependencies.

## 0.2.0

Status: Testing. Native CachyOS/KDE Plasma/DEsk and real application archives still need laptop verification.

- Raised archive limits to 8 GiB compressed, 16 GiB extracted payload, 8 GiB per file, and 100,000 entries.
- Added contained relative symbolic links and hardlinks while rejecting escaping, dangling, cyclic, and unsafe link layouts.
- Added recognition for a supported application-bundle layout, selecting its main launcher instead of runtime or helper programs.
- Added a destination free-space check before extraction and retained streaming reads with bounded buffers.
- Added application-bundle layout fixtures, adversarial link tests, and a full-size regression using a valid archive larger than 1 GiB.

## 0.1.2

Status: Testing. Native CachyOS/KDE Plasma/DEsk confirmation is pending.

- Fixed the handler command's compatibility with real `xdg-mime` resolution and corrected desktop argument escaping and working directories.
- Preserved unrelated MIME settings, later user preferences, and rollback information across desktop-session changes.
- Switched inspection and extraction to forward-only streaming with bounded archive and metadata processing.
- Added SHA-256 checks for archive changes, stronger executable detection, and rejection of unsafe archive entries.
- Added read-only `--doctor` diagnostics and explicit failure reporting for unconfirmed setup or failed dialogs.
- Expanded resolver, archive, native-launch, and dialog-flow tests, with a reproducible command-line resource benchmark.

## 0.1.1

- Added KDE and desktop-specific MIME preferences, cache refresh, and association rollback.

## 0.1.0

- Initial archive inspection, portable-app installation, extraction, and KDE file association.
