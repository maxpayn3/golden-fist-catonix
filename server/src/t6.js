// Tekken 6 online (CATONIX). Copied unchanged from the ttt2-online Worker as it ran on 2026-12-22 (src/t6live.js and
// src/t6room.js of that bundle): the Wii U work must not change how Tekken 6 plays online.

var __defProp = Object.defineProperty;
var __name = (target, value) => __defProp(target, "name", { value, configurable: true });

// src/t6live.js
var kMaxSessions = 500;
var kMaxPayload = 1400;
var kHoldMs = 15e3;
var kHoldMessages = 256;
var LiveCore = class {
  static {
    __name(this, "LiveCore");
  }
  constructor(now = () => Date.now()) {
    this.now = now;
    this.peers = /* @__PURE__ */ new Map();
    this.sessions = /* @__PURE__ */ new Map();
    this.stats = { frames: 0, bytes: 0 };
  }
  // a phone's relay connection
  // run: a random id per app launch; a new launch's sessions replace the old launch's (left listed when an app is
  // closed without its relay closing), a reconnect of the same launch keeps them
  open(ws, vip, name, run = "") {
    const old = this.peers.get(vip);
    if (old && old.ws && old.ws !== ws) {
      try {
        old.ws.close(1e3, "replaced");
      } catch {
      }
    }
    if (!old || old.run !== run) {
      for (const [id, s] of this.sessions) if (s.vip === vip) this.sessions.delete(id);
    }
    const held = old && old.run === run ? old.held : [];
    this.peers.set(vip, { ws, name, run, since: this.now(), gone: 0, held: [] });
    for (const m of held) {
      try {
        ws.send(m);
      } catch {
      }
    }
  }
  // a dropped relay keeps the phone's place for kHoldMs (mobile networks and server restarts drop it briefly)
  close(ws, vip) {
    const p = this.peers.get(vip);
    if (!p || p.ws !== ws) return;
    p.ws = null;
    p.gone = this.now();
  }
  expire() {
    const now = this.now();
    for (const [vip, p] of this.peers) {
      if (p.ws || now - p.gone < kHoldMs) continue;
      this.peers.delete(vip);
      for (const [id, s] of this.sessions) if (s.vip === vip) this.sessions.delete(id);
    }
  }
  connected(vip) {
    const p = this.peers.get(vip);
    return !!p && (!!p.ws || this.now() - p.gone < kHoldMs);
  }
  // datagrams from vip: each goes to its destination's connection, with the sender's address
  relay(vip, bytes) {
    const src = hexBytes(vip);
    const out = /* @__PURE__ */ new Map();
    for (let at = 0; at + 10 <= bytes.length; ) {
      const len = bytes[at] << 8 | bytes[at + 1];
      if (len < 8 || len - 8 > kMaxPayload || at + 2 + len > bytes.length) break;
      const dst = toHex(bytes.subarray(at + 2, at + 6));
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
      const p = this.peers.get(dst);
      if (!p) continue;
      let n = 0;
      for (const f of frames) n += f.length;
      const msg = new Uint8Array(n);
      let o = 0;
      for (const f of frames) {
        msg.set(f, o);
        o += f.length;
      }
      if (!p.ws) {
        if (this.now() - p.gone < kHoldMs && p.held.length < kHoldMessages) p.held.push(msg);
        continue;
      }
      try {
        p.ws.send(msg);
      } catch {
      }
      this.stats.frames += frames.length;
      this.stats.bytes += n;
    }
  }
  // the session API: [status, body]
  request(method, path, query, body) {
    this.expire();
    if (method === "POST" && path === "/t6/live/create") {
      const b = body || {};
      if (!/^[0-9a-f]{16}$/.test(b.id || "") || !/^[0-9a-f]{8}$/.test(b.vip || "") || !/^[0-9a-f]{32}$/.test(b.key || ""))
        return [400, "bad session"];
      if (!this.connected(b.vip)) return [409, "relay not connected"];
      if (this.sessions.size >= kMaxSessions && !this.sessions.has(b.id)) return [503, "full"];
      const ctx = {}, props = {};
      for (const [k, v] of Object.entries(b.ctx || {})) if (/^\d+$/.test(k)) ctx[k] = Number(v) >>> 0;
      for (const [k, v] of Object.entries(b.props || {})) if (/^\d+$/.test(k) && /^[0-9a-f]{0,16}$/.test(v)) props[k] = v;
      this.sessions.set(b.id, {
        id: b.id,
        vip: b.vip,
        key: b.key,
        name: String(b.name || "PLAYER").slice(0, 20).replace(/[\r\n]/g, " "),
        flags: Number(b.flags) >>> 0,
        pub: Math.min(Number(b.pub) >>> 0, 16),
        priv: Math.min(Number(b.priv) >>> 0, 16),
        fpub: 1,
        fpriv: 0,
        ctx,
        props,
        ingame: false,
        at: this.now()
      });
      return [200, "ok"];
    }
    const s = body && body.id ? this.sessions.get(body.id) : null;
    if (method === "POST" && path === "/t6/live/delete") {
      if (body) this.sessions.delete(body.id);
      return [200, "ok"];
    }
    if (method === "POST" && path === "/t6/live/join") {
      if (s) s.fpub = Math.min(s.pub, s.fpub + (Number(body.n) || 1));
      return [200, "ok"];
    }
    if (method === "POST" && path === "/t6/live/leave") {
      if (s) s.fpub = Math.max(1, s.fpub - (Number(body.n) || 1));
      return [200, "ok"];
    }
    if (method === "POST" && path === "/t6/live/state") {
      if (s) s.ingame = !!body.ingame;
      return [200, "ok"];
    }
    if (method === "GET" && path === "/t6/live/get") {
      const g = this.sessions.get(query.get("id") || "");
      return g ? [200, g.vip] : [404, ""];
    }
    if (method === "GET" && path === "/t6/live/search") {
      const me = query.get("vip") || "";
      const lines = [];
      for (const x of this.sessions.values()) {
        if (x.vip === me || x.fpub >= x.pub || !this.connected(x.vip)) continue;
        lines.push(`S ${x.id} ${x.vip} ${x.key} ${x.pub} ${x.priv} ${x.fpub} ${x.fpriv} ${x.name}`);
        for (const [k, v] of Object.entries(x.ctx)) lines.push(`C ${k} ${v}`);
        for (const [k, v] of Object.entries(x.props)) lines.push(`P ${k} ${v}`);
        if (lines.length > 400) break;
      }
      return [200, lines.join("\n")];
    }
    return [404, "not found"];
  }
  info() {
    this.expire();
    return { players: this.peers.size, sessions: this.sessions.size, relayed: this.stats };
  }
};
function toHex(b) {
  let s = "";
  for (const x of b) s += x.toString(16).padStart(2, "0");
  return s;
}
__name(toHex, "toHex");
function hexBytes(h) {
  const b = new Uint8Array(h.length / 2);
  for (let i = 0; i < b.length; i++) b[i] = parseInt(h.substr(i * 2, 2), 16);
  return b;
}
__name(hexBytes, "hexBytes");

// src/t6room.js
var kMaxRooms = 200;
var kHostGraceMs = 2e4;
var T6Room = class {
  static {
    __name(this, "T6Room");
  }
  constructor(ctx, env) {
    this.ctx = ctx;
    this.rooms = /* @__PURE__ */ new Map();
    this.live = new LiveCore();
  }
  async liveFetch(request, url) {
    if (url.pathname === "/t6/net") {
      if (request.headers.get("Upgrade") !== "websocket") return new Response("Tekken 6 relay: connect from the game.", { status: 426 });
      const vip = url.searchParams.get("vip") || "";
      if (!/^f[0-9a-f]{7}$/.test(vip)) return new Response("bad address", { status: 400 });
      const name = (url.searchParams.get("name") || "").slice(0, 20);
      const pair = new WebSocketPair();
      const [client, server] = Object.values(pair);
      server.accept();
      try {
        server.binaryType = "arraybuffer";
      } catch {
      }
      this.live.open(server, vip, name, (url.searchParams.get("run") || "").slice(0, 32));
      server.addEventListener("message", (e) => {
        if (typeof e.data === "string") {
          if (e.data === "ping") {
            try {
              server.send("pong");
            } catch {
            }
          }
          return;
        }
        this.live.relay(vip, new Uint8Array(e.data));
      });
      const gone = /* @__PURE__ */ __name(() => this.live.close(server, vip), "gone");
      server.addEventListener("close", gone);
      server.addEventListener("error", gone);
      return new Response(null, { status: 101, webSocket: client });
    }
    if (url.pathname === "/t6/live/info") return Response.json(this.live.info());
    let body = null;
    if (request.method === "POST") {
      try {
        body = await request.json();
      } catch {
        body = null;
      }
    }
    const [status, text] = this.live.request(request.method, url.pathname, url.searchParams, body);
    return new Response(text, { status, headers: { "content-type": "text/plain" } });
  }
  list() {
    const now = Date.now();
    const rooms = [];
    for (const [code, r] of this.rooms) {
      if (!r.seats[0] && now - r.hostGone > kHostGraceMs) {
        this.close(code);
        continue;
      }
      rooms.push({
        code,
        name: r.name,
        host: r.names[0],
        locked: r.pass !== "",
        players: (r.seats[0] ? 1 : 0) + (r.seats[1] ? 1 : 0)
      });
    }
    return rooms;
  }
  close(code) {
    const r = this.rooms.get(code);
    if (!r) return;
    for (const ws of r.seats) if (ws) {
      try {
        ws.close(1e3, "room closed");
      } catch {
      }
    }
    this.rooms.delete(code);
  }
  async fetch(request) {
    const url = new URL(request.url);
    if (url.pathname === "/t6/net" || url.pathname.startsWith("/t6/live/")) return this.liveFetch(request, url);
    if (url.pathname === "/t6/rooms") return Response.json({ rooms: this.list() });
    if (request.headers.get("Upgrade") !== "websocket") return new Response("Tekken 6 room: connect from the game.", { status: 426 });
    const code = url.pathname.split("/").pop();
    const q = url.searchParams;
    const host = q.get("role") !== "join";
    const player = (q.get("player") || "PLAYER").slice(0, 20);
    const pass = (q.get("pass") || "").slice(0, 32);
    const pair = new WebSocketPair();
    const [client, server] = Object.values(pair);
    server.accept();
    try {
      server.binaryType = "arraybuffer";
    } catch {
    }
    const refuse = /* @__PURE__ */ __name((why) => {
      safeSend(server, why);
      try {
        server.close(1008, why);
      } catch {
      }
      return new Response(null, { status: 101, webSocket: client });
    }, "refuse");
    this.list();
    let r = this.rooms.get(code);
    let slot;
    if (host) {
      if (r && (r.seats[0] || r.pass !== pass)) return refuse("taken");
      if (!r) {
        if (this.rooms.size >= kMaxRooms) return refuse("full");
        r = { name: (q.get("name") || player + "'s room").slice(0, 32), pass, seats: [null, null], names: ["", ""], hostGone: 0 };
        this.rooms.set(code, r);
      }
      slot = 0;
    } else {
      if (!r || !r.seats[0] && Date.now() - r.hostGone > kHostGraceMs) return refuse("noroom");
      if (r.pass !== "" && r.pass !== pass) return refuse("badpass");
      if (r.seats[1]) return refuse("full");
      slot = 1;
    }
    r.seats[slot] = server;
    r.names[slot] = player;
    safeSend(server, "role " + slot);
    const other = r.seats[1 - slot];
    if (other) {
      safeSend(other, "peer " + player);
      safeSend(server, "peer " + r.names[1 - slot]);
    }
    server.addEventListener("message", (e) => {
      if (typeof e.data === "string") return;
      const to = r.seats[1 - slot];
      if (to) safeSend(to, e.data);
    });
    const gone = /* @__PURE__ */ __name(() => {
      if (r.seats[slot] !== server) return;
      r.seats[slot] = null;
      if (slot === 0) r.hostGone = Date.now();
      const to = r.seats[1 - slot];
      if (to) safeSend(to, "left");
      if (!r.seats[0] && !r.seats[1]) this.rooms.delete(code);
    }, "gone");
    server.addEventListener("close", gone);
    server.addEventListener("error", gone);
    return new Response(null, { status: 101, webSocket: client });
  }
};
function safeSend(ws, data) {
  try {
    ws.send(data);
  } catch {
  }
}
__name(safeSend, "safeSend");

export { T6Room, LiveCore };
