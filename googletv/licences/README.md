# What is inside the app for Google TV

Lantern's own code is under the [MIT licence](../../LICENSE). The finished app also contains:

| What | Where it comes from | Licence |
|---|---|---|
| Decoders for DTS, TrueHD and other sound from FFmpeg 6.0.2, in the build of the Jellyfin project | [jellyfin-androidx-media 1.9.0+1](https://github.com/jellyfin/jellyfin-androidx-media/tree/v1.9.0+1) with [this FFmpeg](https://github.com/FFmpeg/FFmpeg/tree/37c90f55d8b6c3948c79449b04755527b4ae1351) | [GPL 3.0](GPL-3.0.txt) |
| Media3 1.9.5 (Android's player) and other parts of AndroidX | [androidx/media](https://github.com/androidx/media), [androidx/androidx](https://github.com/androidx/androidx) | [Apache 2.0](Apache-2.0.txt) |
| Kotlin, Guava, JSpecify and annotations by JetBrains | [JetBrains/kotlin](https://github.com/JetBrains/kotlin), [google/guava](https://github.com/google/guava), [jspecify/jspecify](https://github.com/jspecify/jspecify), [JetBrains/java-annotations](https://github.com/JetBrains/java-annotations) | [Apache 2.0](Apache-2.0.txt) |
| Chaquopy 17.2.0, which runs Python in an Android app | [chaquo/chaquopy](https://github.com/chaquo/chaquopy) | [MIT](Chaquopy.txt) |
| Python 3.11.17 | [python/cpython](https://github.com/python/cpython/tree/v3.11.17) | [PSF licence](Python.txt) |
| in it: OpenSSL (Apache 2.0), SQLite (public domain), libffi (MIT), bzip2 and xz (both free to use) | [openssl.org](https://www.openssl.org), [sqlite.org](https://www.sqlite.org), [libffi](https://github.com/libffi/libffi), [bzip2](https://sourceware.org/bzip2/), [xz](https://tukaani.org/xz/) | see there |

One thing in it is not as it came: since 29 December 2026, building the app changes a single instruction in the 32-bit half of FFmpeg's library, so that TrueHD is decoded by FFmpeg's general code there and not by its special code for ARM, which can crash. Where and how is in [app/build.gradle.kts](../app/build.gradle.kts).

Because of the first line the finished app as a whole may only be passed on under the GPL 3.0. Its source is this repository, at the tag of the release, together with the addresses in the table; how to build it is in [docs/GOOGLETV.md](../../docs/GOOGLETV.md#build-it).
