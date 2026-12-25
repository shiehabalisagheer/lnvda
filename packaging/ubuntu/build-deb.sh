#!/usr/bin/env bash
# Builds lnvda_VERSION_ARCH.deb, one package for Ubuntu 24.04 LTS and every later release. As NVDA
# does on Windows, it carries its own Python: Ubuntu 24.04's Python 3.12 and its standard library in
# /usr/lib/lnvda, and every Python module LNVDA imports, wxPython 4.3.2 among them, in
# /usr/lib/lnvda/python. It takes from the system only the C libraries every Ubuntu desktop has, GTK,
# AT-SPI, PipeWire, eSpeak NG and liblouis, which the package names as dependencies so that apt
# installs and updates them. A release that moves to another Python therefore changes nothing.
#
#   bash packaging/ubuntu/build-deb.sh [--install-build-deps] [--out DIR]
#
# Build it on Ubuntu 24.04, the oldest release it installs on, because what it links against there
# later releases still carry. It needs root, or sudo, to put the bundled Python where the package
# installs it, because the build fixes that path into LNVDA. Set LNVDA_WHEELS to a directory to keep
# the wheels it builds between runs; wxPython takes about an hour to compile on four cores.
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

# The Python modules shipped in the package, at pyproject.toml's versions, and the modules those
# need that pyproject.toml takes from the system.
WXPYTHON=4.3.2
PYGOBJECT=3.58.0
PRIVATE_WHEELS=(
	bleak==3.0.2 cryptography==50.0.2 pyserial==3.5 configobj requests==2.34.2 url-normalize==3.0.1
	schedule==1.2.2 fast-diff-match-patch==2.1.0 nh3==0.3.7 fuzzysearch==0.8.1 markdown==3.11.2
	pyphen==0.18.1 detect-secrets==1.5.0 regex==2026.9.29 python-xlib==0.33 pywayland==0.4.19
	xkbcommon==1.5.1 psutil dbus-fast cffi attrs pyyaml
)
# What only building the documentation needs.
DOC_MODULES=(markdown pymdown-extensions mdx-truly-sane-lists markdown-link-attr-modifier==0.2.1 mdx-gh-links==0.4 l2m4m==1.0.4 lxml nh3)
DOC_LANGUAGES=en,ar

# Ubuntu's Python 3.12, which the package copies, and where it goes.
SYSTEM_PYTHON=/usr/bin/python3.12
BUNDLE=/usr/lib/lnvda
PYTHON=$BUNDLE/bin/python3.12
PRIVATE=$BUNDLE/python
# The parts of the standard library LNVDA never imports: tests, IDLE, Tk, the tools that install
# Python modules, curses and readline. _decimal links libmpdec, which later releases carry at
# another version; decimal then takes its pure Python implementation.
STDLIB_DROP=(
	test idlelib tkinter turtledemo turtle.py lib2to3 ensurepip venv pydoc_data dist-packages
	site-packages config-3.12-x86_64-linux-gnu curses dbm sqlite3/test EXTERNALLY-MANAGED
	sitecustomize.py
)
DYNLOAD_DROP=('_test*' '_xx*' 'xx*' '_curses*' '_dbm*' '_gdbm*' 'readline*' 'ossaudiodev*' '_decimal*')
# Programs and scripts the wheels bring, their tests, and wxPython's tools are not LNVDA's.
PRIVATE_DROP=(bin include tests wx/py wx/lib/pdfviewer wx/include gi/include)
# Where postinst compiles the modules, and prerm removes what it compiled.
COMPILED=("$BUNDLE" /usr/share/linda)

# What LNVDA runs on, from Ubuntu: systemd-sysusers, with which postinst makes linda-keyd's user,
# the typelibs and services PyGObject reaches, eSpeak NG's voices and liblouis's tables. The shared libraries are added below as dpkg-shlibdeps finds them.
# Recommends: sound through PipeWire's Pulse server, braille through BRLTTY, OCR, and ICU, by which
# LNVDA finds words and sentences in text: each release carries its own, by another name, and LNVDA
# takes whichever is there. Suggests: Wine, for Windows speech engines, which stay off by default.
DEPENDS=(gir1.2-atspi-2.0 gir1.2-gtk-3.0 at-spi2-core liblouis20 liblouis-data libespeak-ng1 espeak-ng-data)
# Either package has systemd-sysusers. It stays out of DEPENDS, which the build installs, because
# apt-get install takes package names, not a choice between them.
SYSUSERS="systemd | systemd-standalone-sysusers"
RECOMMENDS=(pipewire-audio brltty tesseract-ocr tesseract-ocr-ara
	"libicu74 | libicu76 | libicu77 | libicu78 | libicu79 | libicu80 | libicu81 | libicu82")
SUGGESTS=(wine)

BUILD_DEPS=(
	build-essential pkg-config python3.12 python3.12-dev python3.12-venv gettext ninja-build cmake
	libgtk-3-dev libjpeg-dev libpng-dev libtiff-dev libnotify-dev libsm-dev libxtst-dev
	libxkbcommon-dev libwayland-dev libpipewire-0.3-dev libclang-dev libicu-dev liblouis-dev
	libatspi2.0-dev libgirepository-2.0-dev libespeak-ng-dev unicode-cldr-core dpkg-dev file
	python3-louis python3-brlapi "${DEPENDS[@]}"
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
trap 'rm -rf "${work:?}"' EXIT
wheels=${LNVDA_WHEELS:-$work/wheels}
mkdir -p "$wheels" "$out"

echo "== A build environment on $SYSTEM_PYTHON"
"$SYSTEM_PYTHON" -m venv "$work/venv"
venv="$work/venv/bin"
"$venv/pip" install -q -U pip setuptools wheel "meson>=1.4"
"$venv/pip" install -q "${DOC_MODULES[@]}"

echo "== Python 3.12 in $BUNDLE"
stdlib=$("$SYSTEM_PYTHON" -I -c 'import sysconfig; print(sysconfig.get_path("stdlib"))')
$sudo rm -rf "${BUNDLE:?}"
$sudo mkdir -p "$BUNDLE/bin" "$BUNDLE/lib"
$sudo cp "$(realpath "$SYSTEM_PYTHON")" "$PYTHON"
$sudo cp -a "$stdlib" "$BUNDLE/lib/"
for name in "${STDLIB_DROP[@]}"; do
	$sudo rm -rf "${BUNDLE:?}/lib/python3.12/$name"
done
for pattern in "${DYNLOAD_DROP[@]}"; do
	$sudo find "$BUNDLE/lib/python3.12/lib-dynload" -name "$pattern" -delete
done
$sudo find "$BUNDLE" -name __pycache__ -prune -exec rm -rf {} +
# The copy finds its standard library beside it, and no site-packages but LNVDA's own.
"$PYTHON" -I -c "
import sys
assert sys.prefix == '$BUNDLE', sys.prefix
assert all(p.startswith('$BUNDLE/') for p in sys.path), sys.path
import asyncio, bz2, ctypes, decimal, json, lzma, sqlite3, ssl
print('Python', sys.version.split()[0], 'in', sys.prefix)
"

echo "== wxPython $WXPYTHON, PyGObject $PYGOBJECT and the other modules"
if ! ls "$wheels"/wxpython-"$WXPYTHON"-cp312-*.whl >/dev/null 2>&1; then
	MAKEFLAGS="-j$(nproc)" "$venv/pip" wheel --no-deps -w "$wheels" "wxpython==$WXPYTHON"
fi
# PyGObject against Ubuntu's libgirepository-2.0, without pycairo, which LNVDA does not use.
if ! ls "$wheels"/pygobject-"$PYGOBJECT"-cp312-*.whl >/dev/null 2>&1; then
	"$venv/pip" wheel -q --no-deps -w "$wheels" --config-settings=setup-args=-Dpycairo=disabled \
		"pygobject==$PYGOBJECT"
fi
"$venv/pip" wheel -q -w "$wheels" "${PRIVATE_WHEELS[@]}"
$sudo mkdir -p "$PRIVATE"
$sudo "$venv/pip" install -q --no-compile --no-index --find-links "$wheels" \
	--target "$PRIVATE" "${PRIVATE_WHEELS[@]}"
# wxPython asks for numpy, which only some of its demonstration modules import, and LNVDA never.
$sudo "$venv/pip" install -q --no-deps --no-compile --no-index --find-links "$wheels" \
	--target "$PRIVATE" --upgrade "wxpython==$WXPYTHON" "pygobject==$PYGOBJECT"
# The liblouis and BrlAPI bindings, as Ubuntu builds them for its Python 3.12: louis is pure Python
# over liblouis.so.20, and brlapi needs BRLTTY's libbrlapi, which apt brings with BRLTTY.
systemModules=/usr/lib/python3/dist-packages
$sudo cp -a "$systemModules/louis" "$systemModules"/brlapi.cpython-312-*.so "$PRIVATE/"
for name in "${PRIVATE_DROP[@]}"; do
	$sudo rm -rf "${PRIVATE:?}/$name"
done
"$PYTHON" -I -c "
import sys
sys.path.insert(0, '$PRIVATE')
import brlapi, gi, louis, wx
print('wxPython', wx.__version__, 'PyGObject', gi.__version__)
"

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
mkdir -p "$stage$BUNDLE"
cp -a "$BUNDLE/." "$stage$BUNDLE/"
# Red Hat's SELinux policy does not apply on Ubuntu.
rm -rf "${stage:?}/usr/share/selinux"
find "$stage" -name __pycache__ -prune -exec rm -rf {} +
# Meson installs only the modules source/install-files names: one left out would be missing from the
# package, so the build stops here and names it.
missing=$(comm -23 \
	<(cd "$root/source" && find . -name '*.py' -not -path '*/__pycache__/*' | sed 's|^\./||' | sort) \
	<(cd "$stage/usr/share/linda" && find . -name '*.py' | sed 's|^\./||' | sort))
if [ -n "$missing" ]; then
	echo "These modules are in source/ but not in the package; name them in source/install-files:" >&2
	echo "$missing" >&2
	exit 1
fi
# Type stubs are for editors.
find "$stage$PRIVATE" -name '*.pyi' -delete
find "$stage/usr/lib" "$stage/usr/libexec" -type f \( -name '*.so*' -o -perm -u+x \) \
	-exec sh -c 'file -b "$1" | grep -q ELF && strip --strip-unneeded "$1"' _ {} \;

echo "== The licences"
# Debian's place for them, /usr/share/doc/lnvda, which packaging/deb/copyright describes: LNVDA's own,
# and the licence texts of what the package carries from others where it brings none of its own.
docs="$stage/usr/share/doc/lnvda"
mkdir -p "$docs/third-party"
install -m644 "$root/packaging/deb/copyright" "$root/contributors.txt" "$docs/"
# pyserial's wheel carries no licence file, so its text is kept beside the copyright file.
[ -d "$stage$PRIVATE/pyserial-3.5.dist-info" ] || {
	echo "pyserial is no longer 3.5: replace packaging/deb/third-party/pyserial-3.5-LICENSE.txt" >&2
	exit 1
}
install -m644 "$root/packaging/deb/third-party/"* "$docs/third-party/"
for package in python3.12-minimal libpython3.12-stdlib python3-louis python3-brlapi; do
	install -m644 "/usr/share/doc/$package/copyright" "$docs/third-party/$package.copyright"
done
"$venv/python" -I "$root/tools/cargo-libraries" --notices --vendor-dir "$work/vendor" \
	"$(command -v cargo)" "$work/build/cargo-target" "$docs/third-party"

echo "== The package"
arch=$(dpkg --print-architecture)
version="$(sed -n 's/^version_year = //p; s/^version_major = //p; s/^version_minor = //p' \
	"$root/source/buildVersion.py" | paste -sd.)"
if [ -n "${LNVDA_PACKAGE_VERSION:-}" ]; then
	# A release names its version, which the update check compares with the installed package's.
	version="$LNVDA_PACKAGE_VERSION"
elif git -C "$root" rev-parse --git-dir >/dev/null 2>&1; then
	version="$version+git$(git -C "$root" log -1 --format=%cd --date=format:%Y%m%d).$(git -C "$root" rev-parse --short HEAD)"
fi
mkdir -p "$stage/DEBIAN"
for script in postinst prerm postrm; do
	install -m755 "$root/packaging/deb/$script" "$stage/DEBIAN/$script"
done
# The modules are compiled where they are installed, as Debian compiles its Python packages, so
# that LNVDA does not compile them at every start in directories it cannot write, and the package
# need not carry them. Checked against the source's hash, which an upgrade changes. The bytecode is
# then closed to other users, whatever the umask or a default ACL on /usr/share gave it, as on
# GitHub's runners: the login screen's launcher refuses a tree another user could change.
cat >>"$stage/DEBIAN/postinst" <<POSTINST

if [ "\$1" = configure ]; then
	(umask 022 && $PYTHON -I -m compileall -q -j0 --invalidation-mode checked-hash ${COMPILED[*]} >/dev/null) || true
	find ${COMPILED[*]} -name __pycache__ -type d -prune -exec chmod -R go-w {} + || true
fi
POSTINST
cat >>"$stage/DEBIAN/prerm" <<PRERM

for directory in ${COMPILED[*]}; do
	[ -d "\$directory" ] && find "\$directory" -name __pycache__ -type d -prune -exec rm -rf {} +
done
true
PRERM
# The shared libraries LNVDA's native code, the bundled Python and the modules link against, as
# dpkg-shlibdeps finds them.
mkdir -p "$work/shlibs/debian"
printf 'Source: lnvda\n\nPackage: lnvda\nArchitecture: any\n' >"$work/shlibs/debian/control"
# wxPython's own libraries, and those the wheels bring with them, are found in the package itself.
mapfile -t elves < <(find "$stage/usr/lib/x86_64-linux-gnu" "$stage/usr/libexec" "$stage$BUNDLE" -type f -exec sh -c 'file -b "$1" | grep -q ELF && echo "$1"' _ {} \;)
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
# The size with the modules postinst compiles, which this compiles once to count them and to prove
# that each compiles.
"$PYTHON" -I -m compileall -q -j0 --invalidation-mode checked-hash "${COMPILED[@]/#/$stage}" >/dev/null
size=$(du -sk --exclude=DEBIAN "$stage" | cut -f1)
find "$stage" -name __pycache__ -prune -exec rm -rf {} +
cat >"$stage/DEBIAN/control" <<CONTROL
Package: lnvda
Version: $version
Architecture: $arch
Maintainer: LNVDA <https://github.com/shiehabalisagheer/lnvda>
Installed-Size: $size
Depends: $SYSUSERS, $(join "${DEPENDS[@]}")${shlibs:+, $shlibs}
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
 .
 It carries its own Python 3.12 and Python modules, so one package installs on
 Ubuntu 24.04 LTS and every later release.
CONTROL
deb="$out/lnvda_${version}_${arch}.deb"
dpkg-deb --root-owner-group -Zxz -z9 -Sextreme --build "$stage" "$deb" >/dev/null
echo "== $deb"
du -h "$deb"
