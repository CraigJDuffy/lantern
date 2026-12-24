# Install

You need an LG TV with webOS 23 or newer. TVs from 2023 on have it, and many from 2022 got it as an update; the information about the TV in its settings shows the version.

## With the Homebrew Channel (rooted TV)

This is the easiest way, and the only one that shows updates.

1. Open the Homebrew Channel, go to its settings and choose *Add repository*.
2. Enter this address and confirm:

   ```
   https://raw.githubusercontent.com/craigjduffy/lantern/main/store/apps.json
   ```

3. Go back. *Lantern* is in the list now: open it and choose *Install*.

With a computer in the same network you can save yourself the typing. (`ares-launch` belongs to LG's command line tools, see below.)

```bash
ares-launch org.webosbrew.hbchannel -p '{"launchMode":"addRepository","url":"https://raw.githubusercontent.com/craigjduffy/lantern/main/store/apps.json"}'
```

## With webOS Dev Manager (rooted TV or Developer Mode)

[webOS Dev Manager](https://github.com/webosbrew/dev-manager-desktop) is a program for Windows, macOS and Linux that puts apps on the TV.

1. Download `io.github.craigjduffy.lantern_1.0.1_all.ipk` from the [latest release](https://github.com/craigjduffy/lantern/releases/latest).
2. Add your TV in Dev Manager. If it isn't rooted, install LG's *Developer Mode* app on the TV first, sign in there and switch *Dev Mode* and *Key Server* on.
3. *Apps → Install*, and choose the file.

Developer Mode ends after a while, and with it the apps that were installed that way. Dev Manager can renew it.

## With LG's command line tools

```bash
npm install -g @webos-tools/cli
```

```bash
ares-setup-device
```

```bash
ares-install io.github.craigjduffy.lantern_1.0.1_all.ipk
```

## Over SSH (rooted TV)

```bash
scp -O io.github.craigjduffy.lantern_1.0.1_all.ipk root@TV_ADDRESS:/tmp/lantern.ipk
```

```bash
ssh -tt root@TV_ADDRESS 'luna-send -i -f luna://com.webos.appInstallService/dev/install "{\"id\":\"io.github.craigjduffy.lantern\",\"ipkUrl\":\"/tmp/lantern.ipk\",\"subscribe\":true}"'
```

Wait for `installed`, then press Ctrl-C.

## First start

Lantern opens with its settings.

![The settings](images/settings.png)

On a rooted TV you don't have to type with the remote: *Fill in by phone…* shows a code. Scan it with the phone's camera, fill in the form there, and send it. The phone has to be in the same network as the TV.

![Filling in the settings with a phone](images/phone.png)

* **WebDAV URL**, **Username**, **Password** – the folder with your films. A name or address in your own network works too, `http://` is assumed there. If Lantern can't reach a server that works everywhere else, see [SERVER.md](SERVER.md).
* **Library folder(s)** – only needed if Lantern shouldn't look through everything: names of folders in there, separated by commas. If a title is in several of them, the first one counts.
* **Sync profile** – any name. TVs with the same name share where you stopped and what you have seen. Needs a [helper on a computer](HELPER.md).
* **Helper address** – where that helper answers, `http://ADDRESS:8765`. *Test helper* tries it.
* **TMDB API key** – the short one that is called *API Key* on [this page](https://www.themoviedb.org/settings/api), not the long *Read Access Token*. It costs nothing.

*Save & Scan* looks through the folders. A few hundred files take some seconds. After that Lantern looks for new files by itself, when it starts and every quarter of an hour.

## Update and remove

The Homebrew Channel offers updates in its list. Otherwise install the new file over the old one; settings and history stay.

Removing the app removes its settings. On a rooted TV some files stay behind in `/media/developer/lantern` (the history and the last films' details); delete that folder if you don't want them. How to remove the helper is in [HELPER.md](HELPER.md#stop-and-remove).
