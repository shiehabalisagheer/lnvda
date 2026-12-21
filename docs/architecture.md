# How LNVDA is put together

LNVDA is NVDA's own Python code, with its Windows layer replaced by `source/linuxPlatform/` and a few
native helpers. This page shows the three parts people ask about most, as they work on Linux, not as
they work in NVDA on Windows. Each diagram is followed by the same facts in words.

The module and file names are those in the source tree, so that each box can be found.

## The parts and how they connect

```mermaid
flowchart LR
    subgraph apps["Programs on the desktop"]
        gtk["GTK, Qt and LibreOffice programs"]
        web["Firefox, Chromium and Electron"]
        wineApps["Windows programs under Wine"]
    end

    atspiBus(["AT-SPI accessibility bus"])
    gtk --> atspiBus
    web --> atspiBus

    subgraph lnvda["LNVDA's process (Python)"]
        atspi["linuxPlatform/atspi<br/>client and event handler"]
        objects["NVDAObjects/AtSpi<br/>objects, roles and states"]
        core["NVDA core<br/>events, app modules, scripts, browse mode"]
        vbuf["vbufEngine and vbufUpdates<br/>web document renderer (Rust)"]
        keys["linuxPlatform/keys<br/>key sources and routing"]
        input["inputCore<br/>gestures and commands"]
        speech["speech and synthesizer drivers"]
        audio["nvwave, wasapi replacement<br/>and audioOutput sinks"]
        braille["braille and display drivers"]
        gui["wxPython (GTK) menus and dialogs"]
        wineBridge["linuxPlatform/wine<br/>bridge server"]
    end

    atspiBus --> atspi --> objects --> core
    web -. "document tree" .-> vbuf --> core

    xserver(["X server"])
    keyd["linda-keyd<br/>system service (Rust)"]
    kernel(["Keyboards in the kernel"])
    kernel --> keyd
    xserver --> keys
    keyd --> keys
    keys --> input --> core

    core --> speech --> audio
    audio --> pipewire(["PipeWire, PulseAudio or ALSA"])
    core --> braille
    braille --> brltty(["BRLTTY through BrlAPI,<br/>or a display over USB, serial or Bluetooth"])
    core --> gui

    wineApps --> peBridge["PE bridge DLLs inside Wine"]
    peBridge -- "TCP on 127.0.0.1" --> wineBridge --> core

    shellExt["GNOME Shell extension"]
    shellExt -- "window and pointer positions<br/>on the session bus" --> core
```

Programs that support accessibility describe their windows and controls on the AT-SPI accessibility
bus. LNVDA's AT-SPI client (`source/linuxPlatform/atspi`) reads that bus and turns its events into
NVDA's events, and `NVDAObjects/AtSpi` turns each accessible into an NVDA object with NVDA's roles and
states. From there NVDA's own core takes over: events, app modules, scripts and browse mode work as
on Windows.

Web documents in browse mode are read by the virtual buffer engine, a Rust library in
`engine/crates/vbufengine` loaded into LNVDA's process. It walks the page over a direct connection to
the browser and keeps NVDA's buffer up to date as the page changes.

Keys come from the X server in an X11 session. In a Wayland session, and beside the X server where it
is installed, they come from linda-keyd, a small Rust system service (`engine/crates/keyd`) that takes
the keyboards in the kernel and passes on the keys LNVDA does not use. `source/linuxPlatform/keys`
decides which source a key comes from, and NVDA's `inputCore` turns it into a command.

Speech goes from NVDA's synthesizer drivers to the audio player and out through the sound server,
which the next diagram shows. Braille goes to BRLTTY through BrlAPI, or to one of NVDA's own display
drivers. The menus and dialogs are NVDA's wxPython code, drawn with GTK.

Windows programs under Wine are read through a bridge: DLLs inside Wine report what the program shows,
over a TCP connection that only this computer can reach, to `source/linuxPlatform/wine`. On GNOME under Wayland, a GNOME Shell extension
(`gnome-shell-extension`) tells LNVDA where windows and the mouse pointer are, which no other program
there can know.

## From a program to the speakers

```mermaid
flowchart TD
    event["An event or a command<br/>in NVDA's core"] --> speak["speech.speak"]
    speak --> espeak["eSpeak NG driver<br/>libespeak-ng, in LNVDA's process"]
    speak --> other["Windows engines through Wine,<br/>such as Vocalizer Expressive"]
    speak --> speechd["Speech Dispatcher driver<br/>talks SSIP to the user's daemon"]
    speechd --> speechdDaemon(["speech-dispatcher daemon<br/>plays its own sound"])

    espeak --> nvwave["nvwave.WavePlayer"]
    other --> nvwave
    nvwave --> wasapi["source/wasapi.py<br/>the player nvwave drives:<br/>blocking feeds, stop, pause,<br/>channel gains for sound split"]
    wasapi --> choose{"audioOutput<br/>chooses a sink"}
    choose -- "the installed package" --> pw["pipewireSink<br/>libpwsink (Rust): a ring buffer<br/>drained on PipeWire's own thread"]
    choose -- "PipeWire links nothing" --> pulse["pulseSink<br/>libpulse"]
    choose -- "no sound server" --> alsa["alsaSink<br/>libasound"]
    pw --> server(["Sound server"])
    pulse --> server
    alsa --> device(["Sound card"])
    speechdDaemon --> server
    server --> device

    subgraph others["Other programs' sound"]
        ducking["audioDucking<br/>modes and timing"]
        split["audio/soundSplit<br/>which side is whose"]
        streams["linuxPlatform/streamDucking<br/>a thread of its own"]
    end
    ducking --> streams
    split -- "LNVDA's own side" --> wasapi
    split -- "the other programs' side" --> ducking
    streams -- "libpulse: volume and<br/>channel volumes of each stream" --> server
```

NVDA's core asks for speech with `speech.speak`, and the chosen synthesizer driver makes the sound.
eSpeak NG runs inside LNVDA's process through libespeak-ng. Windows speech engines, such as
Vocalizer Expressive, run under Wine when that setting is on. Both hand their audio to
`nvwave.WavePlayer`. The Speech Dispatcher driver is different: it sends text to the user's own
speech-dispatcher daemon, which plays the sound itself.

NVDA's player on Windows is a WASAPI library. On Linux `source/wasapi.py` takes its place, with the
same functions, and plays to a sink from `source/linuxPlatform/audioOutput`. The installed package
plays through the PipeWire sink, a Rust library (`engine/crates/pwsink`) whose sound is copied out on PipeWire's own
thread, so stopping speech takes effect at once. Where PipeWire links nothing, LNVDA plays through
PulseAudio, and with no sound server at all, straight to ALSA.

Linux has no service that lowers other programs for a screen reader, so LNVDA does it.
`audioDucking` keeps NVDA's modes and timing, and `linuxPlatform/streamDucking`, on a thread of its
own, sets the volume of every other program's stream through libpulse, which reaches PulseAudio and
PipeWire's Pulse server alike. Sound split uses both ends: `audio/soundSplit` gives LNVDA's own
sound its channel volumes in `wasapi.py`, which plays mono speech as stereo while the split is on,
and gives the other programs theirs through `streamDucking`.

## At the SDDM login screen

```mermaid
sequenceDiagram
    participant Admin as The computer's owner
    participant Settings as LNVDA's General settings
    participant Flag as /etc/linda-gdm-enabled
    participant SDDM
    participant Systemd as systemd, for the sddm user
    participant Supervisor as sddmSupervisor
    participant Reader as LNVDA reader (secure mode)
    participant Greeter as sddm-greeter

    Admin->>Settings: Ticks "Start NVDA at the login screen"
    Settings->>Flag: Creates it through pkexec
    SDDM->>Greeter: Starts the login screen as the sddm user
    SDDM->>Systemd: The greeter's login session starts the user's services
    Systemd->>Supervisor: linda-sddm.service runs launch.py --sddm,<br/>only if the flag exists
    Supervisor->>Supervisor: Finds the sddm-greeter process<br/>and reads its display and session
    Supervisor->>Reader: Starts launch.py --sddm-reader,<br/>which runs linda.py --sddm-greeter
    Note over Reader: --secure --minimal --disable-addons,<br/>a temporary configuration, no log file
    Greeter-->>Reader: The login screen's controls, over AT-SPI
    Note over Reader,Greeter: On X11, keys come from the greeter's X display.<br/>On Wayland the compositor keeps them, so the reader<br/>follows the focus over AT-SPI and masks every field.
    Supervisor->>Supervisor: Restarts the reader if it stops,<br/>stops it when the greeter goes or the flag is removed
```

The login screen reader is off until someone with administrator rights ticks "Start NVDA at the
login screen" in LNVDA's General settings. That creates `/etc/linda-gdm-enabled` through pkexec, and
the same file turns it on for GDM and LightDM.

SDDM starts its login screen, `sddm-greeter`, as its own user, `sddm`, with no wrapper a
distribution could use. The login session that SDDM opens for the greeter starts that user's
services, and among them `linda-sddm.service` (`linux/sddm/linda-sddm.service`), which runs only
when the flag file exists. It starts `launch.py --sddm`, which checks the installed files and starts
the supervisor, `source/linuxPlatform/sddmSupervisor.py`.

The supervisor finds the greeter's process, takes its display and session from it, and starts the
reader beside it: `launch.py --sddm-reader`, which runs `linda.py --sddm-greeter`. The reader runs in
NVDA's secure mode, with a temporary configuration, no add-ons and no log file, so that nothing typed
at the login screen is kept. The supervisor restarts it if it stops, and stops it when the greeter
goes or the flag file is removed.

In an X11 session the reader takes its keys from the greeter's X display. On Wayland the compositor
keeps every key for the greeter, so the reader follows the focus and the text over AT-SPI alone, and
treats every text field as a password field, since nothing says reliably which one is.
