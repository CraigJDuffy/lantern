# Lantern for Google TV

The same library, the same menus and the same history, as an app for TVs with Google TV or Android TV and for boxes such as the Chromecast with Google TV. It is a build of its own, with its own version number, made from [`googletv/`](../googletv/build.sh) in this repository. The version for LG doesn't change because of it.

So far it has only run on Google's virtual TV, not on a real TV or Chromecast. What that couldn't show is marked with ◦ below.

## What you need

* **Android 9 or newer**, which every TV with Google TV has, and both models of the Chromecast with Google TV, 4K and HD. (The Chromecasts without a remote can't run apps.)
* **A WebDAV server** ([tips](SERVER.md)) and, for posters and descriptions, **a free [TMDB key](https://www.themoviedb.org/settings/api)**.

No root, and for playing no computer either.

## Install

Google's store doesn't have Lantern. Download [Lantern-1.1.0-googletv.apk](https://github.com/craigjduffy/lantern/releases/download/googletv-v1.1.0/Lantern-1.1.0-googletv.apk) and put it on the TV from a computer in the same network: Windows, macOS or Linux, with `adb` from Google's [platform tools](https://developer.android.com/tools/releases/platform-tools).

1. On the TV: *Settings → System → About*, and press OK seven times on *Android TV OS build*. Now there is *Settings → System → Developer options*.
2. Connect the computer. Which of the two ways it is, *Developer options* shows:

   **Wireless debugging**, as on a Chromecast with Google TV: switch it on, open it, and choose *Pair device with pairing code*. Enter the address with its number behind the colon, and then the code:

   ```bash
   adb pair TV_ADDRESS:PORT
   ```

   Then connect to the address on the page *Wireless debugging* itself. The number behind the colon is another one there, and a new one after every restart:

   ```bash
   adb connect TV_ADDRESS:PORT
   ```

   **USB debugging**, *ADB debugging* or *Network debugging*, as on many TVs: switch it on, take the TV's address from *Settings → Network & Internet*, and choose *Allow* when the TV asks:

   ```bash
   adb connect TV_ADDRESS
   ```
3. In the folder with the file:

   ```bash
   adb install -r Lantern-1.1.0-googletv.apk
   ```
4. Switch debugging off again.

**Without a computer:** get the file onto the TV with an app from its Play Store, such as *Downloader*, which takes the address of the file, or *Send files to TV*. Then open it there, and allow that app to install others when the TV asks.

Lantern is then under *Apps*. It starts with its settings: *Fill in by phone…* shows a code for the phone's camera, so that nothing has to be typed with the remote. What the fields mean is in [INSTALL.md](INSTALL.md#first-start).

A new version goes over the old one in the same way; settings and history stay. Removing the app removes them.

## What is different from the LG

**The picture** ◦ goes to the device's own decoder in 4K, HDR10, HDR10+, HLG and Dolby Vision, whichever of these it and the TV have. Dolby Vision from a UHD Blu-ray (profile 7) is shown as HDR10, because hardly any device can decode it. If the TV has no Dolby Vision, the film goes there as HDR10 or HDR10+.

**Films run at their own 24 pictures a second** ◦ if the settings allow it (Android 12 or newer). Without that they judder a little.

* On a Chromecast: *Settings → Display & Sound → Match content frame rate → Non-seamless*. The TV then goes dark for two or three seconds before a film, and Lantern starts the film after that, so that nothing of it is missed.
* On a TV: *Settings → Display & Sound → Advanced display settings → Match content frame rate → Always*.

**The sound** goes to the TV, soundbar or receiver as it is, if that says it can take it ◦, Dolby Atmos included. What it can't, Lantern decodes itself: also DTS, DTS-HD and TrueHD, for which the LG needs the helper. A Chromecast passes on Dolby Digital and Dolby Digital Plus, with Atmos, but never DTS or TrueHD, so those always arrive decoded. If a soundbar stays silent, *Settings → Surround sound: Decoded here* helps.

**On a Chromecast** there are two more things to know. The HD model has a decoder for up to 1080p: it can't play films in 4K, and Lantern says so. And a box can't tell whether the TV is still on, so after three hours without a button Lantern asks before it begins the next episode.

**Buttons.** Remotes for Google TV have no coloured buttons. Instead, hold OK down: during a film for *What did they say?*, on an episode to mark it watched or to delete it. Buttons for pause, next and channels work if there are any, and so does “Hey Google, pause” ◦.

**Continue Watching** is also in the row of that name on the TV's own home screen ◦.

**Not there**, because Google TV doesn't let apps do it: a picture mode for each title, choosing the sound output, switching the TV off. The sleep timer stops the film and leaves Lantern; the TV then goes to sleep by itself.

**With [the helper](HELPER.md) on a computer** there are also preview pictures while seeking, *Skip intro* for episodes that no database knows, the actors in a scene, and a history that is shared with your other TVs: enter the same *Sync profile* on all of them.

## Build it

With a JDK (17 or newer), Gradle 9 and Android's SDK (`platforms;android-36`, `build-tools;36.0.0`):

```bash
googletv/build.sh
```

The first time it fetches its libraries and tools, about 350 MB. The finished app has to be signed with a key of your own; the script says where it looks for it. The pages in `index.html`, `js/` and `css/` and the helper in `transcoder/` are shared with the LG version. What is different for Google TV is in `googletv/web/`, and the player in `googletv/app/`.

## Licence

Lantern's own code is under the [MIT licence](../LICENSE). The finished app also contains FFmpeg's decoders for DTS and TrueHD, and because of them it may only be passed on as a whole under the [GPL 3.0](../googletv/licences/GPL-3.0.txt), together with its source, which is this repository. [Everything else that is inside, and its licences](../googletv/licences/README.md)
