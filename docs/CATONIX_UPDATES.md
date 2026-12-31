# CATONIX: updates from volvisionmods.com

The app checks volvisionmods.com for a newer version the same way the Tekken 6 port does
(`android/java/io/github/petexy/goldenfist/VolvisionUpdateChannel.java`, copied from the Tekken 6 port):

- When the launcher opens, it asks quietly and shows a popup only when the site has a newer version.
- Home > Check for updates always answers: a newer version, up to date, or could not check.

The game page's id is not built into the app. The app asks CATONIX Online (`GET /wiiu/volvision`, which reads the
Worker variable `WIIU_VOLVISION_ID`) and remembers the last id it got, so the page can be made after a build is out.
Until the variable is set, Check for updates says that updates are posted on volvisionmods.com.

## Publishing an update

1. Raise `RELEASE` in `VolvisionUpdateChannel.java` (1.0, then 1.1, ...) and build.
2. Upload the APK to the game page on volvisionmods.com, and set its latest version to the same number (no "v")
   and its What's new.
3. Once only: set the Worker variable `WIIU_VOLVISION_ID` to the game page's id (the part after `/game/` in its
   address) in Cloudflare (Workers > ttt2-online > Settings > Variables), and deploy the server
   (`gh workflow run catonix-server.yml -f deploy=deploy`).

`/t6/volvision` (Worker variable `T6_VOLVISION_ID`) serves the Tekken 6 port's page id the same way.

## The dots on what is new

After an update the launcher marks what it added with a small dot (`launcher/model/whats_new.h`): on Home's row and the
tab, on the Settings section, and on the item. Each goes once what it is on was opened (`launcher.ini`, `news_seen`); a
first install has none. For the next update, add its new things to `kNewThings` under a line of their own and keep the
older ones, for players who skip a version.

## 1.1, from the public build 20 (1.0)

- Same package and signing certificate (cda1d68e...), a higher versionCode (1100 for build 20): Android installs it over
  the old one and keeps the app's files (game, saves, fighters, settings).
- Home shows UPDATE. The game's compiled code is linked again, not compiled: this version's `ttt2-build` takes the
  compile key build 20 wrote (05403ee41bfc, as in a player's build.log), and cafe-recomp is the same file. About ten
  seconds of checking and linking there; "about a minute" is what the app says.
- A first build that build 20 left unfinished goes on (`BuildService.SAME_COMPILE`).
- Settings are read as they were. One is changed on purpose, once: shaders in the background goes on
  (`display_settings.cpp`), since "off" was only the old default.

What's new, for the game page:

> New fighters: Gon, Gun Jack and Julia, made from your own Tekken 3 disc image, and CATONIX the cat. Online (beta).
> Fixes for crashes, speed and wrong pictures. After installing, open the app and tap UPDATE: about a minute. Your game,
> settings and fighters stay.
