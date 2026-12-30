#!/usr/bin/env bash
# SmartTar setup v1.1.0 for CachyOS and Arch Linux, with an optional manual installation
#
# Paste this line into Konsole to set up SmartTar:
#   curl -fsSL https://raw.githubusercontent.com/HaytamElbouhmidi/smarttar/main/install.sh | bash
set -euo pipefail

script_file="${BASH_SOURCE[0]:-}"
source_url="${SMARTTAR_SOURCE_URL:-https://github.com/HaytamElbouhmidi/smarttar/archive/refs/heads/main.tar.gz}"
system_program='/usr/lib/smarttar/smarttar.py'
system_command='/usr/bin/smarttar'
os_release='/etc/os-release'
manual_tools=(python3 kdialog xdg-mime)
# tools/configure_repository.py returns this only after undoing a new repository entry.
dependency_conflict=10

stop() {
    printf '\n' >&2
    printf '%s\n' "$@" >&2
    exit 1
}

install_hint() {
    if command -v pacman >/dev/null 2>&1
    then
        printf 'Install it with: sudo pacman -S --needed python kdialog xdg-utils'
    elif command -v apt >/dev/null 2>&1
    then
        printf 'Install it with: sudo apt install python3 kdialog xdg-utils'
    elif command -v dnf >/dev/null 2>&1
    then
        printf 'Install it with: sudo dnf install python3 kdialog xdg-utils'
    else
        printf 'Install python3, kdialog and xdg-utils with your software manager first.'
    fi
}

# Get the other setup files when only this script is here, then continue from there.
download_and_continue() {
    local tool folder status=0
    if [[ -n "${SMARTTAR_DOWNLOADED:-}" ]]
    then
        stop 'The signed repository setup files are missing. Try again later, or download the complete SmartTar ZIP file.'
    fi
    for tool in curl tar mktemp
    do
        command -v "$tool" >/dev/null 2>&1 || stop "This setup needs the program $tool. Install it with your software manager first."
    done
    printf 'Downloading SmartTar...\n'
    folder="$(mktemp -d "${TMPDIR:-/tmp}/smarttar-setup.XXXXXXXX")"
    # shellcheck disable=SC2064
    trap "rm -rf -- '$folder'" EXIT
    if ! curl -fsSL "$source_url" -o "$folder/smarttar.tar.gz" || ! tar -xzf "$folder/smarttar.tar.gz" -C "$folder" --strip-components=1
    then
        stop 'SmartTar could not be downloaded. Check your internet connection and try again.'
    fi
    # Questions need the keyboard, not the pipe that this script may be coming from.
    if [[ -t 0 ]]
    then
        SMARTTAR_DOWNLOADED=1 bash "$folder/install.sh" "$@" || status=$?
    elif { : < /dev/tty; } 2>/dev/null
    then
        SMARTTAR_DOWNLOADED=1 bash "$folder/install.sh" "$@" < /dev/tty || status=$?
    else
        SMARTTAR_DOWNLOADED=1 bash "$folder/install.sh" "$@" < /dev/null || status=$?
    fi
    exit "$status"
}

has_system_install() {
    [[ -e "$system_program" || -L "$system_program" || -e "$system_command" || -L "$system_command" ]]
}

offer_personal_install() {
    local tool answer
    if [[ ! -t 0 || -e "$data_dir/smarttar.py" || -L "$data_dir/smarttar.py" ]] || has_system_install
    then
        return 1
    fi
    for tool in "${manual_tools[@]}"
    do
        command -v "$tool" >/dev/null 2>&1 || return 1
    done
    printf '\nYou can install the downloaded source for your account now and fix the system update later.\n'
    printf 'You will need to update it manually until you run the normal setup again.\n'
    read -r -p 'Install SmartTar for your account only? [y/N] ' answer || return 1
    [[ "${answer,,}" == y || "${answer,,}" == yes ]]
}

install_package() {
    local helper="$script_dir/tools/configure_repository.py" public_key="$script_dir/packaging/keys/smarttar.asc" installed newest
    local status=0
    if [[ ! -x /usr/bin/python3 ]] || ! command -v sudo >/dev/null 2>&1
    then
        stop 'Python and sudo are required for the one-time system package setup.'
    fi
    printf 'SmartTar installs alongside a full system update. You can review the changes first.\n'
    printf 'If asked for your password, type it and press Enter. It stays invisible as you type.\n\n'
    sudo /usr/bin/python3 "$helper" --key "$public_key" || status=$?
    if (( status != 0 ))
    then
        if (( status == dependency_conflict )) && offer_personal_install
        then
            install_manually
            return
        fi
        return "$status"
    fi
    if [[ ! -f "$system_program" || ! -x "$system_command" ]]
    then
        stop 'The SmartTar system package is not available. Existing user settings were not changed.'
    fi
    "$system_command" --migrate
    installed="$("$system_command" --version 2>/dev/null || true)"
    newest="$(sed -n 's/^VERSION = "\([0-9.]*\)"$/\1/p' "$script_dir/smarttar.py")"
    if [[ -n "$installed" && -n "$newest" && "$installed" != "$newest" ]]
    then
        # The source on GitHub can be ahead of the signed package for a while.
        printf '\nSmartTar %s is ready. Version %s is not in the update source yet.\n' "$installed" "$newest"
        printf 'It arrives with your normal system updates as soon as it is published.\n'
        return
    fi
    printf '\nSmartTar is ready. You find it in your app menu.\n'
    printf 'Double-click a downloaded app to install it, or right-click it and choose Install with SmartTar.\n'
    printf 'To change file types, open SmartTar and choose Default app for downloads.\n'
    printf 'New versions of SmartTar arrive with your normal system updates.\n'
}

install_manually() {
    local required
    if has_system_install
    then
        stop 'SmartTar already has a system package. Manual installation would hide its updates.' \
            'Run bash install.sh without --manual to finish package setup.'
    fi
    for required in "${manual_tools[@]}"
    do
        command -v "$required" >/dev/null 2>&1 || stop "Missing dependency: $required" "$(install_hint)"
    done
    mkdir -p "$data_dir"
    install -m 755 "$script_dir/smarttar.py" "$data_dir/smarttar.py"
    python3 "$data_dir/smarttar.py" --setup
    printf '\nSmartTar v1.1.0 is installed for your account. You find it in your app menu.\n'
    printf 'Double-click a downloaded app to install it, or right-click it and choose Install with SmartTar.\n'
    printf 'To change file types, open SmartTar and choose Default app for downloads.\n'
    printf 'This manual installation does not update itself. Run this setup again to get a new version.\n'
    printf 'If something does not work, check it with: python3 "%s/smarttar.py" --doctor\n' "$data_dir"
}

main() {
    if [[ "$EUID" -eq 0 || -n "${SUDO_USER:-}" || -n "${SUDO_UID:-}" ]]
    then
        stop 'Run this installer as your normal desktop user, without sudo.'
    fi
    if [[ "$#" -gt 1 || ( "$#" -eq 1 && "$1" != '--manual' ) ]]
    then
        stop 'Usage: bash install.sh [--manual]'
    fi
    data_dir="${XDG_DATA_HOME:-$HOME/.local/share}/smarttar"
    script_dir=''
    if [[ -f "$script_file" ]]
    then
        script_dir="$(cd -- "$(dirname -- "$script_file")" && pwd)"
    fi
    if [[ "$#" -eq 0 ]]
    then
        if grep -Eqs '^ID="?steamos"?$' "$os_release"
        then
            printf 'SteamOS does not keep changes to its system files, so SmartTar is installed for your account only.\n'
            set -- --manual
        elif ! command -v pacman >/dev/null 2>&1
        then
            stop 'This setup is for CachyOS, Arch Linux and similar systems.' \
                'On another system with KDE Plasma, SmartTar can be installed for your account only:' \
                'curl -fsSL https://raw.githubusercontent.com/HaytamElbouhmidi/smarttar/main/install.sh | bash -s -- --manual'
        fi
    fi
    if [[ -z "$script_dir" || ! -f "$script_dir/smarttar.py" || ! -f "$script_dir/tools/configure_repository.py" || ! -f "$script_dir/packaging/keys/smarttar.asc" ]]
    then
        download_and_continue "$@"
    fi
    if [[ "$#" -eq 0 ]]
    then
        install_package
    else
        install_manually
    fi
}

# Bash reads the script up to this line first, so an interrupted download never runs half of it.
main "$@"
