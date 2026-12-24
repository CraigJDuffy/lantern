# Using Lantern

* [Names of files](#names-of-files)
* [Remote control](#remote-control)
* [Your phone as a remote](#your-phone-as-a-remote)
* [Watching](#watching)
* [Subtitles](#subtitles)
* [Wrong title?](#wrong-title)
* [Cast and trailers](#cast-and-trailers)
* [Following shows and films](#following-shows-and-films)
* [Deleting](#deleting)
* [Sonos soundbar](#sonos-soundbar)

On the TV, *Settings → What Lantern can do…* lists everything as well: OK goes there, or says how to get there.

## Names of files

`Film Name (2019).mkv` and `Show Name/Season 1/Show.Name.S01E02.mkv` are best, but the other usual ways are understood too:

| | |
|---|---|
| Episodes | `S01E02`, `s1 e2`, `1x02`, `Season 1 Episode 2` (also in German, French, Spanish, Italian, Dutch, Portuguese, Polish and the Nordic languages) |
| Two in one file | `S01E02E03`, `S01E02-E03`, `S01E02-03`, `1x02-03` |
| Daily shows | the date instead of the number: `Show.2026.12.23.….mkv`, `Show - 2026-12-23 - Guest.mkv`, `Show 23.12.2026.mkv`. TMDB says which episode that is |
| Short names in the folder of a season | `Show/Season 1/02 - Title.mkv`, `Show/S01/E02.mkv` |
| Anime | `[Group] Show - 47 (1080p).mkv` |
| Films | `Film.2019.2160p.….mkv`, `1995 - Film.mkv`, `02 Film (1986).mkv`, or `Film (2019)/anything.mkv` |
| Remakes, other countries | a year or country in the name decides: `Show (2004)`, `Show US` |
| Exactly this one | the tags of Plex and Jellyfin, in the name of the file or its folder: `{tmdb-27205}`, `[imdbid-tt1375666]`, `{tvdb-81189}` |

Words such as `2160p`, `DV`, `HDR10` or `Atmos` become badges; the card in the player shows what is really in the file. Trailers, samples and extras are left out. Several versions of a film are one title, and you choose on its page.

## Remote control

| Where | Keys |
|---|---|
| Lists | arrows move · OK opens · Play starts the title straight away · CH▲ / CH▼ a page up or down · Back goes to Home, and from there out of Lantern |
| Text fields | OK opens the keyboard, Back closes it |
| Page of a title | **Yellow**: the chosen episode is watched, or isn't · **Red**: delete, asks first |
| Player | OK pauses · ◀ ▶ seek: a mark with a preview picture moves ten seconds per press, faster when held; it jumps after a short pause or with OK, Back cancels · CH▲ / CH▼ next or previous chapter · ▲ menu · ▼ card with codecs and bit rates · **Blue**: what did they say? · Back hides what is on the screen, then leaves · Stop leaves at once |
| *Skip intro*, *Next episode* | OK takes it, Back hides it |
| Menu in the player | ◀ ▶ another tab, or change a value · ▲ ▼ choose · OK select · Back close |
| Pointer of the Magic Remote | what it points at is chosen, a click is OK; in the player a click on the bar jumps there, a click on the picture pauses |

## Your phone as a remote

**Typing:** choose a text field on the TV, with either remote, and it appears on the phone's page. Tap it there, or press OK on the phone's arrow pad, and type; *Next* goes to the following field. To enter everything at once, use *Settings → Fill in by phone…* instead.

*Settings → Phone remote…* (rooted TV) shows a code. Point the phone's camera at it and add the page to the home screen. It has your library with a search, every title with its episodes, and while something plays the seek bar, pause, jumps, subtitles, sound and *Next episode*. A pad with arrows does the rest.

It works while Lantern is open on the TV and the phone is in your network. Whoever has the page can use it; *Switch it off* in the same place makes it useless, and the next time there is a new code.

## Watching

![Seeking](images/scrub.png)

* **Skip intro** and **Next episode** appear when the time has come. The times come from the file's chapters, from [TheIntroDB](https://theintrodb.org), or are [worked out from the files](HELPER.md#skip-intro-and-next-episode). ▲ → *More* → *Skip intros by itself* does it without asking, for this show; for a few seconds OK leads back.
* **Shuffle** on the page of a show plays its episodes in any order. Nothing is marked as watched, and your place in the show stays where it is.
* **Sleep timer** (▲ → *More*, rooted TV) turns the TV off after this episode or a set time, with a minute's warning.
* **TV** (a tab of the ▲ menu, rooted TV): a picture mode for this film or show, where the sound comes from, and *Screen off* for music.
* **Who is that?** Pause, and the actors Lantern is sure of appear with photo, name and role. The tab *Cast* lists everybody. Needs a [helper on a Mac](HELPER.md#who-is-that).

## Subtitles

▲ → *Subtitles* lists what is in the file, what lies next to it (`Film.en.srt`, or a folder `Subs`), and *Find subtitles online…*. Below the ones that are on you can change size, brightness and timing. Brightness is remembered separately for HDR films.

**Out of step?** With a helper on a computer, downloaded subtitles and files next to the video are [fitted to the speech](HELPER.md#subtitles-that-fit) while the film is already playing. *Delay* says by how much they were moved, OK undoes it, and ◀ ▶ move them by hand.

**Lines in a foreign language:** while subtitles are off, Lantern shows the track that only translates what is said in another language, if the file has one (a *forced* track, or `Film.en.forced.srt`). *Translate foreign lines* in the same menu switches that off.

![Subtitles](images/subs.png)

## Wrong title?

![Which film is it?](images/pick.png)

*Wrong title?* at the top right of a title's page lists what else it could be. OK takes the right one. If it isn't there, type another title into the field, with the year if you know it (`Heat 1995`). *None of these* keeps the file under its own name, and *Choose automatically* takes a correction back.

What you have watched stays as it is, and files of that title that come later are recognised as well.

## Cast and trailers

![The page of a film, with its cast](images/film.png)

The page of a film shows the actors with their portraits, the page of a show has *Cast* at the top right. OK on one of them says who that is and what else you know them from: first what is in your library, then what else they are known for. From there you can open your file, watch a trailer or follow a title. While something plays, the same list is in the tab *Cast* of the ▲ menu.

![What else is she in?](images/person.png)

*Trailer* at the top right of a title's page opens the TV's YouTube app, or a homebrew one if that is what the TV has. Lantern waits in the background: open it again and you are where you were.

## Following shows and films

![Following](images/following.png)

Lantern remembers every show that was ever in your library and asks TMDB once a day whether it goes on, also when its files are long gone. What is out or announced for the next three months appears under *Coming Up*, and a new episode is mentioned once when you open Lantern.

*Following*, the last card of that row and a button under *TV Shows*, is the list of all of them. OK ticks a show or unticks it. *Add a title…* finds shows you never had, and films that aren't out yet: Lantern says when one comes to the cinemas, when it can be watched at home and when it is out on disc. Without typing anything it shows what is popular this week. *Remove ended* and *Remove unticked* tidy up; a show comes back by itself when there are files of it again.

![Adding a title](images/add.png)

*Calendar…* puts all these dates into the calendar of a phone, tablet or computer. It shows a code for the camera of an iPhone or iPad, and the address for other calendars that can subscribe to one. The calendar asks for news by itself from then on. It comes from the [helper on a computer](HELPER.md#calendar), so it is only up to date at home; a calendar in the cloud, such as Google's, can't reach it.

## Deleting

![Clean up](images/clean.png)

*Delete…* on the page of a title asks what should go: this episode, everything you have watched of the season or the show, one version of a film, or the film. It says how many files that is and how big they are, and the cursor starts on *Cancel*. Lantern deletes the video, in every library folder, and the subtitle files that belong to it. Nothing else.

*Clean up* at the top of the home screen lists everything you have watched, the biggest first, and deletes several at once.

After you have watched something to its end, Lantern asks whether it may go. The cursor is on *Keep*. *Don't ask again* switches the question off.

Whether something deleted can be brought back depends on your server. put.io keeps it in its trash for 14 days, if that is switched on there.

## Sonos soundbar

If a Sonos soundbar is connected to the TV, the tab *Audio* of the ▲ menu has three more rows, and *Settings → Sonos…* shows the same: **Night Sound**, **Speech Enhancement**, and **Night Sound by itself**, which switches it on at an hour you choose and off again at 7:00. If you change it by hand during the night, that counts until the morning. Nothing has to be set up. With a helper on a computer it also works while the TV is off.
