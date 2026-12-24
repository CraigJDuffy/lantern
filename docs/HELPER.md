# The helper

An app on the TV can show and play files, but it can't look inside them or change them, and the TV's player can't log in to a server. The helper does that. There are two of them, and Lantern uses whichever is there.

* [On the TV](#on-the-tv)
* [On a Mac](#on-a-mac)
* [On another computer](#on-another-computer)
* [What it is good for](#who-is-that): actors' names, skipping intros, DTS and TrueHD, subtitles, a calendar
* [Files for put.io](#putio-watcher)
* [Where it keeps its data](#where-it-keeps-its-data)

## On the TV

On a rooted TV with the Homebrew Channel there is nothing to set up: Lantern brings a small helper along and starts it when needed. It only talks to the TV itself (port 8766; the exceptions are [the two pages for a phone](PRIVACY.md#in-your-network)), runs without root rights, needs about 17 MB of memory (up to 160 MB while a film is read ahead) and ends half an hour after Lantern was last used. The last line of the settings page says whether it runs.

On webOS 25 it can also use the video and picture libraries that are part of webOS, for preview pictures, for sound the TV can't play and for finding the exact end of an intro. On other versions it notices that they are different and goes on without.

For the names of actors it needs two files from [OpenCV's collection](https://github.com/opencv/opencv_zoo) in `/media/developer/lantern/models`: `face_detection_yunet_2022mar.onnx` and `face_recognition_sface_2021dec.onnx`.

## On a Mac

Faster, does the work ahead of time, and shares the history between TVs.

```bash
brew install ffmpeg chromaprint
```

```bash
git clone https://github.com/craigjduffy/lantern.git && cd lantern/transcoder && ./install.sh
```

The helper then starts at login, and again if it crashes. In Lantern enter `http://ADDRESS_OF_THE_MAC:8765` as *Helper address*. The same address with `/status` is a page for the browser: what the helper is doing, what is broken, how much room everything takes.

![The status page](images/status.png)

It runs on Homebrew's Python if there is one, otherwise on the one from Apple's developer tools. While Lantern is in use it keeps the Mac awake. A sleeping Mac is woken by a rooted TV, if *Wake for network access* is on in the Mac's energy settings.

If macOS asks whether Python may find devices on your local network, allow it. It is only needed for a Sonos soundbar.

## On another computer

`transcoder/server.py` needs Python 3.8 or newer and `ffmpeg`, and nothing else:

```bash
python3 transcoder/server.py 8765
```

It was written on a Mac and has not been tried on Linux or Windows. Naming actors and waking the computer up only work on a Mac.

## Who is that?

When you pause, the helper looks at the last eight seconds of the picture and compares the faces with TMDB's portraits of the people who play in **this** title, and with nobody else's. Only names it is sure of are shown, usually after two or three seconds. Everything happens at home: the portraits are fetched from TMDB, no picture leaves your network, and all that is kept are 128 numbers per actor.

Cartoons have no faces to recognise, there the tab *Cast* lists the voices. Faces from behind, in the dark or under heavy make-up stay without a name.

On a Mac this uses a part of macOS that Apple doesn't document, and needs Apple's command line tools once (`xcode-select --install`). If an update of macOS takes it away, the names are gone and everything else goes on.

## Skip intro and Next episode

If a file has chapters with names such as *Intro* or *Credits*, these are used. Otherwise:

* [TheIntroDB](https://theintrodb.org) is asked, a public database to which viewers send these times. Some of them are off by up to a minute, so they only say where to look: the helper reads those seconds of the file and takes the moment of black and silence.
* If the database doesn't know the episode, the helper on the computer compares the sound of up to five episodes of the season and finds the tune they share. That needs `chromaprint` and at least two episodes. For the credits it looks for the black gap or the hard cut before them.

All of this happens in the background while you watch, for the next episode already during the one before.

## DTS and TrueHD

Most LG TVs can't play these. The helper converts them to Dolby Digital Plus 5.1 while you watch, and copies the picture as it is. If the file has another track in the same language that the TV can play, it takes that one.

On webOS 25 the homebrew app [DTS Enabler](https://github.com/josippapez/dts_restore_plus) adds DTS and TrueHD to the TV. Lantern asks it what is switched on. *Settings → DTS / TrueHD*:

* **Auto** – played as they are on the TV's own speakers; converted for a soundbar or receiver, because the TV would send it stereo.
* **Direct** – never converted. Choose this once DTS Enabler sends your soundbar DTS or 5.1 PCM.
* **Convert** – always converted.

## Subtitles from the internet

Get a free key from [subdl.com](https://subdl.com) and write it into `~/.lantern-helper/config.json`:

```json
{ "subdl_api_key": "YOUR_KEY" }
```

On a rooted TV *Let the TV search by itself* on the status page hands the key over, so that it works without the computer, too.

## Subtitles that fit

Subtitles from the internet are often made for another version of the film. The helper on a computer listens to a dozen places in the film for 50 seconds each, finds out when somebody speaks, and moves the subtitles so that they match: by up to a minute and a half, and also if they were made for another frame rate. That takes 6 to 25 seconds and up to a gigabyte from your server. If it isn't sure it changes nothing.

## A day back

Whenever the watch history changes, the helper on a computer first puts away a copy, one for each day, thirty at most. *Go back…* on the status page shows what was different on a day, title by title, and brings back what you tick.

## Calendar

The app tells the helper on the computer which dates are announced for what you follow, and the helper makes a calendar of them that others can subscribe to: `webcal://ADDRESS_OF_THE_COMPUTER:8765/calendar.ics`, or with `?profile=NAME` for another *Sync profile*. *Add to my calendar* on the status page does it for the calendar of a Mac, *Following → Calendar…* on the TV shows a code for a phone. What is over stays in there for two months.

## put.io watcher

Optional, and only for [put.io](https://put.io): it looks through one folder there, downloads what the TV can't play, converts the sound and uploads the result to another folder. See [putio-sync](../putio-sync/README.md). New files also get their preview pictures and skip times as soon as they are there, and a few spots of each are played: if one is damaged, or the end is missing, the TV and the status page say so.

## Safety

The helper on the computer listens in your home network **without a password**. It only opens `http` and `https` addresses, never files of the computer, and it answers web pages only if they come from Lantern or from itself. Still, never make port 8765 reachable from the internet.

## Where it keeps its data

| Path | What |
|---|---|
| `~/.lantern-helper/config.json` | the SubDL key |
| `~/.lantern-helper/sync/`, `calendar/` | history (`sync/days/`: its daily copies), the list of what you follow, and its dates, one file per *Sync profile* |
| `~/.lantern-helper/thumbs/`, `fp/`, `segments/`, `faces/`, `subs/` | preview pictures (at most 400 MB), fingerprints of sound, times of intros and credits, faces as numbers, subtitles |
| `~/.lantern-helper/helper.log` | what happened |
| `~/.lantern-putio/`, `~/Lantern-Convert/` | the watcher's settings and working files |
| `/media/developer/lantern` on the TV | history, details of the last films, log |

Everything except `sync/` and `config.json` can be deleted; it is made again when needed.

## Stop and remove

```bash
launchctl bootout gui/$(id -u)/io.github.craigjduffy.lantern.helper
```

```bash
rm ~/Library/LaunchAgents/io.github.craigjduffy.lantern.helper.plist
```

The data in `~/.lantern-helper` stays until you delete it.
