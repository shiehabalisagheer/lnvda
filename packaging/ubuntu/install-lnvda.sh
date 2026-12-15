#!/usr/bin/env bash
# Installs LNVDA on Ubuntu 24.04 LTS or later: what Nix needs, Nix itself if it is not there,
# LNVDA in your Nix profile, linda-keyd for a Wayland session, and an autostart entry if you ask.
#
#   bash install-lnvda.sh             install, or bring LNVDA up to date
#   bash install-lnvda.sh --autostart also start LNVDA when you sign in
#   bash install-lnvda.sh --ocr       also install Tesseract with English and Arabic, for OCR
#   bash install-lnvda.sh --wine      also install Wine, for Windows speech engines such as Vocalizer
#
# Run it as yourself, not with sudo: it asks for your password when a step needs it.
# The first install compiles parts of LNVDA, which takes around twenty minutes and several
# gigabytes of disk, and is silent while it works.
set -euo pipefail

FLAKE="github:shiehabalisagheer/lnvda"
KEYD_RELEASE="https://github.com/shiehabalisagheer/lnvda/releases/download/linda-keyd"
NIX_INSTALLER="https://nixos.org/nix/install"

autostart=0
extras=()
for arg in "$@"; do
	case "$arg" in
	--autostart) autostart=1 ;;
	--ocr) extras+=(tesseract-ocr tesseract-ocr-eng tesseract-ocr-ara) ;;
	--wine) extras+=(wine) ;;
	-h | --help)
		sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
		exit 0
		;;
	*)
		echo "Unknown option: $arg" >&2
		exit 2
		;;
	esac
done

say() { printf '\n== %s\n' "$*"; }
fail() {
	printf '\nLNVDA was not installed: %s\n' "$*" >&2
	exit 1
}

[ "$(id -u)" -ne 0 ] || fail "run this script as yourself, without sudo."
[ -r /etc/os-release ] || fail "this does not look like Ubuntu."
# shellcheck disable=SC1091
. /etc/os-release
case " ${ID:-} ${ID_LIKE:-} " in
*" ubuntu "* | *" debian "*) ;;
*) fail "this script is for Ubuntu; the readme has the steps for other systems." ;;
esac

case "$(uname -m)" in
x86_64) debArch=amd64 ;;
aarch64) debArch=arm64 ;;
*) fail "LNVDA runs on 64-bit Intel, AMD and ARM processors only." ;;
esac

say "Installing what Nix and LNVDA need from Ubuntu: curl, xz-utils, the accessibility bus and PipeWire"
sudo apt-get update
sudo apt-get install -y curl xz-utils at-spi2-core pipewire-audio "${extras[@]}"

if ! command -v nix >/dev/null 2>&1 && [ -e /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh ]; then
	# shellcheck disable=SC1091
	. /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
fi
if ! command -v nix >/dev/null 2>&1; then
	say "Installing Nix with its official installer"
	curl --proto '=https' --tlsv1.2 -fsSL "$NIX_INSTALLER" | sh -s -- --daemon --yes
	# shellcheck disable=SC1091
	. /nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh
fi

say "Turning on Nix's flakes for your user"
mkdir -p "$HOME/.config/nix"
if ! grep -qs '^experimental-features.*flakes' "$HOME/.config/nix/nix.conf"; then
	echo "experimental-features = nix-command flakes" >>"$HOME/.config/nix/nix.conf"
fi

say "Installing LNVDA in your Nix profile; the first time, this takes around twenty minutes"
if nix profile list 2>/dev/null | grep -q "shiehabalisagheer/lnvda"; then
	nix profile upgrade --all
else
	nix profile install "$FLAKE"
fi

say "Installing linda-keyd, which LNVDA needs for its keys in a Wayland session"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
if curl -fL --proto '=https' -o "$work/linda-keyd_${debArch}.deb" "$KEYD_RELEASE/linda-keyd_${debArch}.deb"; then
	sudo apt-get install -y "$work/linda-keyd_${debArch}.deb"
else
	echo "linda-keyd could not be downloaded. In an X11 session LNVDA works without it; in a Wayland"
	echo "session, run this script again later, or see the readme's section on linda-keyd."
fi

if getent group brlapi >/dev/null && ! id -nG | grep -qw brlapi; then
	say "Letting you use braille displays through BRLTTY"
	sudo usermod -aG brlapi "$USER"
fi

if [ "$autostart" -eq 1 ]; then
	say "Starting LNVDA when you sign in"
	mkdir -p "$HOME/.config/autostart"
	cat >"$HOME/.config/autostart/linda.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=LNVDA
Exec=$HOME/.nix-profile/bin/linda
DESKTOP
fi

say "LNVDA is installed"
echo "Sign out and in again once, then start it with the command: linda"
echo "Stop Orca first, or the two will talk over each other."
echo "Settings are in ~/.config/linda, and the log is ~/.local/state/linda/nvda.log."
