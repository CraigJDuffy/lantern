![Lantern: your library, in full quality](docs/images/banner.png)

Lantern is a media player for LG webOS TVs. Give it a WebDAV folder with your films and shows, on a NAS, a server of your own or a service such as put.io, and it makes a library of it: posters, descriptions, seasons, *Continue Watching*. The files are played untouched, so 4K, HDR10, Dolby Vision and Dolby Atmos go straight to the TV's own player.

![The home screen: Continue Watching and Coming Up](docs/images/home.png)

## What it does

* **Library** – films, shows, seasons and versions with artwork from TMDB, sorted and filtered the way you like. The usual kinds of file names are understood, those of daily shows as well, and a title that was taken for another one is put right on its page.
* **Player** – preview pictures and chapters while you seek, *Skip intro* and *Next episode*, a menu for audio and subtitles, a card with codecs and bit rates.
* **Subtitles** – embedded ones (text and Blu-ray pictures), files next to the video, and a search on SubDL. Downloaded ones that are out of step are fitted to the speech. They start switched off, but lines in a foreign language are translated if the file has a track for that.
* **What did they say?** – one button goes back ten seconds and shows subtitles for just that bit.
* **Who is that?** – pause, and the actors in the scene appear with their names and roles. The cast is on the page of every title; choose somebody and see what else you know them from.
* **Following** – says when a show goes on or a film comes out, even one you have never had. The dates can go into the calendar of your phone.
* **Trailers** – of anything in your library or on that list, in the TV's YouTube app or a homebrew one.
* **Clean up** – lists what you have watched, the biggest first, and deletes it from the server if you say so.
* **Sound the TV can't play** (DTS, TrueHD) is converted while you watch. The picture isn't touched.
* **Your phone as a remote** – search, start, pause and jump from a page on your phone, and type there into any text field on the TV; no app from a store is needed.
* **Set up with a phone** – scan a code and type the address and the password there, not with the remote.
* **History** – where you stopped and what you have seen survives a reinstall and can be shared between TVs. A helper on a computer keeps a copy for every day, so that a slip can be undone.

| | |
|---|---|
| ![A show with its seasons and episodes](docs/images/show.png) | ![All films, sorted and filtered](docs/images/movies.png) |
| ![Seeking with preview pictures and chapters](docs/images/scrub.png) | ![Skip intro](docs/images/skip.png) |
| ![Audio and subtitles](docs/images/subs.png) | ![Codecs and bit rates](docs/images/stats.png) |
| ![Shows and films that Lantern keeps an eye on](docs/images/following.png) | ![What else is she in?](docs/images/person.png) |

## What you need

* **An LG TV with webOS 23 or newer.** Lantern was written for one TV, an LG C2 with webOS 25, and has only been tested there.
* **A WebDAV server**: a NAS, a computer, or a service such as put.io. [Tips](docs/SERVER.md)
* **A free TMDB key** for posters and descriptions: [make an account at themoviedb.org](https://www.themoviedb.org/signup), then take the *API Key* from [its settings](https://www.themoviedb.org/settings/api). Lantern works without one, but shows names only.

How much Lantern can do depends on two things: whether the TV is **rooted**, and whether a computer at home runs the **helper**, a small program that comes with Lantern. One of the two is needed for most servers.

| | Any TV | Rooted TV | Helper on a computer |
|---|---|---|---|
| Library, Following, cast, trailers, Clean up | ✓ | ✓ | ✓ |
| Playing from a server without a login | ✓ | ✓ | ✓ |
| Playing from a server with a login, or from put.io | | ✓ | ✓ |
| Embedded subtitles, chapters, codec card | | ✓ | ✓ |
| Preview pictures, *Skip intro*, converted sound | | ✓ webOS 25 | ✓ faster, and ready before you watch |
| Reading ahead, so that short breaks in the connection go unnoticed | | ✓ | |
| Picture mode per title, sound output, sleep timer | | ✓ | |
| Phone as a remote, setting up with a phone | | ✓ | |
| Names of the actors in a scene | | ✓ with two more files | ✓ Mac |
| Intro and credits of episodes no database knows | | | ✓ |
| Downloaded subtitles fitted to the speech | | | ✓ |
| Calendar for the phone, history shared by several TVs, with daily copies | | | ✓ |

## Install

**Rooted TV with the [Homebrew Channel](https://www.webosbrew.org/):** *Settings → Add repository*, and enter

```
https://raw.githubusercontent.com/craigjduffy/lantern/main/store/apps.json
```

Lantern then appears in the list, and updates do as well.

**Any other way** (webOS Dev Manager, Developer Mode, SSH): [docs/INSTALL.md](docs/INSTALL.md).

**A TV with Google TV, or a Chromecast with Google TV:** there is a version of its own for them, which needs neither root nor a computer for playing: [docs/GOOGLETV.md](docs/GOOGLETV.md).

Open Lantern, enter the address of your WebDAV folder, your login and the TMDB key, and choose *Save & Scan*.

## Read on

[Install](docs/INSTALL.md) · [Google TV](docs/GOOGLETV.md) · [Server](docs/SERVER.md) · [Using Lantern](docs/GUIDE.md) · [The helper](docs/HELPER.md) · [When something doesn't work](docs/TROUBLESHOOTING.md) · [Privacy and security](docs/PRIVACY.md) · [Changes](CHANGELOG.md)

## How it was made

Lantern was written by Claude, Anthropic's AI model, for one person who said what it should do, tried it on their own TV and sent it back until it was right. Nobody has reviewed the code line by line. If you find a mistake, please open an issue; corrections are welcome.

What is in here: the TV app (`index.html`, `js/`, `css/`), what is different on Google TV (`googletv/`), the helper (`transcoder/`), a watcher that converts files on put.io ahead of time (`putio-sync/`), and tests (`tests/`). `./build.sh` makes the package with nothing but Python 3.

## Licence and credits

Lantern is free software under the [MIT licence](LICENSE). The finished app for Google TV contains parts of others, and is as a whole under the [GPL 3.0](googletv/licences/README.md).

This product uses the TMDB API but is not endorsed or certified by TMDB. Times of intros and credits come from [TheIntroDB](https://theintrodb.org), subtitles from [SubDL](https://subdl.com).

The pictures on this page show a made-up library. *Harbour Lights*, *Winter Line* and the like don't exist; their posters were drawn for this page. The others are open films by the Blender Foundation and Blender Studio ([studio.blender.org](https://studio.blender.org/films/)): *Elephants Dream* ([CC BY 2.5](https://creativecommons.org/licenses/by/2.5/)), *Big Buck Bunny*, *Sintel* and *Tears of Steel* ([CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)), *Spring* and *Sprite Fright* ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). In the pictures of the player a still stands in for the running film.

Lantern plays files you already have. It comes with no films, no sources and no links to any.
