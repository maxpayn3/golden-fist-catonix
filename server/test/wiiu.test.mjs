// node server/test/wiiu.test.mjs: the Wii U room list and relay over fake sockets, the way the Durable Object runs
// them (attachments only, as after a hibernation), and the Tekken 6 relay still as it was.
import assert from "node:assert/strict";
import { WiiuCore, criterionMatches, xboxEnded } from "../src/wiiu.js";
import { LiveCore } from "../src/t6.js";
import { volvisionPage } from "../src/index.js";

class FakeWs {
  constructor() { this.sent = []; this.closed = false; this.a = null; this.tags = []; }
  send(d) { if (this.closed) throw new Error("closed"); this.sent.push(d); }
  close() { this.closed = true; }
  serializeAttachment(a) { this.a = structuredClone(a); }
  deserializeAttachment() { return structuredClone(this.a); }
  take() { const s = this.sent; this.sent = []; return s; }
}
class FakeCtx {
  constructor() { this.all = []; }
  acceptWebSocket(ws, tags) { ws.tags = tags; this.all.push(ws); }
  getWebSockets(tag) { return this.all.filter((w) => !w.closed && (!tag || w.tags.includes(tag))); }
}

let t = 1000;
const ctx = new FakeCtx();
// a fresh core for each message, as after a hibernation: nothing but the sockets' attachments carries over
const core = () => new WiiuCore(ctx, () => t);

const A = new FakeWs(), B = new FakeWs(), C = new FakeWs();
assert.ok(WiiuCore.goodVip("0a4f0203"));
assert.ok(!WiiuCore.goodVip("0a4f0001") && !WiiuCore.goodVip("f0000001") && !WiiuCore.goodVip("0a4f02031"));
core().open(A, "0a4f0203", "HOSTER", "r1");
core().open(B, "0a4f0304", "JOINER", "r2");

// nothing to find yet
core().message(B, "find 1 1:1013,0,3,3,,,,|1:1013,0,5,,,,,");
assert.deepEqual(B.take(), ["found 1 -"]);

// A hosts its room (mode 1, attribs 1013,0,3,0,0,0, 1 of 2)
const session = "00000100" + "aa".repeat(50), key = "11".repeat(32), station = Buffer.from("prudp:/address=10.79.2.3;port=49152").toString("hex");
core().message(A, `host 65536 123 1 1013,0,3,0,0,0 2 1 ${key} ${session} ${station} ${Buffer.from("HOSTER").toString("hex")}`);
assert.deepEqual(A.take(), []);
assert.equal(A.a.s.gid, 65536);

// B's search (criteria as the game sends them; index 3 differs from the room's and is not compared)
core().message(B, "find 2 1:1013,0,3,3,*,*,*,*|1:1013,0,5,*,*,*,*,*");
let [found] = B.take();
assert.equal(found, `found 2 0a4f0203 65536 123 ${key} ${session} ${station} ${Buffer.from("HOSTER").toString("hex")}`);
// another mode or another attribute 2 finds nothing
core().message(B, "find 3 2:1013,0,3");
core().message(B, "find 4 1:1013,0,5");
assert.deepEqual(B.take(), ["found 3 -", "found 4 -"]);
// the host never finds its own room
core().message(A, "find 5 1:1013");
assert.deepEqual(A.take(), ["found 5 -"]);

// B tells A it joined
core().message(B, "to 0a4f0203 join 65536 456 4a4f494e4552");
assert.deepEqual(A.take(), ["from 0a4f0304 join 65536 456 4a4f494e4552"]);
core().message(B, "to 0a4f0999 join 1");
assert.deepEqual(B.take(), ["nobody 0a4f0999"]);

// a full room is not found
core().message(A, `host 65536 123 1 1013,0,3,0,0,0 2 2 ${key} ${session} ${station} 00`);
core().message(B, "find 6 1:1013,0,3");
assert.deepEqual(B.take(), ["found 6 -"]);
assert.equal(A.a.s.at, 1000, "an update keeps the room's age");

// the relay: B -> A port 49152 from B's port 50000, two datagrams in one message, and one to an unknown phone
const dg = (dst, sport, dport, payload) => {
  const f = Buffer.alloc(10 + payload.length);
  f.writeUInt16BE(8 + payload.length, 0);
  Buffer.from(dst, "hex").copy(f, 2);
  f.writeUInt16BE(sport, 6); f.writeUInt16BE(dport, 8);
  Buffer.from(payload).copy(f, 10);
  return f;
};
core().message(B, new Uint8Array(Buffer.concat([dg("0a4f0203", 50000, 49152, "hello"), dg("0a4f0203", 50000, 49152, "two"), dg("0a4f0777", 1, 2, "x")])));
const [msg] = A.take();
const m = Buffer.from(msg);
assert.equal(m.readUInt16BE(0), 13);
assert.equal(m.subarray(2, 6).toString("hex"), "0a4f0304");
assert.equal(m.readUInt16BE(6), 49152);
assert.equal(m.readUInt16BE(8), 50000);
assert.equal(m.subarray(10, 15).toString(), "hello");
assert.equal(m.subarray(17, 21).toString("hex"), "0a4f0304");
assert.equal(m.subarray(25).toString(), "two");
// a malformed frame stops the message there
core().message(B, new Uint8Array([0, 3, 1, 2, 3]));
assert.deepEqual(A.take(), []);

// a reconnect of the same address replaces the old socket; a host that leaves takes its room with it
core().open(C, "0a4f0203", "HOSTER", "r3");
assert.ok(A.closed);
core().message(A, "unhost");
core().message(B, "find 7 *");
assert.deepEqual(B.take(), ["found 7 -"]);
core().message(C, `host 65537 123 1 1013,0,3 2 1 ${key} ${session} ${station} 00`);
assert.equal(core().info().rooms, 1);
core().closed(C); C.closed = true;
core().message(B, "find 8 *");
assert.deepEqual(B.take(), ["found 8 -"]);
assert.deepEqual(core().info(), { game: "Tekken Tag Tournament 2 (Wii U)", players: 1, rooms: 0 });

// bad host lines are refused, lines over 4 KB ignored
core().message(B, "host 1 2 3 x 2 1 zz 00 00 00");
assert.deepEqual(B.take(), ["error host"]);
core().message(B, "find 9 " + "*".repeat(5000));
assert.deepEqual(B.take(), []);

// criteria: ranges and any
const s = { mode: 1, attribs: [1013, 0, 4] };
assert.ok(criterionMatches("1:1013,0,3~5", s) && criterionMatches("*", s) && criterionMatches("1:1013,,", s));
assert.ok(!criterionMatches("1:1013,0,5~", s) && !criterionMatches("1:1012", s));

// the Xbox 360 version's game gets an Error frame (type 102, code 9) with the notice
const f = Buffer.from(xboxEnded.frame());
assert.equal(f.readUInt32LE(0), f.length - 4);
assert.equal(f[4], 102);
assert.equal(f.readUInt32LE(5), 9);
assert.ok(f.subarray(11).toString().startsWith("Online for the Xbox 360 version"));

// Tekken 6's relay (unchanged code): a datagram from f0000001 to f0000002 arrives with its sender
const live = new LiveCore(() => t);
const t1 = new FakeWs(), t2 = new FakeWs();
live.open(t1, "f0000001", "a", "x");
live.open(t2, "f0000002", "b", "y");
live.relay("f0000001", new Uint8Array(dg("f0000002", 7, 8, "t6")));
const r = Buffer.from(t2.take()[0]);
assert.equal(r.subarray(2, 6).toString("hex"), "f0000001");
assert.equal(r.subarray(10).toString(), "t6");
assert.deepEqual(live.request("POST", "/t6/live/create", null, { id: "0123456789abcdef", vip: "f0000001", key: "0".repeat(32), pub: 2 }), [200, "ok"]);
assert.equal(live.request("GET", "/t6/live/search", new URLSearchParams("vip=f0000002"), null)[1].split(" ")[0], "S");

// each port's volvisionmods.com game page id, "" while its variable is not set
assert.equal(volvisionPage("/wiiu/volvision", { WIIU_VOLVISION_ID: "Ab12_cd-34" }), "Ab12_cd-34");
assert.equal(volvisionPage("/wiiu/volvision", {}), "");
assert.equal(volvisionPage("/wiiu/volvision", { WIIU_VOLVISION_ID: "bad id!" }), "");
assert.equal(volvisionPage("/t6/volvision", { T6_VOLVISION_ID: "4Q0E6NMcyuo32ElHWGro" }), "4Q0E6NMcyuo32ElHWGro");
assert.equal(volvisionPage("/wiiu/info", {}), null);

console.log("server: ALL OK");
