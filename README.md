<p align="center">
  <img src="packaging/arch/smarttar.svg" width="96" alt="SmartTar icon">
</p>

# SmartTar

**Install downloaded Linux apps with a few clicks.**

Version 1.1.0 for CachyOS and Arch Linux with KDE Plasma or DEsk

On Windows you download a file, double-click it and click Install. I built SmartTar so that it works the same way on Linux. You do not need to know what a `.tar.gz` is, and you do not need the terminal for everyday use.

![SmartTar asking whether to install a downloaded app](docs/screenshots/01-install.png)

[Set it up](#set-it-up-once) · [Use it](#use-it) · [Which file should I download?](#which-file-should-i-download) · [Questions](#questions) · [Technical details](docs/TECHNICAL.md)

<a id="installation"></a>

## Set it up once

SmartTar installs alongside your normal system updates. You can review the list before anything installs.

1. Open **Konsole** from your app menu.
2. Copy this line. Paste it into Konsole with **Ctrl+Shift+V** and press **Enter**.

   ```bash
   curl -fsSL https://raw.githubusercontent.com/HaytamElbouhmidi/smarttar/main/install.sh | bash
   ```

3. Enter your password if asked. It stays invisible as you type.
4. Review the SmartTar update source and type `y` if you trust it. Review the updates and type `y` when Pacman asks to proceed. If it asks to **skip** a package, choose **No**.

When you see **SmartTar is ready**, open it from the app menu. New versions arrive with your system updates.

**System update blocked?** If you see **Install SmartTar for your account only?**, type `y` to use it now. This copy needs manual updates. Once your system can update again, run the setup line above to switch to the signed package.

<details>
<summary><b>Other ways to set it up</b> (ZIP file, Steam Deck, other systems, no update source)</summary>

**From a ZIP file.** [Download SmartTar](https://github.com/HaytamElbouhmidi/smarttar/archive/refs/heads/main.zip), unpack it, open the folder, right-click an empty spot and choose **Open Terminal Here**. Then type `bash install.sh` and press Enter.

**Only for your account, without an update source.** This also works on other systems with KDE Plasma. SmartTar does not update itself this way. Run the same line again to get a new version.

```bash
curl -fsSL https://raw.githubusercontent.com/HaytamElbouhmidi/smarttar/main/install.sh | bash -s -- --manual
```

**Steam Deck.** Use the normal line from above in Desktop Mode. The setup notices SteamOS and installs SmartTar for your account only. I have not tested this on a real Steam Deck yet.

**Already using an earlier SmartTar?** If you use the signed update source, your normal system update installs [SmartTar 1.1.0](https://github.com/HaytamElbouhmidi/smarttar/releases/tag/v1.1.0). Your apps and defaults stay in place. The new [double-click setting](#choose-what-opens-with-smarttar) is optional.

</details>

<details>
<summary><b>Setup stopped or Pacman says “breaks dependency”</b></summary>

**A package needs an older library.** Look for the name after `required by`. If the message ends with `required by wlroots0.18`, you can see what uses it with this read-only command.

```bash
pacman -Qi wlroots0.18
```

Use the name from your own error. **Required By** and **Optional For** list other packages that use it. Even if both say `None`, software you installed by hand may still need it. Look for a compatible update or rebuild if you use the package.

On my CachyOS laptop, `wlroots0.18` needed an older version of `libdisplay-info`. Both fields said `None`. Removing `wlroots0.18` let the update finish. For that exact conflict, use `sudo pacman -R wlroots0.18` only if you know you no longer use it. Confirm only if Pacman lists just `wlroots0.18` for removal. If unsure, share the error and the check results with your distribution's support team.

Once the conflict is resolved, run the [setup line](#set-it-up-once) again. It includes the full system update. Keep dependency checks enabled and decline any offer to skip packages.

**The update was interrupted.** When you're ready, run `sudo pacman -Syu`. After it succeeds, run setup again.

**Invalid signature.** Stop and keep signature checks enabled. If the error names SmartTar, please [report it](https://github.com/HaytamElbouhmidi/smarttar/issues).

</details>

## Use it

**1. Open your download.** In Dolphin, right-click the file and choose **Install with SmartTar**. You can also double-click files that you have set to open with SmartTar. KDE may run AppImages, programs and scripts directly on a double-click, so use the right-click action for those.

**2. Click Install.** SmartTar looks inside the download, finds the app with its name, version and icon, and asks before it changes anything.

**3. Open your app.** It is in your app menu now, like any other program. You can delete the downloaded file.

![SmartTar after installing an app, with a button to open it](docs/screenshots/02-installed.png)

### Choose what opens with SmartTar

Open **SmartTar** from your app menu and choose **Default app for downloads**. Your choice applies to every folder in your account.

![SmartTar showing Common downloads, All supported file types and Restore previous defaults](docs/screenshots/10-defaults.png)

- Choose **All supported file types** to include `.7z`, `.rar`, `.flatpakref`, `.jar` and more. This also makes SmartTar the default for Linux programs and shell scripts.
- Choose **Common downloads** for AppImages, tar archives such as `.tar.gz` and `.tar.xz`, ZIP files, `.deb` and `.rpm` packages. Switching back restores the previous apps for the extra types.
- Choose **Restore previous defaults** to undo SmartTar's changes. Any apps you chose later in System Settings stay in place.

You can also run `smarttar --setup-all` in a terminal to enable all supported types. Run `smarttar --doctor` to check your selection.

### Your apps in one place

Start SmartTar from your app menu to open or remove your apps, to choose a downloaded file yourself, or to look up which file to download.

<p>
  <img src="docs/screenshots/07-home.png" width="49%" alt="The SmartTar main window">
  <img src="docs/screenshots/08-my-apps.png" width="49%" alt="The list of installed apps">
</p>

**Update an app.** Download the new version and open it. SmartTar sees that you already have the app and offers to update it. The old version goes to the Trash.

**Remove an app.** Open SmartTar, choose **Open or remove my apps** and pick the app. You can also right-click it in the app menu and choose **Remove this app**. It goes to the Trash, so you can get it back.

<p>
  <img src="docs/screenshots/04-update.png" width="49%" alt="SmartTar offering to update an installed app">
  <img src="docs/screenshots/09-one-app.png" width="49%" alt="The choices for one installed app">
</p>

## Which file should I download?

Websites often offer many files. Take the first one from this list that you can find. Many popular apps are also in your system's own software source. SmartTar tells you when it finds the app there, because those apps get their updates together with your system.

| The file or button | Take it? | What SmartTar does with it |
| --- | --- | --- |
| **Flathub**, `.flatpakref` | Best choice | Installs it through Flatpak, which also brings updates |
| `.AppImage` | Very good | Copies the app to a safe place and adds it to your menu |
| `.tar.gz` `.tgz` `.tar.xz` `.tar.bz2` `.tar.zst` or `.zip` for Linux | Good | Unpacks the app, finds the right program and adds it to your menu |
| `.pkg.tar.zst` (for Arch and CachyOS) | Good | Installs it with your system's own installer after asking for your password |
| `.deb` (for Ubuntu and Debian) | Often works | Takes the app out of the package. Some of them only work on Ubuntu, and SmartTar tells you when it sees that |
| `.rpm` (for Fedora) | Often works | The same as for `.deb` |
| `.jar` | Good for Java apps | Adds it to your menu and offers to install Java when it is missing. Minecraft mods are recognized too |
| `.run` `.sh` | Only if there is nothing else | Lets you read it first. It only starts when you say so |
| **Source code** | No | Explains why it is not an app and helps you find a ready one |
| `.exe` `.msi` (Windows), `.dmg` `.pkg` (Mac), `.apk` (Android), `.snap` | No | Explains what it is and looks for a Linux version on Flathub |

If you have to choose a type of computer, take **x86_64**, **x64** or **amd64**. That fits almost every PC and laptop. **arm64** and **aarch64** are for other devices.

SmartTar also unpacks `.7z`, `.rar`, `.tar`, `.gz` and other archives. Themes and fonts are recognized too, and SmartTar tells you where they belong. It looks at what is inside a file, so a wrong or missing ending is not a problem. Unfinished, empty and damaged downloads get a clear message instead of a strange error.

![SmartTar explaining that a download is for Windows](docs/screenshots/05-windows-download.png)

## Questions

**What happens to my normal ZIP files?** They still open in Ark or your usual archive app. SmartTar only steps in when it finds an app inside.

**Is it safe to install everything?** No, and SmartTar cannot decide that for you. Only install apps from websites that you trust. SmartTar never starts anything from a download by itself. It refuses archives that try to write outside their own folder. It only needs your password when something has to be added to your system, and it tells you before. It is not a virus scanner.

**The app does not open.** Start it from SmartTar with **Open or remove my apps**. If something is missing, SmartTar tells you what it is and offers to install it when your system has it. Some apps only work on the system they were made for. In that case look for a Flathub version or an AppImage.

**A double-click still opens another app.** Check [which files you chose](#choose-what-opens-with-smarttar), then close Dolphin and open it again. To open just one file, right-click it and choose **Install with SmartTar**.

**Do my apps update themselves?** Only if the app has its own updater or came from Flathub. The normal system updates update SmartTar, not the apps that you installed with it.

**Where are my apps?** In your own home folder, in `.local/opt/smarttar`. Other people on the same computer do not see them.

**How do I remove SmartTar?** Run these two lines in Konsole. Your installed apps stay and keep working.

```bash
smarttar --restore-association
sudo pacman -R smarttar
```

**Does it run in the background?** No. SmartTar starts when you open it and ends when you close it. It has no tray icon and no startup program, and it does not collect any data.

## How well is it tested?

Every change runs through about 500 automatic checks on GitHub, on Ubuntu and on Arch Linux. One of them sets up SmartTar on a virtual KDE desktop, opens example downloads with a double-click and presses the real buttons to install, update and remove apps. Every published package is also installed from the public update source on a fresh Arch Linux system.

Before version 1.0.0, I also gave SmartTar 235 real downloads of popular programs, almost 40 GB in total. It made a finished menu entry for 199 of them, among them Firefox, Chrome, Discord, Steam, Blender, GIMP, VS Code and Minecraft. It handed 10 to Flatpak or to the system's own installer and explained the others, such as Windows files, themes and source code. Only one was too large, a collection of more than 100,000 icons. I also opened eleven of the installed apps on a virtual screen. Eight started right away. The other three needed system parts or administrator rights that the test computer did not have.

I also got SmartTar running on a CachyOS laptop after resolving a system update conflict. The full set of download tests on that laptop and a real Steam Deck test are still pending. If an app is not recognized or does not open, please [tell me about it](https://github.com/HaytamElbouhmidi/smarttar/issues) and add the link to the download.

The pictures on this page show the real windows with example apps. Colors and window borders depend on your theme.

More about file types, safety checks, file locations and commands is in the [technical guide](docs/TECHNICAL.md). How new versions are published and signed is in the [maintainer guide](docs/MAINTAINERS.md). All changes are listed in the [changelog](CHANGELOG.md).

## License

MIT license. Copyright (c) 2026 Haytam Elbouhmidi, Mechanical Engineer. See [LICENSE](LICENSE).
