# Mac app build

Scripts that build Wavescribe as a Mac app for Apple Silicon, macOS 15.2 or later (tested on
macOS 27.0.1). The oldest macOS is `MACOS_MIN` in `pins.sh`: the build installs the packages'
wheels for it, builds the rest for it, and the image check fails on any program or library that
asks for a newer one. On an older macOS, macOS itself refuses to open the app. Output goes to
`macos/build/` (ignored by git); set `BUILD_DIR` to put it elsewhere.

Building downloads seven archives, each pinned to one release and its SHA-256, and refuses a
file whose checksum differs: two builds of one CPython release from python-build-standalone and
the release sources of FFmpeg, libopus, librtlsdr and libusb, pinned in [`pins.sh`](pins.sh),
and python-soxr's source, pinned in `uv.lock`. Apart from them, only the Python packages in
`uv.lock` are fetched, with their hashes, or taken from uv's cache alone when `UV_OFFLINE=1` is
set. FFmpeg and the receiver tools are never taken prebuilt.

A release is built from a clean checkout with one command, which runs the five builds below
in order and then gathers what the release carries ([Release](#release)):

```sh
macos/scripts/build-release.sh
```

## Python

```sh
macos/scripts/build-python.sh
```

Puts CPython 3.12 from [python-build-standalone](https://github.com/astral-sh/python-build-standalone)
in `build/python`, with Wavescribe and the package versions in `uv.lock` installed straight into
it, without a virtual environment. Needs [uv](https://docs.astral.sh/uv/) and `zstd`.
`UV_OFFLINE=1` installs only from uv's cache.

- **The folder can be moved.** Nothing in it names the build folder. The console scripts are
  replaced by `bin/wavescribe`, which runs the interpreter beside it. The app leaves that one out:
  its only command is `Contents/Resources/bin/wavescribe`, with the app's environment.
- **Nothing is written inside it at runtime.** Bytecode is compiled at build time, so Python runs
  with `PYTHONDONTWRITEBYTECODE=1`, and numba's cache goes where `NUMBA_CACHE_DIR` points.
- **Left out** (`scripts/slim-python.py`, the one place the Python is trimmed, which logs each
  rule and what it saved): pip, Tk, the C headers and the packages' test suites; soundfile,
  which bundles libsndfile (LGPL) and which transformers and librosa use only when it is
  installed; and `scipy.odr` with the GCC runtime libraries (GPL with the GCC runtime exception,
  and LGPL) that only it loads. The build fails if a remaining library still links one of them.
- **Also left out, as Wavescribe never runs it:** packages other packages require only for their own command lines or for
  parts Wavescribe doesn't use (scikit-learn, typer, rich, click, pydantic, requests,
  sounddevice), each model's PyTorch code in transformers, onnxruntime's tools and C API
  library, LiteRT's CompiledModel runtime and compiler, MLX's headers and distributed backend,
  mlx-audio's speech synthesis, `libpython3.12.dylib`, type stubs, C and Cython sources, and
  Babel's CLDR data beyond the display names Wavescribe reads. Every Mach-O file is then arm64
  only, with its local symbols stripped, and signed again; the build checks that Python still
  starts and loads its native modules.
- **python-soxr** (LGPL-2.1-or-later, with libsoxr inside) is kept: transformers imports it when
  Whisper loads. Its sdist, pinned by `uv.lock`, goes to `build/sources/python`. It is an ordinary
  package folder, `lib/python3.12/site-packages/soxr`, which can be replaced with your own build
  ([Replacing the LGPL and GPL parts](#replacing-the-lgpl-and-gpl-parts)).
- **Checked:** no installed wheel needs a newer macOS than `MACOS_MIN` in `pins.sh`. MLX's wheels
  are built per macOS version.
- **Licence texts** of CPython and the libraries built into it come from the full archive of the
  same release and go to `build/licenses/python`.
- **Size:** about 585 MB on disk. The largest parts are MLX (160 MB, most of it its Metal
  shader library), llvmlite and numba (125 MB, which librosa uses), scipy (60 MB),
  transformers (46 MB) and onnxruntime (25 MB).

## ffmpeg

```sh
macos/scripts/build-ffmpeg.sh
```

Builds `build/ffmpeg/bin/ffmpeg` and `ffprobe` from FFmpeg's release source, with libopus from
Xiph's release source linked in. Needs Xcode's command-line tools and pkg-config (`brew install
pkgconf`).

- **Licence:** LGPL-2.1-or-later. The configuration has no `--enable-gpl` and no
  `--enable-nonfree`, and the script fails if `ffmpeg -L` says otherwise.
- **What it contains:**
  - protocols: file, pipe, HTTP, HTTPS, TCP, TLS through macOS's Secure Transport, and the crypto
    protocol for encrypted HLS;
  - demuxers: MP3, AAC, Ogg, FLAC, WAV, HLS, MPEG-TS, MP4, Matroska/WebM and raw PCM;
  - decoders: MP3, MP2, AAC (including HE-AAC and HE-AACv2), Vorbis, Opus, FLAC and PCM;
  - encoders: PCM and libopus; muxers: raw PCM and Ogg; the resampler.
- **Certificates are checked** against macOS's trust settings: this FFmpeg verifies them unless
  told not to (`tls_verify` defaults to on), and Wavescribe turns it off only for a station
  whose invalid certificate you allowed (`accept_invalid_certificate = true`). Any other stream
  whose certificate macOS doesn't trust doesn't open.
- **Links only macOS's own libraries,** and nothing in the binaries names a folder of the build
  machine.
- **Kept for the licence:** FFmpeg's licence texts, libopus's and the exact configuration go to
  `build/licenses/ffmpeg`. The source archives the binaries were built from, with this script and
  `pins.sh`, go to `build/sources/ffmpeg`. Your own build can replace them in the app
  ([Replacing the LGPL and GPL parts](#replacing-the-lgpl-and-gpl-parts)).

## Receiver tools

```sh
macos/scripts/build-rtlsdr.sh
```

Builds `build/rtlsdr`: `rtl_sdr`, `rtl_power` and `rtl_test`, the programs the server runs for
an RTL-SDR receiver (stations and listening, scans, the list of receivers), from the source of
[librtlsdr](https://github.com/steve-m/librtlsdr)'s release, with
[libusb](https://libusb.info)'s release beside them. Needs Xcode's command-line tools.

- **Licence:** the programs and librtlsdr are GPL-2.0-or-later, libusb LGPL-2.1-or-later. They
  are separate programs that the server starts, as it would find them on any system; nothing
  of Wavescribe links them. `librtlsdr.0.dylib` and `libusb-1.0.0.dylib` sit beside the
  programs and only they load them (`@executable_path`).
- **Built** as librtlsdr's own CMake build does on macOS, with clang alone: the library from
  `librtlsdr.c` and the tuner drivers, each program from its source and the convenience
  functions. The script fails if a file links anything but macOS's libraries and these two, or
  names a folder of the build machine, or if a program doesn't start.
- **Kept for the licence:** both licence texts go to `build/licenses/rtlsdr`; the source
  archives, with this script and `pins.sh`, to `build/sources/rtlsdr`. Your own build can
  replace them in the app ([Replacing the LGPL and GPL parts](#replacing-the-lgpl-and-gpl-parts)).

## Third-party notices

`build-app.sh` runs `notices.py` with the app's own Python after both builds. It writes
`build/licenses/THIRD-PARTY-NOTICES.txt`: every part with its version and licence, then the
licence texts as shipped. Its first paragraph names the exact source archives of the LGPL parts
and where they are: attached to the release of the tag the checkout is at, or, for a build
that isn't from a tag, in `build/sources`. For the Python
packages that is each package's metadata and the licence files at the top of its package folder;
the four packages whose wheels carry no licence text get theirs from `macos/licenses/`, taken from
the project's own source at the bundled version (`SOURCE` names the file), and the script fails
if the version differs. For CPython it is the texts of the libraries linked into the extension
modules the build keeps, as python-build-standalone records them; for FFmpeg it is its licence
texts, libopus's and the configuration. The script fails if any package has no licence text.

The licence of every package in `uv.lock`, and whether it loads into Wavescribe's process, is in
[docs/PYTHON_PACKAGES.md](../docs/PYTHON_PACKAGES.md).

## The app

```sh
macos/scripts/build-app.sh
```

Builds the shell (Swift, [`Shell/`](Shell)) and puts `build/Wavescribe.app` together from it, the
Python, ffmpeg and the third-party notices. Every library and program in it is signed ad hoc,
then the app. Needs Xcode. The shell's decisions that need no window are in
`Shell/Sources/ShellLogic`, and `swift test` in `Shell/` tests them. Among them are the menu-bar
item, its mark and its menu in each state of the server (`StatusItem`), and the main menu
(`MainMenu`): the app only draws them. So are when the microphone's question is asked
(`MicrophoneQuestion`), the text size steps, a download's name, the
Applications check and the details copied for a report. The Swift follows `Shell/.swift-format`
(lines of 100 at most), which CI checks with `swift format lint --strict` from Xcode 27.1, the
Xcode it was formatted with, on GitHub's `xcode-27` runner; a runner without that Xcode skips
the check with a warning, and the nightly run fails it.

- **The shell** is a menu-bar item and one window with the page in a web view. It runs
  `wavescribe serve` through the app's own command (below) with `--port auto` (from the last port
  it had), `--ready-file` and `--parent-pid`, and shows the page once the ready file is there and
  `/api/hello` answers. The menu shows what the server is doing (no stations yet, how many
  stations listen, paused, loading models, a problem), the model downloads (how far along
  beside the mark too; one that stopped, with why in its tooltip and a way to continue it in
  the page) and the last alert, and has Pause/Resume, reading along on other devices, the data
  folder, the logs, the command-line tool's path and the licences.
  The window reopens at the place it was left: Read, Radio, Radio's My setup, Internet, Help or
  one of Settings' pages (`LastPlace` in the app's defaults, the place's name rather than its
  address). An alert, a search, a question or chosen columns reopen Read, at now; Look around,
  Caught or a frequency reopen Radio. Closing the window leaves it
  running in the menu bar; Quit stops it. The first time the window is closed while a station
  listens or a model downloads, a sheet on the window says so, once (`ExplainedClose` in the
  app's defaults).
- **The main menu** is a Mac app's, each item a shortcut to something the app or the page does
  elsewhere too; one that can't act now is dimmed (those that open the page, while it isn't
  answering):
  - *Wavescribe:* About, Settings… (⌘,: the page's Settings), Services, Hide, Hide Others,
    Show All, Quit.
  - *File:* Add a Station from the Internet… (⌘N) and from the Radio… (⇧⌘N), the page's two
    ways to add one; Close Window (⌘W).
  - *Edit:* Undo, Redo, Cut, Copy, Paste, Paste and Match Style, Delete, Select All; Find…
    (⌘F: Read, with the page's search box focused, `#/find`).
  - *View:* Read (⌘1), Radio (⌘2), Internet (⌘3); Make Text Bigger (⌘+ or ⌘=), Make Text
    Smaller (⌘−), Actual Size (⌘0), the page's zoom, kept for the next launch (`PageZoom` in the
    app's defaults); Reload the Window (⌘R); Enter Full Screen (⌃⌘F).
  - *Radio:* My Setup, Add a Receiver… (My setup with adding one open, `#/radio/setup/add`),
    Look Around, Caught; Stop Sound (⌘.: the page's `window.wavescribe.stopSound()`, what its
    Now playing bar's Stop does).
  - *Window:* Minimize, Zoom, Wavescribe (the window, which it also reopens once closed), Bring
    All to Front.
  - *Help:* Wavescribe Help (⌘?: the page's Help at the app's own guide); Getting Started,
    Hardware, Radio and Troubleshooting there; Show Logs; Copy Details for a Report
    (the app's version and build, macOS's version, the Mac's model, chip and memory, and nothing
    else); Licences.
- **Right-click in the window** shows what macOS gives for text, selected or in a field (Copy,
  Look Up, Translate, Share, Cut, Paste, spelling), without what would treat the window as a
  browser (Reload, Back, Forward, opening or downloading a link, an image or media, Copy Link,
  Search with…); elsewhere, no menu. Where the page shows its own menu, that one.
- **What the page may ask the app:** `window.webkit.messageHandlers.wavescribe.postMessage`
  with `{action: "quit"}` quits it as ⌘Q does. It is heard only from the main frame of the app's
  own page; other actions are ignored. A browser tab has no such handler, so the page offers it
  only in the app. A link with `download` (a blob too) saves to Downloads under its file name
  alone (never into another folder), numbered when the name is taken, and Finder shows the file.
- **The `wavescribe` command:** `Contents/Resources/bin/wavescribe`, whose full path *Copy
  Command-Line Tool Path* in the menu copies. It runs the app's Wavescribe with the app's home,
  the model cache, Xet's and numba's caches and the Helpers on `PATH`, as the app runs its
  server, and writes nothing inside the app; with `--home`, the model cache is that home's
  `models/hf`. `search`, `alerts`, `doctor` and the other commands work on what
  the app has heard. `follow`, `digest`, `mcp`, `recent`, `pause`, `resume` and `stations`
  find the app's running server by themselves, from its home; `token` still talks to
  `http://localhost:8765` unless given `--url`. The address the server answers at is `url` in
  `~/Library/Application Support/Wavescribe/data/serve.json`, and `GET /api/hello` there says
  how things stand. An assistant on the Mac needs only the command's path: for an MCP
  client, the command is that path and the arguments are `mcp` (with `--allow-control` to let it
  change things). To type `wavescribe` in Terminal, link it into a folder on your `PATH`, for
  instance `sudo ln -s /Applications/Wavescribe.app/Contents/Resources/bin/wavescribe
  /usr/local/bin/` (`sudo mkdir -p /usr/local/bin` first on a Mac without it).
  While the app runs, `wavescribe serve` and `listen` on the same home are refused (exit 3), so
  there is never a second server on it.
- **The background service:** don't install `wavescribe service` on the app's home. The app
  runs the server itself while it is open; the service's `serve` would be refused while the app
  runs, and launchd would start it again every 30 seconds.
- **Reading along on other devices:** *Let Devices on This Wi-Fi Read Along* in the menu starts
  the server again with `--lan`, on the same port, and remembers the choice (`ReadAlong` in the
  app's defaults). The menu then shows the address to type on a phone on the same Wi-Fi,
  `http://<this Mac's local name>.local:<port>` (click to copy), and a code to scan. Other
  devices can read the page and can't change anything. With the macOS firewall on (it is off
  on a new Mac), macOS asks once whether to accept incoming connections; refused, other devices
  can't connect.
- **Sound:** the page's live audio plays in the window without a click first.
- **Title bar:** the page's own colour, its theme-color, which follows a theme the reader picked
  on the page (the page's body colour until the page has loaded), with the title dark or light
  to match.
- **Icons,** from [`icon/`](icon):
  - The app icon is a classic `.icns` on the macOS icon grid. It is rendered at build time from
    `AppIcon.svg`, with the two-ring small cuts for 32 px (`AppIcon-32.svg`) and 16 px
    (`AppIcon-16.svg`).
  - The menu-bar item is `MenuBarTemplate.svg`, a template image. It changes to
    `MenuBarTemplate-alert.svg` while an alert hasn't been seen (until the menu is opened), and to
    `MenuBarTemplate-paused.svg` while listening is paused. The system dims it while Wavescribe is
    starting, stopped or has a problem.
  - `scripts/check-icons.py` fails the build if the app icon lacks a size or isn't the mark, or if
    a menu-bar image isn't a black-only template of 24×18 points.
- **The server is kept running.** Exit codes 0, 130 and 143 are a clean stop; 2 (the settings)
  and 4 (a fixed port taken) are shown and not restarted, and so is 5 (the data was written by a
  newer Wavescribe, which this one can't read), with the server's own sentence alone, which
  names that version; 3 means another Wavescribe serves the same home, which the app then uses.
  126 and 127 come from the app's command when the Python it runs is missing or can't be run:
  the app says it is damaged, to be installed again, and doesn't restart it. Anything else is
  restarted after 2 s, then 4, 8 and up to 60 s. A server that isn't ready two minutes after
  it started and has stopped working (less than a twentieth of a core and under a megabyte
  written in the last 15 s; it waits half an hour at most, the time asleep left out),
  or stops answering `/api/hello` (asked every 3 s; ten missed in a row, about a minute), is
  stopped and restarted the same way: its 0, 130 or 143 then counts as a crash, not a clean
  stop. A first start after an upgrade keeps working while it copies and updates a large data
  folder, so it is waited for. Quit asks the server to stop (`POST /api/v1/stop`), with SIGTERM
  when it doesn't answer and SIGKILL if it still runs 15 s later, and so does a restart; one
  that isn't ready or stopped answering gets SIGTERM, then SIGKILL. SIGTERM to the app quits it
  the same way. If the app is killed, the server stops by itself
  (`--parent-pid`).
- **A Wavescribe already serving the same home** (started in a terminal) is used instead of
  starting another, and the app starts its own once that one is gone (three missed
  `/api/hello` in a row).
- **Sleep:** while stations are being listened to and not paused, or models download, the Mac
  doesn't sleep when idle. Closing the lid still puts it to sleep.
- **Applications:** opened from anywhere else (the disk image, Downloads), it asks to be moved.
- **Where things are:** settings, history and models in
  `~/Library/Application Support/Wavescribe` (`WAVESCRIBE_HOME` overrides it); the models in its
  `models/hf`, not in `~/.cache/huggingface` as for a clone (`HF_HUB_CACHE` overrides it);
  numba's cache, and what a download through Xet keeps besides the models (its `xet` folder:
  chunk cache and logs; `HF_XET_CACHE` overrides it), in `~/Library/Caches/Wavescribe`. The
  shell logs to `data/logs/shell.log` in the home, and the server's own output goes to
  `data/logs/server-output.log`. Each stays under about 5 MB (checked every minute), with one
  older file kept as `.1`.
- **The server's environment** is the `wavescribe` command's (`Shell/wavescribe`), the one place
  it is set: `Contents/Helpers` (ffmpeg, ffprobe and the receiver tools) first on `PATH`, then
  Homebrew's folders and the system's, `HF_HUB_CACHE` in the home, `HF_XET_CACHE` and numba's
  cache in the caches, and onnxruntime's and huggingface_hub's telemetry off. The app adds only
  `WAVESCRIBE_APP=1` (the app started it).
- **Notifications:** the app shows the server's notifications itself while macOS allows it,
  with the app's name and icon; a click opens the alert in the window. It takes them over on the
  server's event stream (`notify`, docs/FEED.md) and tells the server which it showed; one it
  can't show, or doesn't answer for within 10 s, the server shows itself, with Script Editor's
  name. macOS is asked once, the first time a server answers: the app's own, or one already
  serving the same home that the app uses. Refused, the app tells the server
  (`X-Wavescribe-Notify: refused` on its event stream), which then shows none either; the menu
  has a line that opens System Settings to turn them on, and the app takes them over once they
  are on (checked when it comes to the front or its menu opens).
  The alert sounds the server names (`valve-high`, `valve-critical`, `wood-high`,
  `wood-critical`) are its CAF files, which the build copies from the wheel into the app's
  resources; "system", or a name the app doesn't carry, plays the system's notification sound.
- **Its own guide:** [`MAC_APP.md`](MAC_APP.md), for a person using the app, goes into the
  bundled package's `wavescribe/docs/`, beside the user guides the page serves. Its links to
  them lose the `../docs/` they need here, and the build fails if one names a guide the package
  lacks or a section that guide doesn't have.
- **Not in this version:** opening at login, updates.
- **Permissions macOS may ask for:**
  - *Local Network* (macOS 15 and later), the first time Wavescribe connects to another device
    on the network: a webhook to a machine at home, a station that follows another Wavescribe,
    a Meshtastic node over Wi-Fi. Refused, those connections fail; internet streams, receivers
    and the page on this Mac don't need it. It can be changed in System Settings, Privacy &
    Security, Local Network.
  - *Accessories* (Apple-silicon laptops): the first time a receiver is plugged in, whether it
    may connect. Refused, Wavescribe doesn't see it.
  - *Notifications*: whether Wavescribe may show notifications, the first time its server runs.
    Refused, none are shown; alerts still show in the menu and on the page.
  - *Incoming connections*, with the macOS firewall on, once reading along is turned on (above).
  - *Microphone*: asked by the app (`Microphone`, deciding in `MicrophoneQuestion`) when the
    server's hello says something waits on it (`microphone_question`: a test of the sound, or
    a station on an input starting), once a run, with the usage line in `Info.plist`. Asking
    opens no input. Outside the background service the server's capture starts while macOS
    asks, since starting is what makes it ask, and macOS is expected to give it no sound until
    a yes (not checked on a real Mac yet). Refused, nothing is recorded.
- **For development:** `WAVESCRIBE_APP_SERVER=<program>` makes the app's command, and so its
  server, run another program in place of the app's Python, with the same arguments and
  environment less any inherited `PYTHON*` and `VIRTUAL_ENV`, such as a clone's
  `.venv/bin/wavescribe`, and `-SkipApplicationsCheck YES` after the
  executable's path skips the Applications check. `-AskForNotifications NO` never asks macOS
  about notifications, and `-ClaimNotifications YES` takes them over without its permission, so
  each one fails and the server shows it. `-AskForMicrophone NO` never asks macOS about the
  microphone.
- **Signature:** ad hoc. There is no Developer ID signature and the app is not notarised, so
  macOS asks before the first open (below). The hardened runtime is off.
- **Version:** a release, built from a checkout at its version's tag with nothing changed,
  carries pyproject's version (`0.1.0a2`). Any other build is a test build and carries its own,
  pyproject's with the commit (`0.1.0a2+g1a2b3c4d`, and `.dirty` after it when the checkout
  has changes), so it never passes for the release: in About, in `/api/hello` and `/healthz`,
  and in the data it writes, which names the version that last opened it. `build-python.sh`
  writes it into the bundled package (`wavescribe/_test_build.py`), and `build-app.sh` fails if
  the bundled Wavescribe reports another version than the checkout builds. The build number
  (`CFBundleVersion`) is the number of commits up to the one built, so it grows with every
  commit; a shallow clone is refused.
- **Size:** about 585 MB.

## Removing the app

The steps, for a person using the app, are in its guide:
[Removing Wavescribe](MAC_APP.md#removing-wavescribe).

## Disk image

```sh
macos/scripts/build-dmg.sh
```

Writes `build/Wavescribe-<version>.dmg`, LZMA-compressed (about 130 MB), with the app, a link to
Applications and `Read Me First.txt` (from `macos/image/read-me-first.txt`: the steps of the
first open, as below), and its SHA-256 beside it. The volume's icon is the app's.

Then `scripts/check-image.py` mounts the image and reads every file in it, programs and bytecode
included, and the build fails on a trace of the machine that built it: its home, temporary or
current folder, the user's `/Users/` folder, the machine's name or serial number, or anything a
running Wavescribe writes (a ready file, settings, history, logs, keys, model weights, numba's
cache, bytecode the build didn't write), on a program or library whose deployment target is
newer than the app's minimum macOS, and on one that imports weakly from macOS's C library a
function older releases lack (a call crashes there). Other projects' build paths, which their published
binaries carry, are listed, and so are the extended attributes the files carry. `--words FILE`
(one word per line) also fails on any of those words in Wavescribe's own files and lists them in
other projects' files.

**Opening the app the first time.** macOS can't check who made an ad-hoc-signed app, so:

1. Open the disk image and drag Wavescribe into Applications.
2. Open Wavescribe from Applications. macOS says it could not verify the app: click Done.
3. In System Settings, Privacy & Security, at the bottom: "Wavescribe was blocked", click
   Open Anyway and confirm. The first open checks the whole app and takes a little while.
4. The window shows the page, and Wavescribe's icon is in the menu bar. The first time, no model
   is there yet: in Settings, Languages, "Download what's missing" fetches the ones it
   recommends (several GB), and transcripts start once they are in. Closing the window keeps it
   listening; Quit in its menu stops it.
5. Opening at login is not there yet: after a restart, open Wavescribe from Applications again.

## Replacing the LGPL and GPL parts

FFmpeg, python-soxr (with libsoxr inside) and the receiver tools can be replaced with your own
builds in an installed app. The app is sealed by its signature, so sign the new files and then
the app again, ad hoc; macOS may ask before the next open, as it did before the first (step 3
above). `codesign --verify --strict --deep /Applications/Wavescribe.app` checks the result.

- **FFmpeg:** the server runs `ffmpeg` and `ffprobe` from `Contents/Helpers`, which is first on
  its `PATH`. Build yours, for instance with `build-ffmpeg.sh` from the release's source archive,
  changed as you like, then:

  ```sh
  H=/Applications/Wavescribe.app/Contents/Helpers
  cp <your ffmpeg> <your ffprobe> "$H/"
  codesign --force --sign - "$H/ffmpeg" "$H/ffprobe"
  codesign --force --sign - /Applications/Wavescribe.app
  ```

- **python-soxr:** an ordinary package in the app's Python. With
  [uv](https://docs.astral.sh/uv/) and your source (the release's sdist, changed as you like) or
  wheel:

  ```sh
  P=/Applications/Wavescribe.app/Contents/Resources/python
  uv pip install --python "$P/bin/python3" --target "$P/lib/python3.12/site-packages" \
      --no-deps --reinstall <your soxr source or wheel>
  codesign --force --sign - "$P"/lib/python3.12/site-packages/soxr/*.so
  codesign --force --sign - /Applications/Wavescribe.app
  ```

- **The receiver tools:** the server runs `rtl_sdr`, `rtl_power` and `rtl_test` from
  `Contents/Helpers`, and they load `librtlsdr.0.dylib` and `libusb-1.0.0.dylib` from beside
  them. Replace any of these files with your build (for instance `build-rtlsdr.sh` from the
  release's source archives, changed as you like), then sign it and the app as for FFmpeg.

## Release

`build-release.sh` refuses a checkout with changes, and a tag that isn't the version's
(`v0.1.0-alpha.2` for `0.1.0a2`, `v1.2.0` for `1.2.0`). It runs the five builds (`--words FILE`
goes to the image check), gathers in `build/release` what the release carries, and ends with the
image's SHA-256 and the next steps. Off the tag, the files are for testing, and `<version>` is
the test build's own (**Version** under [The app](#the-app)):

- `Wavescribe-<version>.dmg`;
- the exact source archives of the LGPL and GPL parts: FFmpeg's, libopus's, librtlsdr's and
  libusb's as pinned, and python-soxr's sdist, which contains libsoxr;
- `wavescribe-<version>-macos.tar.gz`, this folder at the commit it was built from;
- `Wavescribe-<version>-app-files.txt`, the SHA-256 of every file in the app;
- `SHA256SUMS` of these.

Two builds of one commit give the same app, file for file, and so the same
`Wavescribe-<version>-app-files.txt`. The disk images differ: each gets its own volume id, and
the file system and the compression lay the same files out differently. To compare a release
with your own build, open its image and check the app against your list:

```sh
cd "/Volumes/Wavescribe <version>/Wavescribe.app"
grep -v '^link' <your build>/release/Wavescribe-<version>-app-files.txt | shasum -a 256 -c --quiet
```
