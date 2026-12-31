// The real room list and relay (src/wiiu.js) for tests/catonix_online/two_phones.py (CLOUD=node): one JSON command
// per line on stdin ({"open": vip}, {"close": vip} or {"vip", "text"} or {"vip", "hex"}), and after each, what each phone's socket
// got ({"vip", "text"} or {"vip", "hex"} lines), then {"done": true}.
import { createInterface } from "node:readline";
import { WiiuCore } from "../src/wiiu.js";

class Ws {
  constructor(vip) { this.vip = vip; this.sent = []; this.closed = false; this.a = null; this.tags = []; }
  send(d) { this.sent.push(d); }
  close() { this.closed = true; }
  serializeAttachment(a) { this.a = structuredClone(a); }
  deserializeAttachment() { return structuredClone(this.a); }
}
const ctx = {
  all: [],
  acceptWebSocket(ws, tags) { ws.tags = tags; this.all.push(ws); },
  getWebSockets(tag) { return this.all.filter((w) => !w.closed && (!tag || w.tags.includes(tag))); }
};
const byVip = new Map();
for await (const line of createInterface({ input: process.stdin })) {
  const m = JSON.parse(line);
  const core = new WiiuCore(ctx);  // (a fresh one each time: as after a hibernation)
  if (m.open) {
    const ws = new Ws(m.open);
    byVip.set(m.open, ws);
    core.open(ws, m.open, "PLAYER", "t");
  } else if (m.close) {  // (its connection ends)
    const ws = byVip.get(m.close);
    ws.closed = true;
    core.closed(ws);
    byVip.delete(m.close);
  } else if (m.text !== undefined) {
    core.message(byVip.get(m.vip), m.text);
  } else {
    core.message(byVip.get(m.vip), new Uint8Array(Buffer.from(m.hex, "hex")));
  }
  for (const ws of byVip.values()) {
    for (const d of ws.sent)
      console.log(JSON.stringify(typeof d === "string" ? { vip: ws.vip, text: d } : { vip: ws.vip, hex: Buffer.from(d).toString("hex") }));
    ws.sent = [];
  }
  console.log(JSON.stringify({ done: true }));
}
