#!/usr/bin/env bash
# Builds lnvda_VERSION_ARCH.deb on Ubuntu 24.04 LTS: LNVDA on Ubuntu's own Python 3.12, GTK, AT-SPI,
# PipeWire, eSpeak NG and liblouis, which the package names as dependencies, so that apt installs
# and updates them. What Ubuntu 24.04 does not package, or packages too old, is built here and
# shipped in /usr/lib/lnvda/python: wxPython 4.3.2, whose lists screen readers can read, and a few
# small modules.
#
#   bash packaging/ubuntu/build-deb.sh [--install-build-deps] [--out DIR]
#
# It needs root, or sudo, to put the private modules where the package installs them, because the
# build fixes that path into LNVDA. Set LNVDA_WHEELS to a directory to keep the wheels it builds
# between runs; wxPython takes about an hour to compile on four cores.
set -euo pipefail

root=$(cd "$(dirname "$0")/../.." && pwd)
out="$root/dist"
installDeps=0
while [ $# -gt 0 ]; do
	case "$1" in
	--install-build-deps) installDeps=1 ;;
	--out)
		out=$(realpath -m "$2")
		shift
		;;
	*)
		echo "Unknown option: $1" >&2
		exit 2
		;;
	esac
	shift
done

sudo=""
[ "$(id -u)" -eq 0 ] || sudo=sudo

# Versions of the modules shipped privately, as nix/python-packages.nix and flake.nix take them.
WXPYTHON=4.3.2
PRIVATE_WHEELS=(nh3 fast-diff-match-patch==2.1.0 fuzzysearch==0.8.1 pywayland detect-secrets==1.5.0 "bleak>=1.0,<2" xkbcommon==1.5.1)
# What only building the documentation needs.
DOC_MODULES=(markdown pymdown-extensions mdx-truly-sane-lists markdown-link-attr-modifier==0.2.1 mdx-gh-links==0.4 l2m4m==1.0.4 lxml nh3)
DOC_LANGUAGES=en,ar
PRIVATE=/usr/lib/lnvda/python
PYTHON=/usr/bin/python3.12

# What LNVDA runs on, from Ubuntu. Recommends: braille through BRLTTY, sound through PipeWire's
# Pulse server and OCR. Suggests: Wine, for Windows speech engines, which stay off by default.
DEPENDS=(
	python3.12 python3-gi gir1.2-atspi-2.0 gir1.2-gtk-3.0 at-spi2-core
	python3-configobj python3-cryptography python3-louis liblouis-data python3-markdown
	python3-pyphen python3-regex python3-requests python3-schedule python3-serial
	python3-url-normalize python3-xlib python3-yaml python3-attr python3-cffi-backend
	python3-cffi python3-dbus-fast python3-psutil libespeak-ng1 espeak-ng-data
)
RECOMMENDS=(pipewire-audio python3-brlapi tesseract-ocr tesseract-ocr-ara)
SUGGESTS=(wine)

BUILD_DEPS=(
	build-essential pkg-config python3.12-dev python3.12-venv gettext ninja-build cmake
	libgtk-3-dev libjpeg-dev libpng-dev libtiff-dev libnotify-dev libsm-dev libxtst-dev
	libxkbcommon-dev libpipewire-0.3-dev libclang-dev libicu-dev liblouis-dev libatspi2.0-dev
	libespeak-ng-dev unicode-cldr-core dpkg-dev "${DEPENDS[@]}"
)

if [ "$installDeps" -eq 1 ]; then
	$sudo apt-get update
	$sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y "${BUILD_DEPS[@]}"
fi
command -v cargo >/dev/null || {
	echo "cargo 1.89 or newer is needed, for example from rustup" >&2
	exit 1
}

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
wheels=${LNVDA_WHEELS:-$work/wheels}
mkdir -p "$wheels" "$out"

echo "== A build environment on $PYTHON"
"$PYTHON" -m venv "$work/venv"
venv="$work/venv/bin"
"$venv/pip" install -q -U pip setuptools wheel "meson>=1.4"
"$venv/pip" install -q "${DOC_MODULES[@]}"

echo "== wxPython $WXPYTHON and the other private modules"
if ! ls "$wheels"/wxpython-"$WXPYTHON"-cp312-*.whl >/dev/null 2>&1; then
	MAKEFLAGS="-j$(nproc)" "$venv/pip" wheel --no-deps -w "$wheels" "wxpython==$WXPYTHON"
fi
"$venv/pip" wheel -q --no-deps -w "$wheels" "${PRIVATE_WHEELS[@]}"
$sudo rm -rf "$PRIVATE"
$sudo mkdir -p "$PRIVATE"
$sudo "$venv/pip" install -q --no-deps --no-compile --no-index --find-links "$wheels" \
	--target "$PRIVATE" "wxpython==$WXPYTHON" "${PRIVATE_WHEELS[@]}"
# Programs and scripts the wheels bring, and wxPython's tools, are not LNVDA's.
$sudo rm -rf "$PRIVATE/bin" "$PRIVATE/wx/py" "$PRIVATE/wx/lib/pdfviewer" \
	"$PRIVATE/wx/include"
"$PYTHON" -c "import sys; sys.path.insert(0, '$PRIVATE'); import wx; print('wxPython', wx.__version__)"

echo "== The documentation in $DOC_LANGUAGES"
"$venv/python" -B "$root/tools/build-artifacts" --docs-out "$work/docs" --doc-languages "$DOC_LANGUAGES"

echo "== The crates"
(cd "$root/engine" && cargo vendor --locked "$work/vendor" >/dev/null)

echo "== LNVDA"
"$venv/meson" setup "$work/build" "$root" --prefix=/usr --buildtype=release \
	-Dpython="$PYTHON" -Dprivate_modules="$PRIVATE" -Dprebuilt_docs="$work/docs" \
	-Dkeyd_service=true -Dcargo_vendor_dir="$work/vendor"
"$venv/meson" compile -C "$work/build"
stage="$work/stage"
DESTDIR="$stage" "$venv/meson" install -C "$work/build" --no-rebuild >/dev/null
mkdir -p "$stage$PRIVATE"
cp -a "$PRIVATE/." "$stage$PRIVATE/"
# Red Hat's SELinux policy does not apply on Ubuntu.
rm -rf "$stage/usr/share/selinux"
find "$stage" -name __pycache__ -prune -exec rm -rf {} +
find "$stage/usr/lib" "$stage/usr/libexec" -type f \( -name '*.so*' -o -perm -u+x \) \
	-exec sh -c 'file -b "$1" | grep -q ELF && strip --strip-unneeded "$1"' _ {} \;

echo "== The package"
arch=$(dpkg --print-architecture)
version="$(sed -n 's/^version_year = //p; s/^version_major = //p; s/^version_minor = //p' \
	"$root/source/buildVersion.py" | paste -sd.)"
if git -C "$root" rev-parse --git-dir >/dev/null 2>&1; then
	version="$version+git$(git -C "$root" log -1 --format=%cd --date=format:%Y%m%d).$(git -C "$root" rev-parse --short HEAD)"
fi
mkdir -p "$stage/DEBIAN"
for script in postinst prerm postrm; do
	install -m755 "$root/packaging/deb/$script" "$stage/DEBIAN/$script"
done
# The shared libraries LNVDA's own native code links against, as dpkg-shlibdeps finds them.
mkdir -p "$work/shlibs/debian"
printf 'Source: lnvda\n\nPackage: lnvda\nArchitecture: any\n' >"$work/shlibs/debian/control"
# wxPython's own libraries, and those the wheels bring with them, are found in the package itself.
mapfile -t elves < <(find "$stage/usr/lib/x86_64-linux-gnu" "$stage/usr/libexec" "$stage$PRIVATE" -type f -exec sh -c 'file -b "$1" | grep -q ELF && echo "$1"' _ {} \;)
mapfile -t libDirs < <(printf '%s\n' "${elves[@]}" | xargs -n1 dirname | sort -u)
shlibs=$(cd "$work/shlibs" && dpkg-shlibdeps -O --ignore-missing-info "${libDirs[@]/#/-l}" "${elves[@]/#/-e}" | sed -n 's/^shlibs:Depends=//p')
[ -n "$shlibs" ] || {
	echo "dpkg-shlibdeps found no libraries" >&2
	exit 1
}
join() {
	local list
	list=$(printf '%s, ' "$@")
	echo "${list%, }"
}
size=$(du -sk --exclude=DEBIAN "$stage" | cut -f1)
cat >"$stage/DEBIAN/control" <<CONTROL
Package: lnvda
Version: $version
Architecture: $arch
Maintainer: LNVDA <https://github.com/shiehabalisagheer/lnvda>
Installed-Size: $size
Depends: $(join "${DEPENDS[@]}")${shlibs:+, $shlibs}
Recommends: $(join "${RECOMMENDS[@]}")
Suggests: $(join "${SUGGESTS[@]}")
Section: misc
Priority: optional
Homepage: https://github.com/shiehabalisagheer/lnvda
Description: screen reader for the Linux desktop, based on NVDA
 LNVDA (Linux Non-visual Desktop Access) is NVDA, the Windows screen reader,
 brought to Linux: its commands, settings, browse mode and add-ons, reading
 programs through AT-SPI and speaking through PipeWire. It includes
 linda-keyd, the service that gives it the keyboard in a Wayland session.
CONTROL
deb="$out/lnvda_${version}_${arch}.deb"
dpkg-deb --root-owner-group -Zxz --build "$stage" "$deb" >/dev/null
echo "== $deb"
du -h "$deb"
