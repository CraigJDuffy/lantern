#!/bin/sh
# Builds Lantern for Google TV and puts Lantern-<version>-googletv.apk next to this folder.
#
# Needed: a JDK (17 or newer), Gradle 9, and Android's SDK with "platforms;android-36" and "build-tools;36.0.0"; ANDROID_HOME has to say where it is.
#
# A TV takes an update only from the one who signed the version before it. The key for that is looked for in ~/.lantern-signing/key.properties, or in the file that LANTERN_SIGNING names:
#   file=/path/to/keystore.p12
#   password=…
#   alias=lantern
# Without a key this makes the debug version. It does the same, but is bigger, and an update has to be built on the same computer.
cd "$(dirname "$0")" || exit 1
command -v gradle > /dev/null || { echo "Gradle isn't installed, or not in the PATH" >&2; exit 1; }
[ -d "$ANDROID_HOME/platforms" ] || { echo "ANDROID_HOME has to be the folder of Android's SDK" >&2; exit 1; }
if [ -f "${LANTERN_SIGNING:-$HOME/.lantern-signing/key.properties}" ]; then kind=release; task=assembleRelease; else kind=debug; task=assembleDebug; echo "no key: this will be the debug version"; fi
gradle --console=plain -q "$task" || exit 1
out="../Lantern-$(cat VERSION)-googletv.apk"
cp "app/build/outputs/apk/$kind/app-$kind.apk" "$out" && echo "built $(basename "$out")"
