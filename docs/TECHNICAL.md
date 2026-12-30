# Technical details

SmartTar v1.1.0

This guide describes what SmartTar does with each download, how it keeps your files safe, where it puts things and how to check a problem. For setup and everyday use, start with the [README](../README.md).

- [Requirements and size](#requirements-and-size)
- [Where things are](#where-things-are)
- [What happens to each download](#what-happens-to-each-download)
- [How SmartTar finds the app](#how-smarttar-finds-the-app)
- [Installing, updating and removing](#installing-updating-and-removing)
- [Missing system parts](#missing-system-parts)
- [Safety checks and limits](#safety-checks-and-limits)
- [Double-click and right-click](#double-click-and-right-click)
- [Package updates and migration](#package-updates-and-migration)
- [Commands](#commands)
- [Finding a problem](#finding-a-problem)
- [Development checks](#development-checks)
- [Performance measurements](#performance-measurements)
- [Removing SmartTar](#removing-smarttar)

## Requirements and size

SmartTar is one Python program that uses only the standard library. KDialog draws the windows, so they look like the rest of the desktop.

| Part | Used for | Needed |
| --- | --- | --- |
| Python 3.10 or later | Runs SmartTar | Yes |
| `kdialog` | Windows | Yes |
| `xdg-utils` | Double-click settings | Yes |
| `libarchive` (`bsdtar`) | `.rpm`, `.7z`, `.rar` and older archive types | Comes with the package |
| `zstd` | `.zst` files on Python older than 3.14 | Part of Arch and CachyOS |
| `ark` | Opens ZIP files without an app | Optional |
| `polkit` (`pkexec`) | Asks for the password before system steps | Optional |
| `flatpak` | `.flatpakref`, `.flatpakrepo` and `.flatpak` files | Optional |
| A Java runtime | `.jar` apps | Optional |

There are no pip packages, no background service, no tray icon and no startup program. SmartTar runs when you open it and ends when you close it. An installed app starts directly from the menu, without SmartTar.

For reference, the 1.0.0 package was smaller than 100 KB and took about a quarter of a megabyte on disk. That excludes the system parts from the table and the apps that you install.

## Where things are

| Item | Location |
| --- | --- |
| Command and program of the package | `/usr/bin/smarttar`, `/usr/lib/smarttar/smarttar.py` |
| Menu entry, icon and right-click action of the package | `/usr/share/applications/smarttar-handler.desktop`, `/usr/share/icons/hicolor/scalable/apps/smarttar.svg`, `/usr/share/kio/servicemenus/smarttar.desktop` |
| Program of a manual installation | `~/.local/share/smarttar/smarttar.py` |
| Icon and right-click action of a manual installation | `~/.local/share/icons/hicolor/scalable/apps/smarttar.svg`, `~/.local/share/kio/servicemenus/smarttar.desktop` |
| Your own menu entry for SmartTar | `~/.local/share/applications/smarttar-handler.desktop` |
| Earlier double-click settings | `~/.config/smarttar/association.json` |
| Questions that you already answered | `~/.config/smarttar/choices.json` |
| Installed apps | `~/.local/opt/smarttar/<app>/` with the files in `payload/`, the icon and the notes in `smarttar.json` |
| Menu entries of installed apps | `~/.local/share/applications/smarttar-<app>.desktop` |
| Removed apps and replaced versions | The Trash of your account |

`XDG_CONFIG_HOME` and `XDG_DATA_HOME` are respected. `<app>` comes from the name of the app without its version, so an update keeps the same folder, menu entry and pinned shortcuts.

## What happens to each download

SmartTar looks at the contents of a file. The ending of the name only helps when the contents are not clear.

| Download | What SmartTar offers |
| --- | --- |
| `.AppImage` (type 1 and 2) | Install a copy with its name, version, icon and menu section |
| `.tar.gz` `.tgz` `.tar.xz` `.tar.bz2` `.tar.zst` `.tar.lzma` `.tar` `.zip` `.7z` `.rar` and similar with a Linux program | Install the app |
| `.deb` and `.rpm` with an app that has its own folder or is one complete program | Take the app out of the package and install it for your account |
| Other `.deb` and `.rpm` packages, also many packages in one archive | Explain why this cannot work, offer the same app from the system's own software source when it is there, otherwise look on Flathub |
| `.pkg.tar.zst` and other Arch packages | Install with `pacman -U` after asking, unpack on other systems |
| `.flatpakref` `.flatpakrepo` `.flatpak` | Install with Flatpak for your account |
| `.jar` with a main class | Install as a Java app |
| Linux program without an ending, `.x86_64` and similar | Install as an app. Tools without a window open in a terminal window |
| `.run` `.sh` `.bundle` and other installers | Show the text first or start it in a terminal window after a warning |
| An archive with one of the files above inside | Unpack it and continue with that file |
| An archive with an installer script | Unpack it, then the same choices as for an installer |
| Other archives | Unpack into a new folder next to the download, or into a folder that you choose |
| ZIP files without an app | Open directly in Ark or in the app that opened them before |
| Themes and icon sets | Explain where to add them in System Settings |
| Fonts | Unpack them into a new folder and explain how to install them |
| Java itself (JDK or JRE) | Offer the Java of the system, which gets updates |
| Steam compatibility tools such as GE-Proton | Explain how to add them |
| Source code and `PKGBUILD` recipes | Explain what they are and where to find a ready app |
| Windows, Mac, iPhone, Android and Snap files, disc images | Explain what they are and look for a Linux version on Flathub |
| Web pages with the wrong name, empty, unfinished or damaged files, checksum and signature files, torrents | Explain what went wrong and what to do |
| Programs for another type of processor | Say which version to download instead |

Nothing from a download runs while SmartTar looks at it, installs it or unpacks it. A program only starts when you click **Open**, choose it in the app menu or start an installer after the warning.

## How SmartTar finds the app

**The program.** SmartTar reads the first bytes of the files to find Linux programs and scripts. It scores them by their name, their place in the archive and the menu files that come with the app. Known helper programs such as updaters, crash reporters and sandboxes never win, unless the download is named after them. A program for 32-bit computers only wins when there is no other. When two programs are equally likely, SmartTar asks which one to use.

Some apps only work when their own script starts them, for example because it tells them where their libraries are. SmartTar starts the script when it lies in the main folder and runs the program that was found.

**Name, version and icon.** In this order: the app's own files (`application.ini`, `product.json`, `product-info.json`, package information), its menu file and finally the name of the download. For AppImages, SmartTar reads the menu file and the icon from the disk image inside the file. It has its own small reader for this, so the AppImage is never mounted or started. When something cannot be read, the app gets a normal menu entry with a general icon. Icons for Windows (`.ico`) are turned into PNG pictures when there is nothing better.

**Menu section and default apps.** Many downloads come without a menu file, for example Firefox, Telegram or the Minecraft launcher. SmartTar has a short list of well-known apps, so they still appear in the right section of the menu. Web browsers and mail apps can be chosen as default apps in System Settings. Each menu entry also names the window of the app, so the taskbar shows the right icon.

**Permissions.** Archives that were made on Windows forget which files are programs. SmartTar recognizes Linux programs by their contents in that case and marks them again.

**DEB and RPM packages.** Install scripts inside packages are never run. Only programs that work from any folder are offered. When a package also brings system services or device rules, SmartTar suggests the same app from the system's own software source first, if it is there. Steam is an example.

RPM packages that were made with RPM 6 keep the names of their files apart from the contents. SmartTar puts the two together itself, because `bsdtar` cannot read these packages yet.

**Links.** Links that point to system folders or to the computer of the developer are translated so that they stay inside the app's folder. Links that lead nowhere are left out. The rest of the download is not affected.

**AppImages without FUSE 2.** Older AppImages need `libfuse.so.2`. SmartTar offers to install `fuse2`. Without it, the menu entry starts the app with `APPIMAGE_EXTRACT_AND_RUN=1`, which works but takes longer.

**Menu entries.** Options that a developer wrote into the menu file are kept when they are simple. `--no-sandbox` is always left out. Each menu entry has the action **Remove this app**.

## Installing, updating and removing

A new version is prepared in a hidden folder first. Only when everything is complete does it take the place of the old one. If any step fails, the old version and its menu entry come back.

| Step | What happens |
| --- | --- |
| Install | New folder, menu entry and notes. The download stays where it is |
| Update | The app keeps its name and place. The old version goes to the Trash |
| Keep both | Under **More options**. The new version gets its version number in the name |
| Go back | Open the older download, choose **More options** and then the older version |
| Remove | The folder goes to the Trash, the menu entry and the desktop icon are deleted |

SmartTar notices when an app is still open and asks you to close it before an update. It also warns when an app saved files in its own folder, because those go to the Trash together with the old version. Settings that apps keep in `~/.config` or `~/.local/share` are not touched.

If the Trash cannot be used, for example because the home folder is on an unusual drive, SmartTar keeps the old version in a hidden folder during updates and asks before it deletes anything for good.

## Missing system parts

After installing, SmartTar reads which system libraries the program needs. It does not run `ldd`, because that can start code from the program.

- SmartTar looks up which packages in the system's software source hold the missing libraries and offers to install them.
- Libraries that no package has are named, so you can look for them or ask for help.
- If an app stops right after it was opened, SmartTar reads the message of the app and explains common reasons, such as a missing library, a system that is too old or the wrong processor.

System steps use `pkexec pacman -S --needed` or `pkexec pacman -U` and always ask first. SmartTar never refreshes the package lists on its own and never does a partial update. On systems with read-only system files, such as SteamOS, these steps are not offered.

## Safety checks and limits

SmartTar cannot know whether a website or a developer is honest. These checks protect your files from broken or strange archives. They are not a virus scan and not a signature check.

- Paths that are absolute, that contain `..` or that appear twice are refused.
- A link is only created when it stays inside the app's folder and leads to something that exists. All others are left out, also links that lead in a circle.
- Files are never written through a link. An archive that tries this is refused. Links are created last.
- Sparse files, device files and damaged hard links are refused.
- Owners and special permissions from an archive are ignored.
- The file must stay the same between looking and unpacking. SmartTar compares its checksum, or its size and times for formats that are not read from start to end, such as ZIP.
- Free space is checked before unpacking.
- Texts from a download are cleaned before they appear in a window or in a menu entry.
- SmartTar refuses to install or to show windows as root.

| What | Limit |
| --- | --- |
| Compressed download, one file inside an archive, AppImage | 8 GiB |
| All unpacked files together | 16 GiB |
| Files and folders in one archive | 100,000 |
| Descriptions inside an archive | 1 MiB each, 16 MiB together |
| Extra data between files in a tar archive | 384 MiB |
| Path | 4,096 bytes, 128 folders deep |
| Links that lead to other links | 40 |
| Memory for unpacking `.xz` files | 1 GiB |

Archives with a password are not opened. SmartTar says so and sends you to your archive app, which can ask for the password.

## Double-click and right-click

Open **SmartTar** and choose **Default app for downloads**. KDE uses MIME types to choose an app. The setting applies to every folder in your account.

| Choice | Effect |
| --- | --- |
| **Common downloads** | Sets SmartTar as the default for the original 14 MIME names, including older names for the same types. These cover AppImages, tar archives, ZIP, DEB and RPM. Switching back restores the previous defaults for the extra types. |
| **All supported file types** | Adds the other formats SmartTar recognizes, including 7-Zip, RAR, Flatpak, Java archives and Windows installers. This also includes Linux programs, shared libraries and shell scripts. You must choose this option explicitly. |
| **Restore previous defaults** | Appears after you enable either setting. Restores the saved app for each type that still opens with SmartTar and keeps later changes you made in System Settings. |

The MIME lists are in `smarttar.py`. `MIME_TYPES` covers common downloads. `ALL_MIME_TYPES` adds `OFFERED_MIME_TYPES` and `RIGHT_CLICK_MIME_TYPES`. For example, a `.pkg.tar.zst` package normally uses the same `application/x-zstd-compressed-tar` type as a `.tar.zst` archive. SmartTar checks the package contents when it opens the file.

KDE can run an AppImage, program or script directly even when SmartTar is the default. To inspect it first, right-click it in Dolphin and choose **Install with SmartTar**.

## Package updates and migration

The package source is named `smarttar` and belongs to this project. It is not an official Arch Linux or CachyOS repository. The files are on the `packages` branch of this repository:

```text
https://raw.githubusercontent.com/HaytamElbouhmidi/smarttar/packages/any
```

The public key is in `packaging/keys/smarttar.asc`. The setup compares it with this fingerprint before it trusts anything:

```text
89EFC028E6A2EF984615453D47B7FD7E5F99031F
```

Packages and package lists must both be signed:

```ini
SigLevel = PackageRequired DatabaseRequired TrustedOnly
```

A missing or wrong signature stops the setup or the update. That is not a reason to turn off the check.

`install.sh` downloads the rest of the setup when it was started with the short line from the README. It then runs `tools/configure_repository.py` with `sudo`, which adds the package source and starts `pacman -Syu --needed smarttar/smarttar`. This is a full system update, not a partial one. Afterwards `/usr/bin/smarttar --migrate` runs as your normal user.

Setup 1.0.1 recognizes Pacman's dependency errors during transaction preparation. For a single blocker, it checks the installed package with `pacman -Qi`. Pacman knows about declared dependencies. Programs installed by hand may also need the package. SmartTar leaves the decision to update or remove it to you.

After restoring a newly added repository entry to its previous state, the helper returns status 10 for a recognized dependency error. The desktop installer can then offer the existing `--manual` mode in an interactive terminal if this is a first install and Python, KDialog and xdg-mime are available. Pressing Enter declines. Accepting installs the downloaded source for your account. Once the system can update, repeat the normal setup to migrate that copy to the signed package. A failed verification or rollback stops setup.

New versions arrive with `sudo pacman -Syu` or with your graphical updater. A change on GitHub is not an update by itself. How versions are published is described in the [maintainer guide](MAINTAINERS.md).

**From an earlier SmartTar.** The settings, installed apps and menu entries stay. A manually installed SmartTar program is moved to `~/.local/share/smarttar/legacy-backups/` and is not used any more. If the switch was interrupted, run this as your normal user:

```bash
smarttar --migrate
smarttar --doctor
```

A menu entry that you changed yourself is never overwritten. SmartTar stops and tells you about it instead.

Updating to 1.1.0 leaves **All supported file types** off unless you choose it. Apps installed by earlier versions appear under **Open or remove my apps**.

## Commands

Everything works with windows, but some things are also there for the terminal. With a manual installation, use `python3 ~/.local/share/smarttar/smarttar.py` instead of `smarttar`.

| Command | What it does |
| --- | --- |
| `smarttar` | Opens the SmartTar window |
| `smarttar FILE` | Opens a download, the same as a double-click |
| `smarttar --inspect FILE` | Prints what a download is as JSON, without changing anything |
| `smarttar --install FILE` | Installs the app in a download without windows |
| `smarttar --extract FOLDER FILE` | Unpacks an archive into a new folder inside FOLDER |
| `smarttar --list` | Lists the installed apps |
| `smarttar --remove APP` | Asks in a window and then removes an app. With `--yes` it does not ask |
| `smarttar --setup` | Sets up **Common downloads** or keeps **All supported file types** if you already chose it |
| `smarttar --setup-all` | Enables **All supported file types** for your account, including Linux programs and shell scripts |
| `smarttar --restore-association` | Gives the downloads back to the apps that opened them before |
| `smarttar --migrate` | Switches this account to the installed package |
| `smarttar --doctor` | Checks the setup without changing anything |
| `smarttar --version` | Prints the version |

`--setup`, `--setup-all` and `--migrate` end with status **2** when the settings were written but could not be confirmed. Run `smarttar --doctor` in that case.

## Finding a problem

Start with `smarttar --doctor`. It checks the needed programs, the menu entry and which app opens each file type. A good result does not prove that a certain app works on your computer.

**A download opens in another app.** Compare the type of the file with its default app:

```bash
xdg-mime query filetype ~/Downloads/example.tar.gz
xdg-mime query default application/x-compressed-tar
```

The second line should print `smarttar-handler.desktop`. Close and open Dolphin after a change. The file `examples/smarttar-smoke-test.tar.gz` holds only a text file and is safe to try.

**SmartTar picks the wrong program or no program.** Run `smarttar --inspect FILE` and add the output to an [issue](https://github.com/HaytamElbouhmidi/smarttar/issues) together with the link to the download.

**An app does not open.** Start it from **Open or remove my apps**. SmartTar waits a few seconds and shows the message of the app if it stops. You can also run the line after `Exec=` from its menu entry in Konsole.

## Development checks

These are only needed when you change SmartTar. Run them in the project folder as a normal user:

```bash
python3 -m unittest discover -s tests
SMARTTAR_RUN_LARGE_TESTS=1 python3 -m unittest discover -s tests
bash -n install.sh uninstall.sh
python3 tools/capture_screenshots.py --output /tmp/smarttar-pictures
python3 tools/benchmark.py --repetitions 3
```

The second line adds a test with an archive larger than 1 GiB. It needs about 2.1 GiB of free space for a moment. Some tests are skipped when `zstd`, `bsdtar`, `xdg-mime` or a C compiler is missing.

| Check | Where it runs | What it covers |
| --- | --- | --- |
| SmartTar tests | Ubuntu with Python 3.10, 3.12 and 3.14 | Recognition, unpacking, damaged and hostile archives, installing, updating, removing, settings, every window with simulated answers, setup scripts |
| SmartTar Arch package | Arch Linux | The same tests on Arch, the package build and a signed update with a temporary key |
| SmartTar windows | Arch Linux with a virtual KDE desktop | `tools/capture_screenshots.py` runs the real setup, asks the desktop which app opens each kind of download, opens examples the way a double-click does, presses the real buttons and checks the result on the disk |
| Publish SmartTar packages | Arch Linux, only for a version tag | All of the above that is needed for a release, then the installation and update from the public package source |

The example apps in the tests are made up. Their folders are built like the ones of well-known apps, but the programs inside are placeholders. A passed test shows that SmartTar picks and installs the right file. It does not show that a certain app from a website works.

### Check with real downloads

On December 23, 2026, before the release of version 1.0.0, SmartTar looked at 235 real downloads on Arch Linux with the KDE programs. They came from the websites and GitHub pages of popular programs and had almost 40 GB together. SmartTar unpacked the apps and wrote their menu entries in a test folder. It did not start any of them.

| Result | Downloads |
| --- | ---: |
| Finished menu entry with name, section and program | 199 |
| Arch packages for Pacman, and Flatpak files | 10 |
| Installers that open after a warning: Miniconda, NVIDIA driver, VirtualBox | 3 |
| Explained: files for Windows, Mac, Android and ARM, source code, themes, fonts, Java itself, Proton, a Minecraft mod, a disc image and packages that need parts of their own system | 22 |
| Too large: the Papirus icons with more than 100,000 files | 1 |

What I learned from this is part of the tests now, mostly in `tests/test_real_downloads.py`.

I also installed eleven of the apps on Ubuntu 24.04 with a virtual screen and opened them. Prism Launcher, SuperTuxKart, Space Station 14, Zen Browser, Brave, Vesktop, Heroic and balenaEtcher showed their window, and its name was the one in their menu entry. The apps based on a web browser needed `--no-sandbox` there, because the test ran inside a container. SmartTar never adds this option. LocalSend and ONLYOFFICE did not start, because that computer had no `libayatana-appindicator3` and no `libnotify`. SmartTar finds both on Arch Linux and offers to install them. Ventoy asked for administrator rights, which were not available there.

## Performance measurements

Measured on December 23, 2026 with SmartTar 1.0.0 and Python 3.12.3 on Linux, as the middle of three runs. The times include starting and ending the program. Windows and the file cache of the system are not included.

| Task | Time | Highest memory |
| --- | ---: | ---: |
| Start with `--version` | 0.12 s | 35 MiB |
| Look at an archive with 64 MiB | 0.21 s | 36 MiB |
| Look at it and unpack it | 0.29 s | 40 MiB |
| Look at an archive with 5,000 files | 0.45 s | 43 MiB |
| Look at it and unpack it | 0.90 s | 43 MiB |

These are numbers from one computer. An archive is read twice, once to look at it and once to unpack it. Downloads with `.xz` take longer, because that format is slow to unpack. A window with a progress bar and a Cancel button appears when something takes longer than a moment.

## Removing SmartTar

Run the first line as your normal user for every account that used SmartTar, then remove the package:

```bash
smarttar --restore-association
sudo pacman -R smarttar
```

To remove the package source as well, download the project folder and run:

```bash
sudo python3 tools/configure_repository.py --remove
```

This only removes the SmartTar entry from the settings of Pacman. The signing key stays in the keyring of Pacman.

A manual installation is removed with `bash uninstall.sh` from the project folder.

Apps that you installed with SmartTar stay in both cases and keep working. To remove them too, do that in SmartTar first with **Open or remove my apps**.

## License

MIT license, copyright 2026 Haytam Elbouhmidi, Mechanical Engineer. See [LICENSE](../LICENSE) and [CHANGELOG.md](../CHANGELOG.md).
