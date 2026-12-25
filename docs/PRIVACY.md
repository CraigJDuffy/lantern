# Privacy and security

Lantern has no account, no advertising and no statistics, and there is no server of ours that could learn anything. This is what it talks to:

| Who | What they learn | When |
|---|---|---|
| your WebDAV server | your login | always |
| [TMDB](https://www.themoviedb.org/privacy-policy) | titles and years from your file names, the people you look up, and your key | posters, descriptions, cast, new episodes |
| [TheIntroDB](https://theintrodb.org) | the number of a title at TMDB, season and episode | *Skip intro*, with a helper |
| [SubDL](https://subdl.com) | the same, the language, and your key | only when you search for subtitles there |
| put.io | your login, or a token you made | only if your films are there |
| YouTube | which trailer you watch; that happens in the TV's YouTube app, by its rules | only when you choose *Trailer* |
| a Sonos soundbar | nothing that leaves your home | if there is one |

As with every website, they also see your internet address.

## On the TV

Your settings are kept in the storage of the app, the password included, and not encrypted. Whoever has root on the TV can read them. Use a password that you use nowhere else, and one that may only read if you never want to delete from the TV.

On a rooted TV Lantern asks the Homebrew Channel to run commands with root rights: to start its helper, to read and set the picture mode and the sound output, to turn the screen or the TV off, and to wake your computer. They are all in [`js/tv.js`](../js/tv.js). The helper itself gives up these rights when it starts.

On Google TV the settings are in the app's own storage, which other apps can't read and which is left out of Google's backup. The helper is part of the app there, ends with it, and answers only at an address with a long random word in it that is new at every start.

## In your network

The helper on the TV can only be reached from the TV, with two exceptions. After *Settings → Fill in by phone…* it shows a page to your home network on port 8767, for ten minutes at most, or until the form was sent. The page wants four digits that are on the TV's screen, closes after ten wrong ones, and never shows a password or key that is already stored. Like most things at home it isn't encrypted, so leave it alone in a network that you share with strangers.

The other one is the remote for the phone, on port 8768. It is off until you choose *Settings → Phone remote…*, and only open while Lantern is on the screen. Its address contains a long random key; without it there is no answer. With it one can see the names and pictures of your titles, start and stop them press the arrows of the remote, and type into the text field that is chosen on the TV. The phone sees what is in that field, for example the address of your server, but never a password or a key: it only hears that there is one. What you type goes to the TV over plain http, like everything in your home network. If an address was changed from the phone, Lantern asks for the password again before it saves. The phone loads the posters from TMDB. *Switch it off* throws the key away.

The helper on a computer can be reached by every device in your home network, without a password. It gets the addresses of your films from the TV, with the login in them, and it can show your history and the calendar of what you follow. Don't open its port to the internet.
