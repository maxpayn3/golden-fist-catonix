// CATONIX Online (the ttt2-online Worker).
//
//   /t6/...            Tekken 6 (CATONIX), unchanged: t6.js, the T6Room Durable Object.
//   /wiiu/net, /wiiu/info
//                      Tekken Tag Tournament 2, Wii U version (CATONIX Golden Fist fork): the room list and the
//                      match relay, in the Hub Durable Object (the WebSocket Hibernation API: an idle phone costs
//                      nothing while it waits).
//   /ws, /info         The Xbox 360 version's online, ended: its game is told so and closes.
//
// The Hub object keeps its name (no migration): before 2026-12-22 it was the Xbox 360 version's lobby.

import { T6Room } from "./t6.js";
import { WiiuCore, xboxEnded, XboxEndedText } from "./wiiu.js";

export { T6Room };

export class Hub {
  constructor(ctx, env) {
    this.ctx = ctx;
    this.core = new WiiuCore(ctx);
    // "ping" from a phone is answered without waking this object (no charge while players wait)
    try {
      ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong"));
    } catch {
    }
  }
  async fetch(request) {
    const url = new URL(request.url);
    if (url.pathname === "/info") return Response.json(xboxEnded.info);
    if (url.pathname === "/ws") {
      if (request.headers.get("Upgrade") !== "websocket") return new Response(XboxEndedText, { status: 410 });
      const pair = new WebSocketPair();
      const [client, server] = Object.values(pair);
      server.accept();
      try {
        server.send(xboxEnded.frame());
      } catch {
      }
      try {
        server.close(1000, "ended");
      } catch {
      }
      return new Response(null, { status: 101, webSocket: client });
    }
    if (url.pathname === "/wiiu/info") return Response.json(this.core.info());
    if (url.pathname === "/wiiu/net") {
      if (request.headers.get("Upgrade") !== "websocket")
        return new Response("Tekken Tag 2 (Wii U) relay: connect from the game.", { status: 426 });
      const q = url.searchParams;
      const vip = q.get("vip") || "";
      if (!WiiuCore.goodVip(vip)) return new Response("bad address", { status: 400 });
      const pair = new WebSocketPair();
      const [client, server] = Object.values(pair);
      this.core.open(server, vip, q.get("name") || "", q.get("run") || "");
      return new Response(null, { status: 101, webSocket: client });
    }
    return new Response("Not found", { status: 404 });
  }
  async webSocketMessage(ws, message) {
    this.core.message(ws, message);
  }
  async webSocketClose(ws, code, reason) {
    this.core.closed(ws);
    try {
      ws.close(1000, "bye");
    } catch {
    }
  }
  async webSocketError(ws) {
    this.core.closed(ws);
  }
}

// The game page id for /wiiu/volvision or /t6/volvision (null: another path).
export function volvisionPage(path, env) {
  const name = path === "/wiiu/volvision" ? "WIIU_VOLVISION_ID" : path === "/t6/volvision" ? "T6_VOLVISION_ID" : null;
  if (!name) return null;
  const id = String((env && env[name]) || "").trim();
  return /^[A-Za-z0-9_-]{4,64}$/.test(id) ? id : "";
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    // (CATONIX) The volvisionmods.com game page of each port, for its update check: { appId } from the Worker's
    // variables (WIIU_VOLVISION_ID: this Wii U app; T6_VOLVISION_ID: the Tekken 6 port's), "" while not set.
    const page = volvisionPage(url.pathname, env);
    if (page !== null) return Response.json({ appId: page }, { headers: { "cache-control": "no-store" } });
    if ((url.pathname === "/t6/rooms" || /^\/t6\/[0-9]{4,8}$/.test(url.pathname) || url.pathname === "/t6/net" || url.pathname.startsWith("/t6/live/")) && env.T6ROOM)
      return env.T6ROOM.get(env.T6ROOM.idFromName("t6lobby")).fetch(request);
    if (url.pathname !== "/ws" && url.pathname !== "/info" && url.pathname !== "/wiiu/net" && url.pathname !== "/wiiu/info")
      return new Response("Not found", { status: 404 });
    const hub = env.HUB.get(env.HUB.idFromName("hub"));
    return hub.fetch(request);
  }
};
