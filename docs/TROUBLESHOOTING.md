# When something doesn't work

**Could not reach the server.** [SERVER.md](SERVER.md#if-lantern-cant-reach-the-server) has a list of things to look at.

**Films and shows have no posters.** Without a TMDB key there are only names. If you entered one: it has to be the short *API Key*, not the long *Read Access Token*.

**A title shows the wrong poster.** *Wrong title?* on its page. *Settings → Clear cache* looks everything up again; what you have watched and corrected stays.

**This can't be played.** Without a helper: the server probably wants a login, see [SERVER.md](SERVER.md#servers-with-a-login). With one it is usually a Dolby Vision profile 7 file (a copy of a disc), or one that is damaged or still being copied.

**No sound, or a message about the helper.** The file has DTS or TrueHD, and nobody is there to convert it. See [DTS and TrueHD](HELPER.md#dts-and-truehd).

**The helper on the TV doesn't run.** The last line of the settings page says why. It needs a rooted TV and the Homebrew Channel with root status *ok*.

**There is no *Phone remote…* or *Fill in by phone…* in the settings.** Both need the helper on the TV, see above.

**The phone can't open the page.** Phone and TV have to be in the same network; a guest network is another one. The page closes after ten minutes: open it again on the TV.

***Trailer* does nothing.** It needs a YouTube app on the TV: LG's own, or on a rooted TV a homebrew one.

**The calendar stays empty or old.** It comes from the helper on a computer, and a phone can only ask it at home. It is filled each time Lantern has looked for new episodes, once a day.

**The film stutters or doesn't start.** Switch off reading ahead: ▲ → *More* → *Read ahead*.

**No preview pictures.** They come from a helper. In the first seconds of a film they can be late.

**No Skip intro.** Not every show has one that can be found: the opening has to be in TheIntroDB, or be the same in at least two episodes of the season. The status page of the helper says what it is working on.

**No names when I pause.** They need a helper that can do it, a title that was found at TMDB, and faces that were visible in the last eight seconds. The switch is in the tab *Cast*.

**A yellow line at the top of the home screen.** Something needs you, OK says what. *Hide this* keeps it away until it happens again.

**The TV turned itself off.** That was the sleep timer (▲ → *More*). It is forgotten when the TV is switched off.

**Subtitles are too bright in HDR films.** ▲ → *Subtitles* → *Brightness*, once they are on.

**No rows for the Sonos in the *Audio* tab.** The helper has to find the soundbar in your home network. On a Mac: *System Settings → Privacy & Security → Local Network*, allow Python.

## If you open an issue

Please say which TV and which version of webOS, whether it is rooted, what kind of server, what the card in the player (▼) says about the file, and what is on the helper's status page. Don't post the address of your server, and no keys or passwords. `helper.log` can contain names of files.
