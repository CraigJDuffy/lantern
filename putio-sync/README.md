# put.io → ffmpeg → put.io watcher

Watches `webdav.put.io/Incoming`, and for each video with sound the LG TV can't play (DTS / TrueHD) it downloads the file,
copies the video untouched, converts the audio to E-AC3 (or keeps an existing E-AC3/AC3/AAC track), and uploads the result to
`Converted/` (same sub-folders, `.mkv`). Originals are never touched.

A file is converted if the TV can't play its first sound track, or the English one Lantern starts with. In the copy that track comes first;
unplayable tracks are left out when there is a playable one in the same language (a commentary doesn't count). Files that are already
compatible stay in `Incoming/` (put.io doesn't allow copies on its side; set `"compatible": "copy"` to duplicate them by download + upload).

Broken downloads and uploads carry on where they stopped, also after a restart of the Mac. If put.io can't be reached the watcher waits
and tries again; that doesn't count as a failed attempt.

1. `brew install ffmpeg`
2. `./install.sh` → creates `~/.lantern-putio/config.json`; put your put.io username + password in it (use an OAuth token as the
   password if you've enabled 2FA), then run `./install.sh` again.
3. Optional check first: `python3 ~/.lantern-putio/putio_sync.py --selftest` (tests login, listing and upload permission).
4. Log: `tail -f ~/.lantern-putio/sync.log`. Needs free disk space of about 2× the largest file in `work_dir`.
   Python: Homebrew's if there is one, otherwise the one from Apple's developer tools (see `../start-python.sh`).

In Lantern: Settings → Library folder(s) → `Converted, Incoming` (order = priority; when a title exists in both, the converted version wins).

## Uploads need a put.io API token
put.io's WebDAV can list, move and delete but **cannot accept uploads**, so converted files are uploaded through put.io's API.
To get a token: put.io → Settings → "Developers" / https://app.put.io/oauth
→ create an app (any name; any callback URL such as http://localhost) → create an OAuth token for it → paste it as `"oauth_token"` in `~/.lantern-putio/config.json`.
It counts as soon as the file is saved. If put.io stops accepting it, Lantern's home screen and the status page say so.

## Status & retry
The helper's status page (`http://<mac>:8765/status`) shows what the watcher is doing right now (download / convert / upload progress), recent conversions and any failed files, with **Retry** and **Clear** buttons. Failed files are retried 3 times automatically; Retry resets that counter. The page can also stop and start the watcher.

## Damaged files

Every new file is looked over once: does it open, is all of it there, and do a few spots in it play? If not, the TV says so in the yellow line on its home screen, and the status page lists the file with *Retry* and *Clear*. Nothing is deleted. Files that were there before are looked over bit by bit, whenever there is nothing else to do.
