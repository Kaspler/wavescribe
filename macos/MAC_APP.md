# The Mac app

Wavescribe as an app: one window with Wavescribe's page, and an icon in the menu bar. No
Terminal is needed. Everything the page does is the same as in a Terminal install, so the other
guides apply from [choosing your stations](../docs/GETTING_STARTED.md#4-choose-your-stations)
on; this one covers what is the app's own.

- [What you need](#what-you-need)
- [Install it and open it the first time](#install-it-and-open-it-the-first-time)
- [The window and the menu bar](#the-window-and-the-menu-bar)
- [Models, stations and receivers](#models-stations-and-receivers)
- [Notifications](#notifications)
- [Reading along on your phone](#reading-along-on-your-phone)
- [What macOS may ask](#what-macos-may-ask)
- [Where things are](#where-things-are)
- [A newer version](#a-newer-version)
- [The command line](#the-command-line)
- [If something goes wrong](#if-something-goes-wrong)
- [Removing Wavescribe](#removing-wavescribe)

## What you need

- **A Mac with Apple Silicon** (M1 or later) and **macOS 15.2 or later**.
- **Memory:** 16 GB or more to transcribe and translate. Listening alone needs very little.
  [HARDWARE.md](../docs/HARDWARE.md#the-computer) says how many stations fit on which Mac.
- **Disk:** about 1 GB for the app, and 8 GB for the models it downloads (9.5 GB with
  Whisper, for languages the default model doesn't cover).
- **Internet once**, to download the models. After that it works offline, except for internet
  radio stations, which need the internet to play.

## Install it and open it the first time

The app isn't signed by a registered developer, so macOS asks before the first open:

1. Open the disk image and drag **Wavescribe** into **Applications**.
2. Open Wavescribe from Applications. macOS says it could not verify the app: click **Done**.
3. Open **System Settings → Privacy & Security**. At the bottom it says Wavescribe was
   blocked: click **Open Anyway** and confirm. The first open checks the whole app and takes a
   little while.
4. The window shows the page, and Wavescribe's icon is in the menu bar.

Opened from the disk image or from Downloads, it asks you to quit and drag it into Applications
first (**Open Anyway** opens it where it is).
It doesn't open at login yet: after a restart, open it from Applications again.

## The window and the menu bar

**The window** is Wavescribe's page, and the menus at the top of the screen are shortcuts to
it:

- **View:** its places, **Read** (⌘1), **Radio** (⌘2) and **Internet** (⌘3); the text size,
  **Make Text Bigger** (⌘+), **Make Text Smaller** (⌘−) and **Actual Size** (⌘0), kept for next
  time; **Enter Full Screen**.
- **File:** **Add a Station from the Internet…** (⌘N) or **from the Radio…** (⇧⌘N).
- **Edit → Find…** (⌘F): search everything kept.
- **Radio:** **My Setup**, **Add a Receiver…**, **Look Around** and **Caught**; **Stop Sound**
  (⌘.) stops what this window plays, and writing goes on.
- **Wavescribe → Settings…** (⌘,): its Settings.
- **Help → Wavescribe Help** (⌘?): this guide, with the others beside it. **Copy Details for a
  Report** copies the app's version and what kind of Mac this is (nothing personal), to paste
  when you ask for help.
- **Window → Wavescribe** brings the window back after you closed it.

The window opens again where you left it.

**Closing the window keeps Wavescribe listening**, in the menu bar: stations go on being
written down and watched for alerts. **Quit Wavescribe** (⌘Q) stops it. While stations are
being listened to, or models download, the Mac doesn't go to sleep by itself; closing the lid
still puts it to sleep.

**The menu-bar icon** opens a menu that says what Wavescribe is doing (how many stations
listen, paused, loading models, a problem), how far model downloads are, and the last alert.
From it: **Open Wavescribe**, **Pause Listening** and **Resume Listening**, reading along on
other devices (below), **Show Data Folder**, **Show Logs** and **Copy Command-Line Tool Path**.
The icon changes while an alert hasn't been seen (until you open the menu) and while listening
is paused, and it is dimmed while Wavescribe starts, is stopped or has a problem.

If Wavescribe's server stops unexpectedly, or stops answering for about a minute, the app starts
it again by itself.

## Models, stations and receivers

The first time, no model is there yet: in **Settings → Languages**, **Download what's
missing** fetches what your stations need, and their text starts once it is in.
[Getting started](../docs/GETTING_STARTED.md#3-download-the-models) says which models there are
and what each is for. Then:

- [Choose your stations](../docs/GETTING_STARTED.md#4-choose-your-stations)
- [Read along, listen, translate](../docs/GETTING_STARTED.md#5-read-along-listen-translate)
- [Get alerts](../docs/GETTING_STARTED.md#7-get-alerts)
- [Use a radio receiver](../docs/GETTING_STARTED.md#9-use-a-radio-receiver-sdr): the app
  carries everything a receiver needs, so there is nothing to install first; plug it in and go
  on from there.

## Notifications

The first time Wavescribe runs, macOS asks whether it may show notifications. Allowed, an
alert shows as a notification with Wavescribe's name and icon, and clicking it opens the alert
in the window. Refused, none are shown: alerts still show in the menu and on the page, and the
menu has **Notifications are off: turn on in System Settings…**, which opens the right place.

## Reading along on your phone

**Let Devices on This Wi-Fi Read Along** in the menu lets phones and other computers on the
same Wi-Fi read the page. The menu then shows the address to type (click it to copy) and a code
to scan with a phone. Other devices can read but can't change anything. The choice is kept
until you untick it.

## What macOS may ask

- **Notifications**, the first time Wavescribe runs (above).
- **Accessories** (Apple-silicon laptops): the first time a receiver is plugged in, whether it
  may connect. Refused, Wavescribe doesn't see the receiver.
- **Local Network**, the first time Wavescribe connects to another device on your network: a
  webhook to a machine at home, a station that follows another Wavescribe, a mesh radio over
  Wi-Fi. Refused, those connections fail; internet stations, receivers and the page on this
  Mac don't need it. It can be changed in **System Settings → Privacy & Security → Local
  Network**.
- **Incoming connections**, with the macOS firewall on, once reading along is turned on.
  Refused, other devices can't connect.
- **Microphone**, the first time you test a sound input or a station on one starts: the app
  comes to the front and asks. It covers every sound input, a USB sound card's too. Refused,
  nothing is recorded from any input; it can be changed in **System Settings → Privacy &
  Security → Microphone**. Wavescribe run as the background service can't show it: run
  Wavescribe from the app rather than as a service, and answer it there. *(Not checked on a real Mac yet.)*

## Where things are

Everything Wavescribe keeps is in one folder, `~/Library/Application Support/Wavescribe`:
your stations and settings, what was heard, the alerts, and the downloaded models; caches go in
`~/Library/Caches/Wavescribe`. **Show Data
Folder** in the menu opens it. **Show Logs** opens its `data/logs`: `shell.log` (the app),
`server-output.log` and `wavescribe.jsonl` (Wavescribe's server). Nothing is written inside the
app itself.

## A newer version

The app doesn't update itself yet. To install a newer version: quit Wavescribe, then drag the
new one from its disk image into Applications and replace the old one. Your stations,
settings, history and models stay, since they are in the folder above, not in the app.

The first time a newer version opens your history, it may bring it up to date for itself.
Before it changes anything, it keeps a copy of the history as it was, beside it in the data
folder's `data`: `wavescribe.schema-17.db`, say, where the number is the history's format
before. If the copy can't be made, for want of room on the disk, the history is left as it was
and Wavescribe says so: make room, then open it again. A copy is as large as the history was;
delete it once the newer version works as it should.

An older version can't read history a newer one has brought up to date. It says so when it
opens, naming the version that wrote it, changes nothing, and doesn't try again: install that
version again to carry on. To go back to the older version with the history as it was before
the newer one opened it (what was heard since isn't in it):

1. Quit Wavescribe.
2. In the data folder's `data`, move `wavescribe.db` into another folder, with
   `wavescribe.db-wal` and `wavescribe.db-shm` if they are there, and rename the copy
   `wavescribe.db`.
3. Install the older version and open it.

## The command line

The app carries Wavescribe's `wavescribe` command. **Copy Command-Line Tool Path** copies its
full path; run it in Terminal, and it works on what the app keeps: `search`, `alerts`,
`follow`, `digest` and the others in [COMMANDS.md](../docs/COMMANDS.md). To type just
`wavescribe`, link it into a folder on your `PATH`:

```sh
sudo mkdir -p /usr/local/bin  # on a Mac without it
sudo ln -s /Applications/Wavescribe.app/Contents/Resources/bin/wavescribe /usr/local/bin/
```

While the app runs, `wavescribe serve` on the same data is refused: there is never a second
server on it. Don't install `wavescribe service` alongside the app: the app runs the server
itself.

## If something goes wrong

- **A receiver is plugged in but doesn't show:**
  [this section](../docs/GETTING_STARTED.md#a-receiver-is-plugged-in-but-wavescribe-doesnt-show-it)
  goes through it.
- **Wavescribe says it could not start:** the menu's **Why It Could Not Start…** says why.
  When it says the data was written by a newer Wavescribe, [A newer version](#a-newer-version)
  says what to do.
- **Asking someone for help:** **Help → Copy Details for a Report**, and paste it in.
- **Anything else:** **Show Logs** in the menu; `shell.log` and `server-output.log` say what
  happened, and [Troubleshooting](../docs/GETTING_STARTED.md#troubleshooting) has the usual
  cases.

## Removing Wavescribe

1. If you installed the background service from the command line (`wavescribe service
   install`), remove it first, while the app is still there: `wavescribe service uninstall`.
2. **Quit Wavescribe** in its menu (⌘Q).
3. Drag **Wavescribe** from Applications to the Bin.
4. Delete what it kept. **This deletes your stations, settings, what was said and its sound,
   and the downloaded models**, for good. In Terminal:

   ```sh
   rm -rf ~/Library/"Application Support"/Wavescribe ~/Library/Caches/Wavescribe \
       ~/Library/Caches/io.github.kaspler.wavescribe \
       ~/Library/WebKit/io.github.kaspler.wavescribe \
       ~/Library/HTTPStorages/io.github.kaspler.wavescribe \
       ~/Library/"Saved Application State"/io.github.kaspler.wavescribe.savedState
   defaults delete io.github.kaspler.wavescribe
   rm -f ~/Library/Preferences/io.github.kaspler.wavescribe.plist
   ```

   Or in the Finder: **Go → Go to Folder…** (⇧⌘G), type each of these and move it to the Bin:

   - `~/Library/Application Support/Wavescribe`: your stations and settings, what was heard,
     the alerts and the downloaded models
   - `~/Library/Caches/Wavescribe` and `~/Library/Caches/io.github.kaspler.wavescribe`: caches
   - `~/Library/WebKit/io.github.kaspler.wavescribe` and
     `~/Library/HTTPStorages/io.github.kaspler.wavescribe`: the page's own settings in the
     window
   - `~/Library/Saved Application State/io.github.kaspler.wavescribe.savedState`: the window's
     place on the screen
   - `~/Library/Preferences/io.github.kaspler.wavescribe.plist`: the app's own preferences
     (the last port, reading along)

5. If you linked the command line (above): `sudo rm /usr/local/bin/wavescribe`.

Wavescribe installs no login item. macOS keeps its own record of your answers (Notifications,
Local Network, accessories); they do nothing once the app is gone.
