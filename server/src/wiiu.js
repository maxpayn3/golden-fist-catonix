// Tekken Tag Tournament 2, Wii U version (CATONIX): the room list and the match relay.
//
// Each phone keeps one WebSocket (/wiiu/net?vip=0a4fXXXX&name=..&run=..). Its address on the game's virtual network
// (10.79.x.y, as 8 hex digits) is its tag; what the server knows of it (and of the room it hosts) is the socket's
// attachment, so nothing is lost when the object hibernates and nothing is kept when the phone goes.
//
// Binary messages: the game's datagrams to other phones, each [u16 length][dst address 4][src port 2][dst port 2]
// [payload] (length = 8 + payload, big-endian), passed on as [u16 length][src address 4][dst port 2][src port 2]
// [payload] (the layout the Tekken 6 relay uses).
// Text lines (words split by spaces; free text is hex):
//   ping                         -> pong (answered without waking the object)
//   host <gid> <owner> <mode> <attribs,> <max> <filled> <key hex> <session hex> <station hex> <name hex>
//                                   the room this phone hosts, as it is now
//   unhost                          it hosts none
//   find <q> <criteria>|...         -> found <q> <vip> <gid> <owner> <key> <session> <station> <name>, or found <q> -
//                                   criteria: <mode>:<attrib>,<attrib>,... ("*" any, "a~b" a range)
//   to <vip> <words>...             -> from <sender vip> <words>... on that phone's socket

const kMaxPayload = 1400;
const kMaxMessage = 64 << 10;
const kMaxLine = 4096;
const kMaxSession = 1200;  // bytes of a room's session (a TTT2 room's: 361)
const kMaxStation = 400;
const kMatchedAttribs = 3;  // the attributes a search compares (the rest differ between a room and its search)

export const XboxEndedText =
  "Online for the Xbox 360 version of Tekken Tag Tournament 2 has ended. Offline play is not affected. CATONIX Online now runs the Wii U version.";

// The Xbox 360 version's client protocol (its src/wire.js): an Error frame, code Maintenance.
export const xboxEnded = {
  info: {
    name: "CATONIX Online",
    region: "asia",
    motd: XboxEndedText,
    protocols: ["ttt2-port-13-rollback"],
    players: 0,
    maxPlayers: 0,
    sessions: 0,
    ended: true
  },
  frame() {
    const text = new TextEncoder().encode(XboxEndedText);
    const payload = new Uint8Array(4 + 2 + text.length);
    const v = new DataView(payload.buffer);
    v.setUint32(0, 9, true);  // Err.Maintenance
    v.setUint16(4, text.length, true);
    payload.set(text, 6);
    const out = new Uint8Array(5 + payload.length);
    new DataView(out.buffer).setUint32(0, 1 + payload.length, true);
    out[4] = 102;  // T.Error
    out.set(payload, 5);
    return out;
  }
};

const hexRe = /^[0-9a-f]*$/;
function hexOk(s, max) {
  return typeof s === "string" && s.length % 2 === 0 && s.length <= max * 2 && hexRe.test(s);
}
function u32(s) {
  return /^[0-9]{1,10}$/.test(s) ? Number(s) >>> 0 : null;
}

// one attribute's criterion: "*" or "" any, "a~b" a range, else the number
export function attribMatches(want, have) {
  if (want === undefined || want === "*" || want === "") return true;
  if (want.includes("~")) {
    const [lo, hi] = want.split("~").map((x) => (x === "" ? NaN : Number(x)));
    return (isNaN(lo) || have >= lo) && (isNaN(hi) || have <= hi);
  }
  return Number(want) === have;
}
export function criterionMatches(crit, s) {
  const [mode, attribs = ""] = crit.split(":");
  if (mode !== "*" && mode !== "" && Number(mode) !== s.mode) return false;
  const a = attribs.split(",");
  for (let i = 0; i < kMatchedAttribs && i < a.length; i++)
    if (!attribMatches(a[i], s.attribs[i] ?? 0)) return false;
  return true;
}

export class WiiuCore {
  // ctx: the Durable Object's state (acceptWebSocket, getWebSockets); now: the clock
  constructor(ctx, now = () => Date.now()) {
    this.ctx = ctx;
    this.now = now;
  }
  static goodVip(v) {
    return /^0a4f[0-9a-f]{4}$/.test(v) && v !== "0a4f0000" && v !== "0a4f0001" && v !== "0a4f0002";
  }
  att(ws) {
    try {
      return ws.deserializeAttachment() || null;
    } catch {
      return null;
    }
  }
  save(ws, a) {
    try {
      ws.serializeAttachment(a);
    } catch {
    }
  }
  open(ws, vip, name, run) {
    for (const old of this.ctx.getWebSockets("v:" + vip)) {
      try {
        old.close(1000, "replaced");
      } catch {
      }
    }
    this.ctx.acceptWebSocket(ws, ["w", "v:" + vip]);
    this.save(ws, {
      vip,
      name: String(name).slice(0, 20).replace(/[^\x20-\x7e]/g, ""),
      run: String(run).slice(0, 32),
      at: this.now(),
      s: null
    });
  }
  socketOf(vip, except) {
    for (const ws of this.ctx.getWebSockets("v:" + vip)) if (ws !== except) return ws;
    return null;
  }
  closed(ws) {
    const a = this.att(ws);
    if (a && a.s) {
      a.s = null;
      this.save(ws, a);
    }
  }
  message(ws, m) {
    const a = this.att(ws);
    if (!a) return;
    if (typeof m === "string") {
      if (m.length > kMaxLine) return;
      if (m === "ping") return this.send(ws, "pong");
      return this.line(ws, a, m);
    }
    const bytes = m instanceof Uint8Array ? m : new Uint8Array(m);
    if (bytes.length > kMaxMessage) return;
    this.relay(a.vip, bytes, ws);
  }
  send(ws, data) {
    try {
      ws.send(data);
    } catch {
    }
  }
  relay(vip, bytes, from) {
    const src = new Uint8Array(4);
    for (let i = 0; i < 4; i++) src[i] = parseInt(vip.substr(i * 2, 2), 16);
    const out = new Map();
    for (let at = 0; at + 10 <= bytes.length; ) {
      const len = bytes[at] << 8 | bytes[at + 1];
      if (len < 8 || len - 8 > kMaxPayload || at + 2 + len > bytes.length) break;
      let dst = "";
      for (let i = 0; i < 4; i++) dst += bytes[at + 2 + i].toString(16).padStart(2, "0");
      const f = new Uint8Array(2 + len);
      f[0] = bytes[at];
      f[1] = bytes[at + 1];
      f.set(src, 2);
      f[6] = bytes[at + 8];
      f[7] = bytes[at + 9];
      f[8] = bytes[at + 6];
      f[9] = bytes[at + 7];
      f.set(bytes.subarray(at + 10, at + 2 + len), 10);
      if (!out.has(dst)) out.set(dst, []);
      out.get(dst).push(f);
      at += 2 + len;
    }
    for (const [dst, frames] of out) {
      if (dst === vip) continue;
      const to = this.socketOf(dst, from);
      if (!to) continue;
      let n = 0;
      for (const f of frames) n += f.length;
      const msg = new Uint8Array(n);
      let o = 0;
      for (const f of frames) {
        msg.set(f, o);
        o += f.length;
      }
      this.send(to, msg);
    }
  }
  line(ws, a, text) {
    const w = text.split(" ");
    switch (w[0]) {
      case "host": {
        const [, gid, owner, mode, attribs, max, filled, key, session, station, name] = w;
        const s = {
          gid: u32(gid), owner: u32(owner), mode: u32(mode), max: u32(max), filled: u32(filled),
          attribs: (attribs || "").split(",").filter((x) => x !== "").map((x) => u32(x)),
          key, session, station, name: name || ""
        };
        if (s.gid === null || s.owner === null || s.mode === null || s.max === null || s.filled === null ||
            s.attribs.length > 16 || s.attribs.some((x) => x === null) || !hexOk(key, 64) || !hexOk(session, kMaxSession) ||
            !hexOk(station, kMaxStation) || !hexOk(s.name, 40))
          return this.send(ws, "error host");
        s.at = a.s && a.s.gid === s.gid ? a.s.at : this.now();
        a.s = s;
        this.save(ws, a);
        return;
      }
      case "unhost":
        if (a.s) {
          a.s = null;
          this.save(ws, a);
        }
        return;
      case "find": {
        const q = (w[1] || "").slice(0, 16);
        const crits = (w[2] || "*").split("|").slice(0, 8);
        let best = null, bestVip = "";
        for (const other of this.ctx.getWebSockets("w")) {
          if (other === ws) continue;
          const o = this.att(other);
          if (!o || !o.s || o.vip === a.vip || o.s.filled >= o.s.max) continue;
          if (!crits.some((c) => criterionMatches(c, o.s))) continue;
          if (!best || o.s.at < best.at) {
            best = o.s;
            bestVip = o.vip;
          }
        }
        if (!best) return this.send(ws, `found ${q} -`);
        return this.send(ws, `found ${q} ${bestVip} ${best.gid} ${best.owner} ${best.key} ${best.session} ${best.station} ${best.name}`);
      }
      case "to": {
        const dst = w[1] || "";
        if (!WiiuCore.goodVip(dst) || dst === a.vip) return;
        const to = this.socketOf(dst, ws);
        if (!to) return this.send(ws, `nobody ${dst}`);
        return this.send(to, `from ${a.vip} ${w.slice(2).join(" ")}`);
      }
      default:
        return;
    }
  }
  info() {
    let players = 0, rooms = 0;
    for (const ws of this.ctx.getWebSockets("w")) {
      players++;
      const a = this.att(ws);
      if (a && a.s) rooms++;
    }
    return { game: "Tekken Tag Tournament 2 (Wii U)", players, rooms };
  }
}
