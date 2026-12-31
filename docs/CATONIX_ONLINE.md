# CATONIX Online for the Wii U game (plan, 2026-12-21)

Goal: real 1 vs 1 online between two phones, each player on their own fighter, with no paid server.

## Design
- The game's own online code (Nintendo's NEX 3.0.1 library, linked into the game; game server ID 0x10100600,
  access key 0f037f64) stays as it is. The runtime answers everything around it:
  - nn_ac: connected. nn_act: a network account with a stable player ID per phone, and AcquireNexServiceToken
    returning a token for an in-app server address.
  - nsysnet: a virtual network inside the app. Datagrams to the in-app server addresses go to an in-process NEX
    server; datagrams to another player's virtual address go through CATONIX Online's WebSocket relay (as
    Tekken 6's /t6/net does), so mobile data and home routers need no open ports.
- The in-process NEX server (C++): PRUDP v1, Kerberos ticket granting, secure connection, match making,
  matchmake extension, NAT traversal (answered as "direct"), ranking (empty), DataStore (refused at first).
  Ported from kinnay's NintendoClients (MIT, notice in the APK's NOTICE.txt). Pretendo's and Protarium's
  servers (AGPL-3) are read only as a guide to what the game asks; no code is taken from them.
- Rooms: the in-app server publishes and searches rooms through a CATONIX Online Worker. A separate Worker
  (ttt2wiiu) is preferred so the live Tekken 6 and Xbox Tekken Tag 2 online are never touched.

## Stages (one APK each; each stage keeps offline play as it is, online is a Settings switch, off by default)
1. Probe: the game's ONLINE menu reaches the in-app server; login and every call the game makes are logged.
2. Matchmaking + relay: two phones see each other's room and start a match.
3. Polish: names, leaving, rematch, errors shown in the launcher.

## PRUDP signatures (found in build 7's test, fixed in build 8)
The game opens with PRUDP minor version 0, which signs the old way: CONNECT and its acknowledgement carry no
connection signature in the HMAC, and every later packet uses the server's SYN/ACK connection signature. Build 7's
server signed its CONNECT acknowledgement the new way, so the game never accepted it and kept resending CONNECT
("Communicating..."). The server now picks the style from the SYN's minor version (0 and 1: old), checks signatures
over the bytes as received, and logs the first handshakes in hex. The rule was read from the behaviour of Pretendo's
nex-go (its LegacyConnectionSignature setting, which Protarium turns on for this game); no code was taken.

## Risks
- The game's calls are inferred (Protarium: untested on hardware); stage 1 shows the real list.
- Fights at under 60 fps may stutter or drop; the relay adds Cloudflare's round trip.
- Durable Objects free quota is shared with the live online (90% on 2026-12-19).

## Stage 2: other phones (build 18)
- Server: the ttt2-online Worker (server/). Its Hub Durable Object, the Xbox 360 version's lobby until 2026-12-22,
  now holds the Wii U rooms and relays matches (/wiiu/net, WebSocket Hibernation API); /ws and /info tell the Xbox 360
  version's game that its online has ended. Tekken 6 (/t6/...) is the live code, unchanged (server/src/t6.js).
  Deployed by hand: Actions > CATONIX Online server > Run workflow, deploy = "deploy" (secret CLOUDFLARE_API_TOKEN).
- App: CloudNet.java keeps the WebSocket while the game runs (Online on); cloud.cpp is its native side.
  AutoMatchmake asks the server first: another phone's room is joined (its structure, key, host station URL; the
  host's game gets NotificationEvent 3001), else the game's own room is made and published. Leaving sends 3008 to
  the host; RequestProbeInitiation(Ext) reaches the target phone's game as InitiateProbe. Datagrams to 10.79.x.y
  (another phone) go through the relay with their ports; session IDs carry the phone's address.
- Tests: tests/catonix_online/two_phones.py (two phones' servers and games, with a stand-in server and with the
  real server code through server/test/stdio_bridge.mjs), server/test/wiiu.test.mjs.
- Not known until two phones try: whether the game's own peer-to-peer connection (after the join) needs more
  than the relay and InitiateProbe; the relay's delay in a fight.

## Build 22, after the first match between two phones (2026-12-23)
What the two videos and the log showed: the room was found and both came to the first round, but each phone had its
own added fighter against "Paul" (a dark soldier: ZAKO B), the way through the server took 344 to 371 ms there and
back, and the title ended the match ("Connection was lost with opponent").
- The fighters: the title sends an id of its own 63 and caps an added fighter's at 62, ZAKO B. The phones now tell each
  other their picks beside it ("to <vip> fighters ...", title/online_match.h; roster.cpp puts them in the match): code,
  name, costume, donor, and for each fighter picked whether they have it and a print of its files. No list of fighters
  is involved: any pack works, also a player's own, at any place of the roster, among up to 128. The prints leave out
  both phones' places, which the files name; the same files give the same print. A fighter only one phone has, or of
  other files (two packs with one code), is its donor on both, and a notice names it. Nothing of a pack is sent. A
  match that loads before the phones have told each other all of it has the donor too, for that match. The name is
  character.ini's `name`, else that of the importer's first line. Rooms of more than two: not planned.
- The way: os/direct.cpp, the Tekken 6 port's link straight between two phones by UDP (addresses told through the
  server, asked of stun.cloudflare.com and stun.l.google.com); the relay carries whatever that does not. Each player's
  phone learns the other's internet address by it. TTT2_ONLINE_DIRECT=0 turns it off.
- Online keeps the game's own input delay (2 frames; offline the port has 0), and no team transforms by game.ini.
- The names are the players' (nn_act's account id), not "TTT2Player".
- The log: "match: mode kind ..." whenever a match's places change, "fighters: ...", "direct: ...", "input delay: ...".
- The title's own picture width: it times its GPU and narrows its scene; on phones it is told of a GPU in time
  (gpu/command_processor.cpp, TTT2_GAME_WIDTH=1 for the real times), as the scale (gpu/vulkan/picture_scale.h) sees to it.
- "THE GAME STANDS STILL" in the log: no new picture for 8 s, then what each of the title's threads waits for. In the
  first whole match (original fighters) the winner's phone (Mali-G615) stopped a second after YOU WIN with nothing in its
  log, and the loser's waited at "Communicating". The cause is not known.
- Not proven without two phones: that the title takes the fighter from these places in time, and that the fight stays
  the same on both to its end.
- Ready, not deployed: the rooms' Durable Object in Asia (one line in server/src/index.js, locationHint "apac").

## Online (beta), for everyone

On until the player turns it off (Settings > Launcher > Online (beta); `kOnlineDefault`, `GameActivity.ONLINE_DEFAULT`).
The launcher says two things before the first game with it on, and in Settings:
- A match runs at the speed of the slower phone (seen in both phones' logs: the game's own online keeps them in step).
- The other player could find out the phone's IP address: the phones tell each other their addresses through the server
  to link directly (`direct.cpp`, SendHello), also when the server then carries the match. The server sees it as every
  website does; `server/src/wiiu.js` neither passes it on nor keeps it. The logs name neither an address nor a player
  (the kind of address alone, and each phone's address on the game's own network).

### Connected only in Online

The connection to the server is made when the player opens the game's Online, not as the game starts (`cloud_wanted`,
nex_server.cpp; `CloudNet.nativeWanted`). The game's own sign-in cannot be the sign for it: it signs in to the server
inside the app as it starts, Online or not (every player log has it within seconds). The sign is the title's mode
(`roster.cpp`, `kOnlineKinds`): the fighter select of Online comes 30 to 60 seconds before the first search in the logs of
2026-12-23 and 24. The connection stays while there is a search or a room, and a minute after Online is left, so the next
search finds it there. A search made without a connection waits for it, 5 seconds at most, and is asked again when the
connection breaks before its answer. A game program from before this (up to build 27) is connected all the time, as it was.
Tests: `two_phones.py`, phones E and F: offline, a match started, lost, left and opened again, a search cut off, no network.

### Only the same game meets

The two games run in step, so both phones need the same game program. The server compares a room's mode exactly and
hands it on to nobody, so the mode sent there carries the program's version above the game's own number
(`nex_server.cpp`, `version_tag`: a digest of the kit the installed game was built from, `TTT2_GAME_KIT`, set by
`GameActivity` from the game's own record, so it is right too when the old game is played before an update). No server
change. Games from before this (up to build 27) and games of another version are not matched with it, either way round:
each hosts its own room. A search that asks for any mode ("*") would still find every version; the game's logs show none.
Test: `tests/catonix_online/two_phones.py`, phones C and D.

### The server's address

`CloudNet.SERVER` is the only place that names it (the update check and the workflow's live check read it there). It is
online.catonix.in, a custom domain of the ttt2-online Worker (server/wrangler.toml `routes`), from the build with the
guest fighters on. The Worker's workers.dev address stays on (`workers_dev = true`): the apps from before, and the
Tekken 6 port, still use it.

### How many players the server takes (estimate, 2026-12-24; not load tested)

Cloudflare's free plan, limits as published (developers.cloudflare.com, Workers and Durable Objects pricing and limits):
100,000 Worker requests a day; for Durable Objects 100,000 requests and 13,000 GB-s a day; WebSocket messages count 20 to
1; reset at 00:00 UTC (5:30 in India). The account's limits are shared with Tekken 6. Nothing is charged when one is
reached: online stops until the reset.

- The app's start: 1 Worker request for its update check. Opening Online: 1 request of each kind. Requests alone: tens of
  thousands of starts a day.
- Waiting in Online: "ping" every second is answered without waking the object and adds no time. The pricing page says such answers
  "will not be charged", in the footnote on time; whether the 20 to 1 request count still has them is not said clearly. If
  it has, one player costs 180 requests an hour in Online, and 100,000 are gone after about 550 player-hours a day there.
  To see in the dashboard: Workers & Pages > ttt2-online > the Hub object's requests.
- A match linked straight between the phones: a handful of messages.
- A match through the server: about 33 packets a second from each phone (player logs of 2026-12-23), so about 12,000
  requests an hour: about 8 hours of such matches a day for everyone together. At one time: Cloudflare gives 1,000 messages
  a second as one object's soft limit, about 15 such matches.
- Time: one object awake all day is 11,059 GB-s, so the Hub alone cannot reach 13,000. Tekken 6's object does not sleep
  while a player is connected (`t6.js`, `accept()`): awake all day it leaves the Hub about 4 hours awake. Cloudflare
  mailed "90 % of the daily limit" on 2026-12-18, 19 and 21, before the Hub slept.
- Connections: at most 32,768 to one object. A search reads every connected phone's entry: 2 ms for 1,000 and 22 ms for
  10,000 phones with this code in Node here.

What would raise it, cheapest first (none done): let Tekken 6's object sleep too (written on the branch `t6-sleep`, not
deployed); ping less often outside a match; the paid plan, 5 US dollars a month, with 1 million requests and 400,000 GB-s a month in it and more at 0.15 dollars a
million requests.
