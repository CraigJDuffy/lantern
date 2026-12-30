# Changes

App and helper belong together: when you update one, update the other as well.

## Google TV 1.1.0 – also for the Chromecast with Google TV

* The screen changes to the film's own picture rate first, and the film starts after that. Its decoder is told the rate as well, so that it hands out the pictures evenly.
* Films with Dolby Vision and HDR10+ go to a TV without Dolby Vision as HDR10+.
* If the picture stands still, Lantern begins once more at the same place by itself, the second time without Dolby Vision. Sound that can't be passed on at first gets a second try before Lantern decodes it itself.
* After three hours without a button a box asks before the next episode.
* A film that is larger than the decoder can take gets a message that says so.
* Less memory, lists that stop when you let the button go, and no pause after closing the keyboard.
* Fixed: sound in FLAC with very large pieces was silent; a damaged piece of TrueHD could end the app on devices with 32 bits; and so could, now and then, a film that the decoder refuses, on all of them.

## Google TV 1.0.0 – a version of its own

Lantern for TVs with Google TV. What is different there, and how to install it: [docs/GOOGLETV.md](docs/GOOGLETV.md).

## 1.0.1

* *Coming Up* stays on the home screen when the library is empty.
* What you follow is also saved on the helper while the library is empty.

## 1.0.0 – the first public version

What it can do is in the [README](README.md).
