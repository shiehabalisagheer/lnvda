# LNVDA

LNVDA, Linux Non-visual Desktop Access, is a screen reader for the Linux desktop, made for Ubuntu 24.04 LTS and later.
It is a fork of [Linda](https://github.com/getlinda/linda). It differs from Linda in that its virtual buffer storage is written in Rust (`engine/crates/vbufstore`) instead of C++, it is delivered as an Ubuntu package, and its Nix build leaves the Wine bridge out.

The command is `lnvda`. `linda`, the command it was forked with, starts the same program, and its settings and logs stay in the `linda` directories, so a configuration made under Linda carries over.

LNVDA is NVDA, the screen reader most blind people use on Windows, brought to Linux.
The commands, the settings, browse mode for web pages and the add-on interface are NVDA's own, so what you know from NVDA works here the way you expect.
Underneath, LNVDA reads programs through AT-SPI and speaks through PipeWire.
It takes its keys from the X server in an X11 session, and in a Wayland session through linda-keyd, a small system service of its own that holds the keyboards in the kernel.

LNVDA is based on NVDA 2026.3.3 by NV Access and the NVDA contributors.
It is an independent project and is not affiliated with or endorsed by NV Access.
Please report problems with LNVDA [here](https://github.com/shiehabalisagheer/lnvda/issues), never to NV Access.

## Where it stands

LNVDA is in beta, and changes every day.
It is used on Ubuntu's GNOME desktop, and Linda, which it is forked from, is used every day in an X11 session with the MATE desktop, so the daily paths there work, and plenty of corners are still rough.
Wayland sessions are newer: they have been tested in virtual machines, with a first report from a real machine, and the section "Wayland sessions" below says what was tested on which desktop.

What works today in an X11 session:

* Speech with eSpeak NG and with [openevv](https://github.com/Mudb0y/openevv). Both come with LNVDA.
* GTK and Qt programs, the MATE desktop, terminals.
* Firefox, Chromium and Electron programs such as Discord, in browse mode: single letter navigation, the elements list, find, tables, forms and focus mode, live regions, and in Firefox a change of voice when the page changes language.
* NVDA's keyboard commands in the desktop and laptop layouts, with Insert, Caps Lock or both as the modifier key, which LNVDA calls the LNVDA key. Input help, object navigation and the review cursor are there.
* Virtual Review (`LNVDA+Ctrl+W`) opens the focused window's accessible text in a read-only dialog. Use the arrow keys to read, Shift with the navigation keys to select, and Ctrl+C to copy. Press Escape or the same shortcut to close.
* The add-on store. An add-on that keeps to NVDA's own interfaces works. One that calls Windows directly does not and cannot.
* Scripts that speak through Orca keep working: while LNVDA runs it answers `PresentMessage` on `org.gnome.Orca.Service`.
* `lnvda say`, which speaks one sentence from the command line and exits.
* Braille displays, through BRLTTY.
* OCR (`LNVDA+r`) with Tesseract, in place of Windows OCR, to read text in images and inaccessible programs, Arabic among its languages. It needs Tesseract installed, as under "What you need". In GNOME's Wayland session it reads the screen through GNOME's screenshot portal and needs the GNOME Shell extension; other Wayland sessions let no program read the screen.
* Remote Access: controlling one computer from another through a relay server, with NVDA on Windows at the other end too.
* Sound split (`LNVDA+Alt+S`), which puts LNVDA on one side and other programs on the other, through PipeWire or PulseAudio.
* The magnifier, in GNOME: NVDA's magnifier commands drive GNOME's own zoom (`NVDA+Shift+W`, `NVDA+Shift+=`, `NVDA+Shift+-`, `NVDA+Shift+I`).
* MATE's screen locker: LNVDA says that the screen is locked, reads only the unlock prompt, and speaks none of the password.

What does not work yet:

* The parts of NVDA built on Windows services: touch.
* A Chromium or Electron program that was started before LNVDA had ever run stays silent until you restart it, and LNVDA tells you which one a few seconds after it starts. From its first run on, LNVDA leaves accessibility on and writes `~/.config/environment.d/60-lnvda-accessibility.conf`, so that programs started while it is not running, in this session and those after it, can be read once it starts. Remove that file to stop this.
* Steam's gamescope session, which has not been tested.
* Screen lockers other than MATE's, such as those of Xfce and Cinnamon, light-locker and xscreensaver, which have not been tested.
* Anything but 64-bit Intel, AMD and ARM machines, and any Unix but Linux.
* Windows programs under Wine on ARM machines: LNVDA's Wine bridge is built for Intel and AMD machines alone.

## What you need

* A 64-bit Intel, AMD or ARM (aarch64) machine running Linux.
* An X11 session, or one of the Wayland sessions under "Wayland sessions" with linda-keyd installed. MATE, Xfce and Cinnamon are X11 desktops. KDE Plasma has an X11 session on distributions that still ship it. GNOME has had none since GNOME 49.
* PipeWire as the sound server. Without it, LNVDA plays through PulseAudio, and with no sound server at all straight through ALSA; `LINDA_AUDIO_SINK=pulse` or `LINDA_AUDIO_SINK=alsa` chooses one of them yourself.
* The accessibility bus, which is the package `at-spi2-core` nearly everywhere and is usually installed already.
* For OCR (LNVDA+r), optionally Tesseract from your distribution, with the data for your languages: `tesseract` and `tesseract-langpack-*` on Fedora, `tesseract-ocr` and `tesseract-ocr-*` on Debian and Ubuntu.
* The Nix package manager with flakes switched on. Nix is how LNVDA is built and delivered on every distribution for now. It installs beside your distribution's own packages and changes none of them.

## Installing LNVDA on Ubuntu as a package

One .deb package installs LNVDA on Ubuntu 24.04 LTS and on every later release, such as Ubuntu 26.04.
As NVDA does on Windows, it carries its own Python 3.12 and all the Python modules LNVDA uses, wxPython 4.3.2 among them, in `/usr/lib/lnvda`, so a release that moves to another Python changes nothing for it.
It takes from Ubuntu only what every Ubuntu desktop has, GTK, AT-SPI, PipeWire, eSpeak NG and liblouis, which apt installs as its dependencies and keeps up to date with the rest of the system.
The package is about 35 MB to download and about 200 MB installed.

Download the package from the latest release on the [Releases page](https://github.com/shiehabalisagheer/lnvda/releases); every release so far is a beta.
Each run of the `ubuntu-deb` check on GitHub also builds the package, installs and checks it on Ubuntu 24.04 and 26.04, and keeps it as the run's artifact, `lnvda-deb`, for testing a change before it is released.
Install it with apt, which fetches its dependencies:

```
sudo apt install ./lnvda_*.deb
```

It also recommends PipeWire's audio, BRLTTY for braille, and Tesseract with Arabic for OCR, which apt installs too unless told not to, and suggests Wine, for Windows speech engines, which stays off until you turn it on in Select Synthesizer.
A copy that the package did not install, such as one run with Nix, offers the same in its Tools menu: Install LNVDA downloads the newest release's package from GitHub, installs it with apt, asking for the administrator password, and starts the installed copy in its place.

Start it with the command `lnvda`; in a Wayland session, sign out and in again once first, so that linda-keyd, which the package installs and starts, gives it the keyboard.

A portable copy runs from any folder, such as a USB stick, without being installed, and keeps its settings in its `userConfig` folder.
Each release has one, `lnvda_VERSION.portable.tar.gz`: unpack it anywhere and start it with the `lnvda` command inside.
The installed LNVDA, or a portable copy, makes another with Tools > Create portable copy.
It uses the computer's own GTK, AT-SPI, PipeWire, eSpeak NG and liblouis, which every Ubuntu desktop has.
In a Wayland session it has no keys unless linda-keyd is installed, since that is a system service, and it does not run at the login screen.

Once installed, LNVDA checks GitHub once a day for a newer stable release, as NVDA checks for its own, and offers to download and install it; Help > Check for update asks at once. A beta is never offered as an update.

To build the package yourself, on Ubuntu 24.04, the oldest release it installs on, with Rust 1.89 or newer from rustup:

```
bash packaging/ubuntu/build-deb.sh --install-build-deps
```

The first build compiles wxPython, which takes about an hour on four cores; set `LNVDA_WHEELS` to a directory to keep it for later builds.
The package lands in `dist/`.

## Try it

With the requirements in place, one command fetches, builds and starts LNVDA.

```
nix run github:shiehabalisagheer/lnvda
```

Nix has no ready-made download of LNVDA, so the first start compiles parts of it on your machine. On Ubuntu, the package above starts at once.
That takes around twenty minutes on a recent computer and several gigabytes of disk, and it is silent while it works.
Every start after that is immediate.

Stop Orca, or any other screen reader, before you start LNVDA, or the two will talk over each other.
Starting LNVDA while another copy of LNVDA runs replaces that copy.

In a Wayland session, install linda-keyd first, with the screen reader you use today. Without it LNVDA starts, speaks and reads the screen, but has no keys.

## Setting up, step by step

Linda, which LNVDA is forked from, is developed and used every day on NixOS with the MATE desktop.
On other distributions LNVDA runs through Nix in the same way, but those routes have had far less use.
The steps below follow each distribution's own documentation. If one of them is wrong for you, please open an issue.

### On every distribution

Check which kind of session you are in. This prints `x11` or `wayland`.

```
echo $XDG_SESSION_TYPE
```

If it prints `wayland`, LNVDA needs linda-keyd, which the NixOS section below and the section "linda-keyd on other distributions" install, and "Wayland sessions" says which desktops have been tested.
If you would rather stay with X11, sign out and pick another session at the login screen: one with X11 or Xorg in its name, or a desktop that only runs on X11, such as MATE or Xfce.

Check that PipeWire is running. This prints `active` when it is.

```
systemctl --user is-active pipewire
```

Switch flakes on for Nix, once Nix is installed. The first command makes the folder for Nix's settings and the second adds the line.

```
mkdir -p ~/.config/nix
```

```
echo "experimental-features = nix-command flakes" >> ~/.config/nix/nix.conf
```

For braille, BRLTTY has to be running and driving your display, as your distribution's `brltty` package usually does once the display is plugged in, and you have to be in the `brlapi` group, which may use BRLTTY's BrlAPI. This adds you to the group; sign out and in afterwards.

```
sudo usermod -aG brlapi $USER
```

On NixOS, `services.brltty.enable = true;` runs BRLTTY and makes the group instead, and adding `"brlapi"` to your user's `extraGroups` puts you in it. LNVDA's default braille display, Automatic, then finds BRLTTY by itself.

### NixOS

Nothing needs installing to try it in an X11 session: `nix run github:shiehabalisagheer/lnvda` is enough once flakes are on.

Your configuration needs the accessibility bus and PipeWire.

```nix
services.gnome.at-spi2-core.enable = true;
services.pipewire.enable = true;
services.pipewire.pulse.enable = true;
```

Keep the first of those lines on KDE Plasma too. NixOS's Plasma module turns the accessibility bus on only through Orca's option, `services.orca.enable`, which it sets by default, so with Orca turned off and without that line LNVDA has nothing to read.

To have the `linda` command installed for good, add LNVDA's flake to your system's configuration.
For a Wayland session, also turn on linda-keyd, from the same flake. In an X11 session it is optional, and LNVDA takes its keys through it while it runs, unless "Take keys from" in the Advanced settings is set to the X display alone. Leave out the lines that name linda-keyd if you do not want it.
How to add the flake depends on how your system is configured. Both ways need flakes turned on.

If your system is configured by a flake, `/etc/nixos/flake.nix`, add LNVDA to its inputs, and to the modules of your system, here `myhost`:

```nix
{
  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    linda.url = "github:shiehabalisagheer/lnvda";
  };

  outputs = { nixpkgs, linda, ... }: {
    nixosConfigurations.myhost = nixpkgs.lib.nixosSystem {
      modules = [
        ./configuration.nix
        linda.nixosModules.linda-keyd
        ({ pkgs, ... }: {
          environment.systemPackages = [ linda.packages.${pkgs.stdenv.hostPlatform.system}.default ];
          services.linda-keyd.enable = true;
        })
      ];
    };
  };
}
```

Then `sudo nixos-rebuild switch` builds it, and `nix flake update linda` in `/etc/nixos`, followed by a rebuild, updates LNVDA later.

If your system is configured by `/etc/nixos/configuration.nix` alone, put this in a file of its own, `/etc/nixos/linda.nix`:

```nix
{ pkgs, ... }:
let
  linda = builtins.getFlake "github:shiehabalisagheer/lnvda";
in
{
  imports = [ linda.nixosModules.linda-keyd ];
  environment.systemPackages = [ linda.packages.${pkgs.stdenv.hostPlatform.system}.default ];
  services.linda-keyd.enable = true;
}
```

and add it to the `imports` list near the top of `configuration.nix`, next to `./hardware-configuration.nix`:

```nix
imports = [ ./hardware-configuration.nix ./linda.nix ];
```

Then `sudo nixos-rebuild switch` builds it, and `sudo nixos-rebuild switch --refresh` updates LNVDA later.

After the rebuild, this prints `active` when the helper runs.

```
systemctl is-active linda-keyd
```

linda-keyd lets in a program of any local user whose session is in front. To let in only the members of one group, name the group, make it, and add `"linda"` to your user's `extraGroups`. A change of membership counts from LNVDA's next start, with no new sign-in.

```nix
services.linda-keyd.allowedGroup = "linda";
```

```nix
users.groups.linda = { };
```

### Debian, Ubuntu and Linux Mint

Install what the Nix installer needs, and the accessibility bus.

```
sudo apt install curl xz-utils at-spi2-core
```

If PipeWire was not active above, this replaces PulseAudio with it. Sign out and in again afterwards.

```
sudo apt install pipewire-audio
```

Install Nix with its official installer, then open a new terminal.

```
curl --proto '=https' --tlsv1.2 -L https://nixos.org/nix/install | sh -s -- --daemon
```

Debian 13 and later can use Debian's own package instead: `sudo apt install nix-setup-systemd`, then `sudo adduser $USER nix-users`, then sign out and in. The Nix in Debian 12 is too old.

Ubuntu's own desktop is GNOME, which has no X11 session from Ubuntu 25.10 on, so there LNVDA needs linda-keyd. Ubuntu MATE, Xubuntu and Linux Mint are X11 desktops.

### Fedora

Fedora uses PipeWire and has the accessibility bus installed.

From Fedora 44, Nix is in Fedora's own repositories. Install it and start its service.

```
sudo dnf install nix
```

```
sudo systemctl enable --now nix-daemon
```

On older Fedora releases, SELinux gets in the way of the official Nix installer's usual mode. The Nix manual describes the choices.

Fedora Workstation is GNOME, which has no X11 session from Fedora 43 on, so there LNVDA needs linda-keyd. The MATE, Xfce and Cinnamon spins are X11 desktops.

### Arch Linux and its relatives

Install Nix, the accessibility bus and PipeWire.

```
sudo pacman -S nix at-spi2-core pipewire pipewire-pulse wireplumber
```

Start the Nix service.

```
sudo systemctl enable --now nix-daemon
```

If `nix` then says it may not reach the daemon's socket, add yourself to the `nix-users` group with `sudo gpasswd -a $USER nix-users` and sign out and in.

### openSUSE Tumbleweed

Tumbleweed uses PipeWire and has Nix in its repositories. Install it and start its service.

```
sudo zypper install nix at-spi2-core
```

```
sudo systemctl enable --now nix-daemon
```

### Any other distribution

The official Nix installer works on any distribution that runs systemd.

```
curl --proto '=https' --tlsv1.2 -L https://nixos.org/nix/install | sh -s -- --daemon
```

Then make sure of the three things under "On every distribution", and start LNVDA.

### linda-keyd on other distributions

Nix cannot install a system service outside NixOS, so there linda-keyd comes as a package of your distribution's own kind, for Debian and Ubuntu, Fedora, and Arch Linux, on 64-bit Intel and AMD processors and on 64-bit ARM processors.
The commands below name the Intel and AMD packages. On an ARM machine, use `linda-keyd_arm64.deb`, `linda-keyd.aarch64.rpm` or `linda-keyd-aarch64.pkg.tar.zst` instead.
The helper in it is linked statically, so it needs none of your distribution's libraries, and the service it installs is the one the NixOS module runs.
Each package but the ARM one for Arch Linux, for which Arch Linux publishes no image, is installed and removed in a container of its distribution whenever it is built, but none has yet been tried on a real machine, so please say how it went.
The packages are published in the release tagged linda-keyd when a maintainer runs the linda-keyd packages workflow, not with every change.

On Debian and Ubuntu, this downloads the package into the folder you are in, since apt cannot install from a web address.

```
curl -fLO https://github.com/shiehabalisagheer/lnvda/releases/download/linda-keyd/linda-keyd_amd64.deb
```

This installs it, makes the helper's system user, loads the kernel's virtual keyboard module, and starts the service now and at every boot, as Debian does with a service a package installs.

```
sudo apt install ./linda-keyd_amd64.deb
```

On Fedora, this downloads and installs the package, makes the helper's system user, installs the SELinux policy module for `/dev/uinput`, reloads polkit, and loads the kernel's virtual keyboard module. The packages are not signed until there is a package repository for them, and Fedora 45 refuses a package without a signature unless `--no-gpgchecks` is given.

```
sudo dnf install --no-gpgchecks https://github.com/shiehabalisagheer/lnvda/releases/download/linda-keyd/linda-keyd.x86_64.rpm
```

On Arch Linux, this downloads the package into the folder you are in, since pacman takes a package without a signature only from a file.

```
curl -fLO https://github.com/shiehabalisagheer/lnvda/releases/download/linda-keyd/linda-keyd-x86_64.pkg.tar.zst
```

This installs it, makes the helper's system user and loads the kernel's virtual keyboard module.

```
sudo pacman -U ./linda-keyd-x86_64.pkg.tar.zst
```

Fedora and Arch do not start a service a package installs. On either, this starts it now and at every boot.

```
sudo systemctl enable --now linda-keyd
```

On any of them, this prints `active` when the helper runs.

```
systemctl is-active linda-keyd
```

Updates are not automatic: until there is a package repository, your distribution's updater does not know about linda-keyd.
When you update LNVDA, update the helper too, by running the same download and install commands again, which replace it with the newest build.
Debian, Ubuntu and Fedora restart the service after the update; on Arch restart it yourself with `sudo systemctl restart linda-keyd`.
Removing the package stops the service: `sudo apt remove linda-keyd`, `sudo dnf remove linda-keyd` or `sudo pacman -R linda-keyd`.

On any other distribution or processor, openSUSE among them until its package has been tried, build linda-keyd from LNVDA's source with Meson and install it as your distribution's own packages would be.
This has been built and installed by LNVDA's tests, but not yet on another distribution.

The build needs git, Meson 1.4 or later, Ninja, pkg-config, a C++ compiler with C++20, Rust 1.89 or later with cargo, libclang, and PipeWire's development files, which are in your distribution's packages under those names or close to them. libclang is `libclang-dev` on Debian and Ubuntu, `clang-devel` on Fedora and `clang` on Arch.
Where the distribution's own Rust is older than 1.89, as Debian 13's is, [rustup](https://rustup.rs) installs a newer one for your user.

Fetch the source and go into it.

```
git clone https://github.com/shiehabalisagheer/lnvda
```

```
cd lnvda
```

Set up a build of the libraries and the helper alone, with the files that run it as a system service. The prefix is `/usr` because polkit reads the helper's action only from there.

```
meson setup build-keyd --prefix=/usr -Dprogram=false -Dkeyd_service=true
```

Build it as yourself, which fetches the Rust crates it needs the first time, and then install it without building again, so that nothing is built as root and a Rust from rustup, which root does not have, is not needed there.

```
meson compile -C build-keyd
```

```
sudo meson install -C build-keyd --no-rebuild
```

Make the helper's system user, reload polkit so it picks up the new user and action file, load the kernel's virtual keyboard module (which happens by itself from the next boot on), and start the service now and at every boot.

```
sudo systemd-sysusers
```

```
sudo systemctl try-restart polkit
```

```
sudo modprobe uinput
```

On distributions with enforcing SELinux (such as Fedora), also load the SELinux module that allows systemd to open `/dev/uinput` for the service, and if you built inside your home directory ensure the installed files have their system labels before restarting polkit:

```
sudo semodule -i /usr/share/selinux/packages/linda-keyd.cil
```

```
sudo restorecon -v /usr/share/polkit-1/actions/io.github.mudb0y.linda.keyd.policy /usr/lib/systemd/system/linda-keyd.service && sudo systemctl try-restart polkit
```

```
sudo systemctl daemon-reload
```

```
sudo systemctl enable --now linda-keyd
```

This prints `active` when it runs.

```
systemctl is-active linda-keyd
```

When you update LNVDA, update the helper too, so that LNVDA can use everything the helper offers it: `git pull` in the source folder, then `meson compile -C build-keyd` and `sudo meson install -C build-keyd --no-rebuild` again, then `sudo systemctl restart linda-keyd`.

To let in only the members of one group, as the NixOS option `allowedGroup` does, save this as `/etc/polkit-1/rules.d/50-linda-keyd.rules`, with the group's name in place of linda, and add yourself to that group.

```
polkit.addRule(function(action, subject) {
  if (action.id == "io.github.mudb0y.linda.keyd.capture" && !subject.isInGroup("linda")) {
    return polkit.Result.NO;
  }
});
```

## Wayland sessions

A Wayland desktop gives the keys to the program you are typing into and to no one else, so LNVDA takes them through linda-keyd.
The helper holds the keyboards in the kernel while LNVDA runs in the session in front, gives LNVDA each key first, and passes on through a virtual keyboard every key LNVDA does not keep.
Without it LNVDA starts, speaks and reads the screen, and says once: "LNVDA cannot take keys in this Wayland session until linda-keyd runs."
If it had no keys at first, as when linda-keyd starts after LNVDA, it says "LNVDA has the keyboard" once it takes them.
As it takes the keyboard, linda-keyd checks whether the desktop reads the keyboard it passes keys on through. GNOME and sway showed that at once in the tests, and there a start with linda-keyd running says nothing about the keyboard at all.
Where the desktop gives no such sign, LNVDA says at each start "If typing stops reaching programs, hold Backspace, Escape and Enter together.", until it has seen what you type reach a program on that desktop.

Everything below was tested in virtual machines running NixOS, by tests that type on a virtual keyboard and read what LNVDA said.
The first report from a real machine, GNOME on Arch Linux, says it works there. More reports of how it goes are very welcome.

What was tested, by desktop:

* GNOME 51: LNVDA starts and speaks; its commands with Insert and with Caps Lock as the LNVDA key; typing echo, fast and at a person's pace; the Polish layout with its AltGr letters; browse mode in Firefox, tested with H for the next heading; Polish and US English as two input sources, switched; Remote Access, with the controlling computer typing through LNVDA; LNVDA's menu and its settings dialog, each ready within about a second; the lock screen, with its prompt read and nothing of the password spoken; GNOME's Alt+Tab switcher, its run dialog, and its password prompts for administrator rights and for the keyring; copying and reading the clipboard; a switch to a text console and back.
* GNOME 49 and 50: LNVDA starts and speaks; its commands with Insert and with Caps Lock; letters echoed; the Polish layout with its AltGr letters; a switch to a text console and back. These were tested with GTK's own Wayland input method, not with IBus, which NixOS turns on by default on those releases.
* KDE Plasma 6.8: LNVDA starts and speaks; its commands with Insert and with Caps Lock; letters echoed; the Polish layout with its AltGr letters, and two layouts switched with Meta+Alt+K; browse mode in Firefox, tested with H; LNVDA's menu and its settings dialog, each ready within a second; the lock screen, with its prompt read and nothing of the password spoken; KWin's Alt+Tab, KRunner, and the title and password field of Plasma's prompt for administrator rights; copying and reading the clipboard; a switch to a text console and back.
* KDE Plasma 6.5 and 6.6: LNVDA starts and speaks; its commands with Insert and with Caps Lock; letters echoed; the Polish layout with its AltGr letters, and two layouts switched with Meta+Alt+K; a switch to a text console and back.
* sway 1.12: LNVDA starts and speaks; its commands with Insert and with Caps Lock; letters echoed; the Polish layout with its AltGr letters, and two layouts switched; LNVDA's menu and its settings dialog, each ready within a second; copying and reading the clipboard.

On every one of them, LNVDA took the keyboard back by itself after linda-keyd was killed and restarted; when LNVDA was frozen, keys reached programs from the keyboard itself after about three seconds; and the emergency chord let go of the keyboard, LNVDA said how to get it back, and that way back worked.
What was typed was in neither LNVDA's log nor the helper's journal, beyond what LNVDA's log holds of typing echo when debug logging is on, as it does in an X11 session too.
In the test rig's own headless Mutter and sway, browse mode's single letters also work in Chromium and in an Electron program; no full desktop has tested those yet.
Other Wayland desktops, such as COSMIC, Hyprland, niri, river and labwc, have not been tested at all. LNVDA tries the same way there, and takes the keyboard layout from the system's settings, as `localectl` sets them, and not from the desktop's own.

What does not work yet in a Wayland session:

* Mouse tracking, the mouse wheel commands, the Screen Curtain and Visual Highlight, and outside GNOME moving the mouse to the navigator object and the navigator object to the mouse. Each of their commands says "Not available in this Wayland session". A Screen Curtain switched on in the settings is not turned on, and LNVDA says once that the screen can be seen.
* The left and right click and the mouse button locks work through linda-keyd, whose virtual keyboard is also an absolute pointer; without it they say "Not available in this Wayland session". Through it LNVDA, and an add-on through NVDA's own mouse functions, can also put the pointer at a place on the screen, given across all the monitors in the desktop's own pixels. Where the pointer is cannot be learnt in a Wayland session, so LNVDA knows only where it last put it, and a left-handed mouse setting is not followed. These have been tested only by LNVDA's and the helper's own tests so far, not yet on a desktop.
* On GNOME, moving the mouse to the navigator object (NVDA+numpad slash, or NVDA+Shift+M on the laptop layout) and the navigator object to the mouse (NVDA+numpad star, or NVDA+Shift+N) work with LNVDA's GNOME Shell extension, which tells LNVDA where the windows and the pointer are, as no other program may learn there; the first needs linda-keyd too. Install it from the source tree with `gnome-shell-extension/install.sh`, then log out and back in, as GNOME Shell loads a new extension only at login. Without it the commands say that the extension is not installed or not enabled. It was tested with GTK 3, GTK 4 and Firefox under GNOME Shell 51; Qt programs and Chromium are not yet confirmed.
* On GNOME, a dialog of LNVDA's that is brought forward from behind another window takes one to two seconds to come up, and may first be announced as not having the keyboard, with the advice to press Alt+Tab, before GNOME gives it the keyboard.
* On GNOME, a letter typed within about a tenth of a second after Alt+Tab goes wrong. Switching to Firefox in browse mode, it reaches the page as typing instead of moving by LNVDA's single letter navigation; switching away from Firefox, it reaches the other window, and LNVDA moves in the page it left as well.
* On GNOME 49 and 50, with Polish and US English set up as two input sources and US English in use, LNVDA takes the right Alt key for Alt where GNOME keeps it as AltGr, so input help names chords with it wrongly and what is typed with it is not echoed. Polish alone, or Polish in use, is right, and GNOME 51 is right either way.
* On GNOME, the number of stars spoken while a password is typed does not match the letters typed. None of the password is spoken.
* On Plasma, the message and the failure notice of the prompt for administrator rights are not read.
* On Plasma 6.5 and 6.6, KRunner takes a second or more to open the first time after sign-in, and letters typed before it is there are lost.
* On sway, after a switch to a text console and back, the first key you type is spent giving the window the keyboard back, and LNVDA's focus stays on the desktop until then; and keys typed in the first second or so after coming back can be lost.
* On sway, the keyboards' lock lights go out when linda-keyd takes them, LNVDA can be told that Num Lock is off while it is on, and Caps Lock pressed while linda-keyd holds the keyboard turns Num Lock off.
* On sway, keyboard options set in sway's own configuration, such as `xkb_options`, are not seen by LNVDA.
* A keyboard that is also a pointing device, as some wireless keyboards with a touchpad are, is left alone by linda-keyd: its keys reach programs without LNVDA, which says so once.
* With Orca running beside LNVDA, both speak everything you type, and Orca's commands made with Insert are out of reach. On GNOME LNVDA says so once, and how to turn Orca off.
* Lock screens other than those of GNOME 51 and Plasma 6.8 have not been tested: neither those of GNOME 49 and 50 and Plasma 6.5 and 6.6, nor swaylock or any other locker on sway.
* Steam's gamescope session has not been tested, and nothing is claimed for it yet.

### The emergency chord

If typing stops reaching programs, hold Backspace, Escape and Enter together. linda-keyd lets go of every keyboard at once, and the keys go straight to programs again.
In a Wayland session LNVDA then has no keys until you give them back, and it says how: on GNOME and Plasma, press Alt+F2, type linda and press Enter, which starts LNVDA again, and needs LNVDA installed for good as below; elsewhere, run `linda --take-keyboard` in a terminal, or start LNVDA again.
In an X11 session LNVDA goes on reading keys from the X server, and LNVDA+Shift+F12 takes the keyboard back.

### Who linda-keyd lets in

linda-keyd hands the keys to one program at a time: a program of the user whose session is in front, as logind and polkit decide, and never one running in a Flatpak or Snap sandbox.
That can be any program of yours, not only LNVDA. If another program holds it, LNVDA says so: "Another program holds linda-keyd for this session, so LNVDA has no keys. If you started no other screen reader, something may be reading your keys."
The `allowedGroup` setting above narrows it to the members of one group.

### Testing a Wayland session

This is what to run and listen for when you try LNVDA on a Wayland desktop and report how it went.

In a terminal of the Wayland session, this prints what LNVDA knows of the session and exits. With `nix run` it is `nix run github:shiehabalisagheer/lnvda -- --session-report`.

```
linda --session-report
```

Listen for the line beginning "Session kind", which should say wayland, the line beginning "Desktop", which names gnome, kde, sway or another, and the last line, which should say that linda-keyd's socket is there.

Then start LNVDA. On GNOME and sway a start says nothing about the keyboard. On other desktops you may hear, within a few seconds, "If typing stops reaching programs, hold Backspace, Escape and Enter together.", until LNVDA has seen your typing reach a program there. Either way, LNVDA+T should read the window's title.
If you hear instead that LNVDA cannot take keys until linda-keyd runs, that is the sign of trouble: check the helper with `systemctl is-active linda-keyd`.

Then try what you use every day, and the things in the lists above for your desktop: LNVDA+T for the window's title, typing into a text field, LNVDA+N for the menu, H in a web page in Firefox. Try the emergency chord once too, once you know the way back for your desktop.

When you report, give the desktop and its version, what `linda --session-report` printed, what you did and what you heard, and LNVDA's log as described below.

## Using it

LNVDA's commands are NVDA's. If you know NVDA, you know LNVDA.
Wherever NVDA's documentation says the NVDA key, LNVDA says the LNVDA key: Insert to begin with, and Caps Lock as well if you choose it in the welcome dialog or in the keyboard settings.

A few to start with:

* LNVDA+N opens LNVDA's menu, with the settings under Preferences.
* LNVDA+Q quits.
* Control stops speech.
* LNVDA+1 turns input help on and off. While it is on, every key says what it does.
* LNVDA+T reads the window's title, and LNVDA+Down arrow reads on from where you are.
* In a web page, H moves by heading, K by link, F by form field and T by table, LNVDA+F7 lists them, and LNVDA+Space switches between browse mode and focus mode.
* LNVDA+F2 passes the next key straight to the program.

LNVDA has no user guide of its own yet, but the guide in its Help menu, which is NVDA's, opens in your web browser, and F1 in a dialog opens it at the control you are on. [NVDA's user guide](https://download.nvaccess.org/documentation/userGuide.html) describes the same commands: read LNVDA where it says NVDA, and skip what is about Windows.

Your settings live in `~/.config/linda`, and the log of the current run is `~/.local/state/linda/nvda.log`.

### Programs that need telling

GTK programs and Firefox are readable as they are.
Chromium, Electron and Qt programs look, as they start, for whether a screen reader is there.
The simple way is to start LNVDA before them.
The lasting way is to set two variables for your whole session, for example in `~/.profile`, and sign in again.

```
export ACCESSIBILITY_ENABLED=1
export QT_LINUX_ACCESSIBILITY_ALWAYS_ON=1
```

## Installing it for good

This puts the `lnvda` and `linda` commands in your Nix profile, so that either starts it from then on.

```
nix profile install github:shiehabalisagheer/lnvda
```

This brings it up to date later.

```
nix profile upgrade --all
```

To have LNVDA start when you sign in, give your desktop an autostart entry called `linda.desktop`.
Save the following as `~/.config/autostart/linda.desktop`, with your own user name in place of YOU.
On NixOS, with the package in your system packages, the last line is just `Exec=linda`.

```
[Desktop Entry]
Type=Application
Name=LNVDA
Exec=/home/YOU/.nix-profile/bin/linda
```

sway reads no autostart entries; there the line `exec linda` in sway's configuration does the same.

### Starting LNVDA at the GNOME login screen

Install LNVDA with Meson using `--prefix=/usr`, the standard `/usr/share` data directory, and a
system-wide Python 3.12 or newer environment. Polkit only reads the system action directory, so an install
under `/usr/local` does not provide greeter integration. LNVDA checks the installed code, interpreter,
dependencies and their paths for root ownership and group/world write permissions before enabling
the feature and before starting it in GDM.

In GNOME's desktop session, select **Start LNVDA at the GNOME login screen** in LNVDA's General
settings and authenticate as an administrator. The preference is off by default and applies to
the entire machine. The greeter uses eSpeak NG and a temporary configuration. The reader runs
while the greeter has the seat and resumes when you return to it with **Switch User**. The personal
autostart setting still controls LNVDA after sign-in.

The greeter masks all editable text, including the username in **Not listed?**. GNOME can expose a
revealed password as an ordinary editable field. The same mask covers that case without relying on
the field's name, language or prior focus. GNOME handles keyboard navigation directly and LNVDA
automatically restarts if the reader crashes.

### Starting LNVDA at a LightDM login screen

On machines whose display manager is LightDM (Xubuntu, Ubuntu MATE, Linux Mint and others), the same
install puts `/usr/share/lightdm/lightdm.conf.d/60-lnvda.conf` in place, which runs every greeter
through `/usr/lib/linda-gdm/linda-lightdm-greeter`. The wrapper always starts the greeter, through the
distribution's own wrapper where there is one, and starts LNVDA beside it only once **Start LNVDA at
the login screen** is selected in the General settings. LNVDA then runs on X11 in secure mode, with
eSpeak NG and a temporary configuration, reads keys from the X display, speaks each character typed
into a password field as a star, and ends with the greeter.

### Starting LNVDA at an SDDM login screen

SDDM (Kubuntu and other Plasma systems) starts its greeter itself, so the same install puts a user
service, `/usr/lib/systemd/user/linda-sddm.service`, in place for SDDM's own `sddm` user. Its login
session starts that user's service manager, and with **Start LNVDA at the login screen** selected the
service watches for the greeter and starts LNVDA beside it, in the greeter's X display, as for
LightDM. LNVDA leaves when the greeter does, and starts again beside the next one.

When SDDM runs its greeter on Wayland (`DisplayServer=wayland`, the default on Plasma 6), LNVDA starts
beside it in the same way and works as at GNOME's login screen: the compositor handles the keyboard,
so LNVDA's own commands are not available there, and LNVDA reads the focus and masks every editable
field, speaking each typed character as a star. Qt on Wayland only exposes the greeter to a screen
reader if its accessibility status says one is running as the greeter starts, so LNVDA turns that
status on for SDDM's own user. A greeter that was already running when the option was first turned
on can stay silent until the next restart.

## When something goes wrong

* LNVDA went quiet or stopped answering: start it again. The new copy replaces the old one within a few seconds.
* LNVDA will not start since you changed a setting or added an add-on: start it on a fresh settings folder with `lnvda -c ~/lnvda-fresh-settings`, or without add-ons with `lnvda --disable-addons`. With `nix run`, options go after two dashes, as in `nix run github:shiehabalisagheer/lnvda -- --disable-addons`.
* There is no speech at all: check PipeWire as above, then try `lnvda say "Hello"`, which prints one line saying what it did or what failed. With `nix run` that is `nix run github:shiehabalisagheer/lnvda -- say "Hello"`.
* A program is not read: restart that program while LNVDA runs, or set the variables above.
* The screen reader's keys do nothing: run `lnvda --session-report`, which says what kind of session LNVDA finds and whether linda-keyd is there. In a Wayland session, check that linda-keyd runs with `systemctl is-active linda-keyd`.
* Typing stopped reaching programs: hold Backspace, Escape and Enter together, as under "The emergency chord".

When you report a problem, say which distribution and desktop you use and attach `~/.local/state/linda/nvda.log`.

**Read a log before you share it.** At the default logging level it holds neither what you typed nor what LNVDA said. With the level set to "input/output" or "debug", in the General settings or with `--debug-logging`, it records everything LNVDA speaks, as NVDA does on Windows: each character you type, because typing echo is speech, and everything LNVDA reads to you. Passwords typed into password fields are spoken as "star" and are not in it.

## Building and working on it

[How LNVDA is put together](docs/architecture.md) shows its parts, the path from a program to the speakers, and the SDDM login screen, in diagrams with the same facts in words.

`nix build` builds the package. `nix develop` provides the development dependencies. You can also
use your distribution's development tools and Python 3.12 or newer. Activate a virtual environment
before `meson setup` so Meson selects its interpreter, or name one with `-Dpython=PATH`; the installed
`linda` command runs the same interpreter. `nix develop .#python314` and `nix develop .#python315` are the dev shells on Python 3.14 and 3.15. For testing with uv, include the `linux-tests`
and `unit-tests` dependency groups.

After configuring a build directory, these commands build LNVDA, launch it, and run the named test groups.

```sh
meson compile -C build
LINDA_AUDIO_SINK=pipewire meson devenv -C build linda
meson test -C build --suite linux-unit --suite linux-rig --suite linux-audio
```

The `linux-desktop` suite holds the desktop tests that GitHub runs with every change, a few minutes'
worth chosen from `tests/linux`.

The build puts the runnable application and its generated data under `build/dev`. The rig runs
tests in a sandbox with its own display, session bus, accessibility bus and sound server. To run
pytest directly with the same build paths, run the following command from the checkout.

```sh
LINDA_RIG_WM=marco meson devenv -C build --workdir "$PWD" \
  tests/linux/rig python3 -m pytest tests/linux
```

Some integration tests need additional tools or a host that supports nested sandboxes. linda-keyd's
tests that take real keyboards run in the flake's virtual machines.

The package itself is built by a Meson build, which a distribution can use too.
`meson setup`, `meson compile` and `meson install` install the `linda` command and `lnvda` beside it, NVDA's Python tree under `share/linda`, the three native libraries under `lib/linda` and linda-keyd under `libexec/linda`, a desktop entry, the software centre's metadata, manual pages and the licence.
With the option `keyd_service` it also installs what runs linda-keyd as a system service: its systemd unit, its system user, the loading of the uinput module and its polkit action.
The build needs Python 3.12 or newer with the modules LNVDA imports, cargo, a C++ compiler, PipeWire, AT-SPI, ICU and liblouis with its Python bindings, and the Unicode CLDR's annotations, as Debian's unicode-cldr-core, Fedora's cldr-emoji-annotation or Arch's unicode-cldr installs them.
LNVDA's tests are run on Python 3.13 and 3.14, and in part on 3.15, where PyQt6 does not build yet; the Ubuntu 24.04 package is checked on its Python 3.12.
It generates NVDA's CLDR symbol dictionaries from the annotations, or, with the option `cldr_data` naming a copy of NV Access's nvda-cldr data, copies the ones NVDA ships.
Without other options it speaks with the distribution's own eSpeak NG, which has not been tested yet; the flake uses the eSpeak NG that NVDA pins.
`meson setup` names each module the interpreter lacks, and warns, without stopping, of those LNVDA can do without, naming what is lost: BRLTTY's Python bindings (`brlapi`), `fast_diff_match_patch`, `fuzzysearch`, `bleak` and `pywayland`.
MathCAT, the math reader NVDA uses, is built from its crate with LNVDA's other Rust code, behind a C interface that `source/libmathcat_py.py` loads in place of MathCATForPython's module, so math is read on any Python version; Meson installs its speech and braille rules from the crate.
With liblouis older than 3.35.0, braille cannot read a table's language and takes the interface language for it; `meson setup` warns of that.
wxPython must be 4.3.2 or newer, the first whose lists GTK can read, and no distribution ships it yet.
A package can install it into a directory of its own and name that directory with the option `private_modules`; LNVDA puts it ahead of the interpreter's own modules, and `meson setup` checks the wxPython there.
A release tarball made with `meson dist` carries the documentation already built, so that a build from it needs neither lxml nor the Markdown extensions the documentation is built with; the option `prebuilt_docs` names such documentation elsewhere.
`meson.options` lists every option.
The Ubuntu package under "Installing LNVDA on Ubuntu as a package" is the one distribution package so far.

The Linux platform layer lives in `source/linuxPlatform`, and `engine` holds the native components.

## Licence and credit

LNVDA is free software under the GNU General Public License, version 2 or later, as NVDA is. [copying.txt](./copying.txt) has the full terms, including NVDA's own exceptions.

Nearly all of LNVDA is NVDA. The credit for it belongs to NV Access and to the hundreds of people in [contributors.txt](./contributors.txt), and the credit for bringing NVDA to Linux belongs to [Linda](https://github.com/getlinda/linda) and its contributors.
NVDA is a registered trademark of NV Access Limited.

LNVDA's Resource Monitor commands (`LNVDA+Shift+E`) follow the design of the [Resource Monitor add-on for NVDA](https://github.com/kefaslungu/resourceMonitor) by Alex Hall, Joseph Lee, Kefas Lungu, Beqa Gozalishvili, Tuukka Ojala, Ethin Probst, Kevin Derome, Wencong, Jonathan Rodriguez and other NVDA contributors, which is also under the GPL.
