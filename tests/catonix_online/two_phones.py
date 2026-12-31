# (CATONIX) Two phones in one match, end to end: two copies of the in-app server (libA.so, libB.so: each phone's
# own, with its own player), each with a game client as client.py's, and between them a stand-in for CATONIX Online
# (server/src/wiiu.js: the same lines and relay frames; that code has its own test, server/test/wiiu.test.mjs).
#
#   A searches: nothing on the server -> A's game hosts its room, published ("host")
#   B searches: finds A's room -> B's game gets A's room (A's key, A the owner, 2 players); A's game is told
#               (NotificationEvent 3001); B's NAT probe request reaches A's game (InitiateProbe); a datagram from
#               B's game reaches A's game's socket through the relay, with B's address; B leaves (3008 to A)
#   a phone whose game is another version, or too old to say its version, does not find A's room, nor A theirs
#   an app that connects only while its player is in Online (App): a match started, lost, left and opened again
#   a search the server never answers ends, after its wait, in a room of the game's own
import ctypes, struct, hashlib, hmac, os, sys, shutil, time, tempfile
from Crypto.Cipher import ARC4

AK = b"0f037f64"
SERVER = 0x0A4F0001
MINOR = int(os.environ.get("MINOR", "3"))
OLD = MINOR < 2
GAME_PORT = 49152

def sig(header_tail, session_key, conn_sig, options, payload):
    m = hmac.new(hashlib.md5(AK).digest(), digestmod=hashlib.md5)
    m.update(header_tail); m.update(session_key); m.update(struct.pack("<I", sum(AK)))
    m.update(conn_sig); m.update(options); m.update(payload)
    return m.digest()

def opts(t, minor=3, csig=bytes(16), useq=0):
    o = b""
    if t in (0, 1):
        o += struct.pack("<BBI", 0, 4, minor) + struct.pack("<BB", 1, 16) + csig
        if t == 1: o += struct.pack("<BBH", 3, 2, useq)
        o += struct.pack("<BBB", 4, 1, 0)
    elif t == 2:
        o += struct.pack("<BBB", 2, 1, 0)
    return o

def packet(t, flags, src, dst, session, pid, payload, skey, csig_for_sig, **kw):
    o = opts(t, **kw)
    tail = struct.pack("<BBHBBH", src, dst, t | flags << 4, session, 0, pid)
    return b"\xEA\xD0" + struct.pack("<BBH", 1, len(o), len(payload)) + tail + sig(tail, skey, csig_for_sig, o, payload) + o + payload

def parse(d):
    out = []; at = 0
    while at < len(d):
        assert d[at:at+2] == b"\xEA\xD0", d[at:at+8].hex()
        ver, osz, psz = struct.unpack_from("<BBH", d, at+2)
        src, dst, tf, sess, sub, pid = struct.unpack_from("<BBHBBH", d, at+6)
        out.append(dict(type=tf & 15, flags=tf >> 4, id=pid, sig=d[at+14:at+30], opts=d[at+30:at+30+osz],
                        payload=d[at+30+osz:at+30+osz+psz], tail=d[at+6:at+14], session=sess))
        at += 30 + osz + psz
    return out

def string(s):
    b = s.encode() + b"\0"; return struct.pack("<H", len(b)) + b

class R:
    def __init__(s, d): s.d = d; s.a = 0
    def u8(s): v = s.d[s.a]; s.a += 1; return v
    def u16(s): v = struct.unpack_from("<H", s.d, s.a)[0]; s.a += 2; return v
    def u32(s): v = struct.unpack_from("<I", s.d, s.a)[0]; s.a += 4; return v
    def take(s, n): v = s.d[s.a:s.a+n]; s.a += n; return v
    def buf(s): return s.take(s.u32())
    def str(s): return s.take(s.u16()).rstrip(b"\0").decode()

def conn_sig(addr, port):
    return hmac.new(bytes.fromhex("26c31f381e46d6eb38e1af6ab70d11"), struct.pack(">IH", addr, port), hashlib.md5).digest()

def rmc_req(proto, call, method, body):
    m = struct.pack("<BII", proto | 0x80, call, method) + body
    return struct.pack("<I", len(m)) + m

class Phone:
    """One phone: its own copy of the in-app server and its game's connection to it."""
    def __init__(self, name, lib_path, home):
        os.environ["XDG_DATA_HOME"] = home  # (each phone's player: read once, at the first call)
        self.name = name
        self.lib = ctypes.CDLL(lib_path)
        self.lib.nex_local_address.restype = ctypes.c_uint
        self.lib.nex_pid.restype = ctypes.c_uint
        self.pid = self.lib.nex_pid()
        self.vip = self.lib.nex_local_address()
        self.port = 50000
        self.seq = 20
        self.pkt = 2
    def send(self, port, data):
        buf = ctypes.create_string_buffer(65536)
        n = self.lib.nex_handle(port, self.vip, self.port, data, len(data), buf, 65536)
        raw = buf.raw[:n]; res = []; at = 0
        while at < n:
            l = struct.unpack_from("<I", raw, at)[0]; res.append(raw[at+4:at+4+l]); at += 4 + l
        pk = []
        for r in res: pk += parse(r)
        return pk
    def connect(self, port, payload=b""):
        CLIENT, SS = 0xA0 | 15, 0xA0 | 1
        pk = self.send(port, packet(0, 4, CLIENT, SS, 0, 0, b"", b"", b"", minor=MINOR))
        o = pk[0]["opts"]; server_sig = o[o.index(bytes([1, 16])) + 2:][:16]
        mine = conn_sig(SERVER, port)
        pk = self.send(port, packet(1, 2 | 4 | 8, CLIENT, SS, 0x42, 1, payload, b"", b"" if OLD else server_sig,
                                    csig=mine, useq=7, minor=MINOR))
        assert pk[0]["type"] == 1, pk
        return (CLIENT, SS, server_sig), pk[0]["payload"]
    def call(self, port, st, request, skey, enc, dec, pid):
        CLIENT, SS, server_sig = st
        pk = self.send(port, packet(2, 2 | 4 | 8, CLIENT, SS, 0x42, pid, enc.encrypt(request), skey, server_sig))
        return b"".join(dec.decrypt(p["payload"]) for p in pk if not p["flags"] & 1)
    def login(self):
        st, _ = self.connect(60000)
        enc = ARC4.new(b"CD&ML"); dec = ARC4.new(b"CD&ML")
        pw = ctypes.create_string_buffer(64); self.lib.nex_password(pw); pw = pw.value
        body = string(str(self.pid)) + string("AuthenticationInfo") + struct.pack("<II", 0, 0)
        r = R(self.call(60000, st, rmc_req(0xA, 1, 2, body), b"", enc, dec, 2))
        r.u32(); r.u8(); assert r.u8() == 1; r.u32(); r.u32(); r.u32(); r.u32(); ticket = r.buf()
        key = pw
        for i in range(65000 + self.pid % 1024): key = hashlib.md5(key).digest()
        t = R(ARC4.new(key).decrypt(ticket[:-16]))
        self.skey = t.take(32); t.u32(); internal = t.buf()
        sub = struct.pack("<III", self.pid, 77, 0x12345678)
        kenc = ARC4.new(self.skey).encrypt(sub); kenc += hmac.new(self.skey, kenc, hashlib.md5).digest()
        payload = struct.pack("<I", len(internal)) + internal + struct.pack("<I", len(kenc)) + kenc
        self.st, answer = self.connect(60001, payload)
        assert answer == struct.pack("<II", 4, 0x12345679)
        self.enc = ARC4.new(self.skey); self.dec = ARC4.new(self.skey)
        url = "prudp:/address=192.168.1.5;port=%d;Pl=2;natf=0;natm=0;pmp=0;sid=15;type=2;upnp=0" % GAME_PORT
        r = self.rmc(0xB, 4, struct.pack("<I", 1) + string(url) + string("NintendoLoginData") + struct.pack("<II", 8, 4) + b"\0\0\0\0")
        r.u32(); r.u32(); self.station = r.str()
        assert "address=%d.%d.%d.%d" % (self.vip >> 24, self.vip >> 16 & 255, self.vip >> 8 & 255, self.vip & 255) in self.station
    def raw_call(self, proto, method, body):
        n = self.seq; self.seq += 1
        p = self.pkt; self.pkt += 1
        return self.call(60001, self.st, rmc_req(proto, n, method, body), self.skey, self.enc, self.dec, p)
    def rmc(self, proto, method, body):
        r = R(self.raw_call(proto, method, body)); r.u32(); r.u8()
        if not r.u8(): raise AssertionError("%s: protocol 0x%X method %d -> error" % (self.name, proto, method))
        r.u32(); r.u32()
        return r
    def delivered(self):
        """What reached this phone's game outside its own calls: [(from, from_port, port, message or data)]."""
        out = []
        buf = ctypes.create_string_buffer(65536); fa = ctypes.c_uint(); fp = ctypes.c_int(); port = ctypes.c_int()
        while True:
            n = self.lib.nex_take_delivered(buf, 65536, ctypes.byref(fa), ctypes.byref(fp), ctypes.byref(port))
            if n < 0: return out
            data = buf.raw[:n]
            if fa.value == SERVER:  # the in-app server's PRUDP: its messages, decrypted in order
                data = b"".join(self.dec.decrypt(p["payload"]) for p in parse(data) if not p["flags"] & 1)
            out.append((fa.value, fp.value, port.value, data))
    def lines(self):
        out = []
        buf = ctypes.create_string_buffer(8192)
        while self.lib.nex_cloud_take_line(buf, 8192) >= 0: out.append(buf.value.decode())
        return out
    def frames(self):
        buf = ctypes.create_string_buffer(1 << 18)
        n = self.lib.nex_cloud_take_frames(buf, 1 << 18)
        return buf.raw[:n] if n > 0 else b""

class Cloud:
    """A stand-in for CATONIX Online (server/src/wiiu.js): rooms, searches, messages between phones, the relay."""
    def __init__(self): self.phones = {}; self.rooms = {}
    def add(self, p): self.phones["%08x" % p.vip] = p
    def remove(self, p): self.phones.pop("%08x" % p.vip, None); self.rooms.pop("%08x" % p.vip, None)
    def pump(self):
        moved = True
        while moved:
            moved = False
            for vip, p in list(self.phones.items()):
                for line in p.lines():
                    moved = True; self.line(vip, line)
                f = p.frames()
                if f: moved = True; self.relay(vip, f)
    def line(self, vip, text):
        w = text.split(" ")
        if w[0] == "host":
            self.rooms[vip] = dict(zip(["gid", "owner", "mode", "attribs", "max", "filled", "key", "session", "station", "name"], w[1:]))
        elif w[0] == "unhost":
            self.rooms.pop(vip, None)
        elif w[0] == "find":
            q, crits = w[1], w[2].split("|")
            for hv, r in self.rooms.items():
                if hv == vip or int(r["filled"]) >= int(r["max"]): continue
                attribs = [int(x) for x in r["attribs"].split(",")]
                def ok(c):
                    mode, _, a = c.partition(":")
                    if mode not in ("*", "") and int(mode) != int(r["mode"]): return False
                    for i, x in enumerate(a.split(",")[:3]):
                        if x not in ("*", "") and int(x) != (attribs[i] if i < len(attribs) else 0): return False
                    return True
                if any(ok(c) for c in crits):
                    return self.phones[vip].lib.nex_cloud_line(("found %s %s %s %s %s %s %s %s" % (q, hv, r["gid"], r["owner"], r["key"], r["session"], r["station"], r["name"])).encode())
            self.phones[vip].lib.nex_cloud_line(("found %s -" % q).encode())
        elif w[0] == "to":
            self.phones[w[1]].lib.nex_cloud_line(("from %s %s" % (vip, " ".join(w[2:]))).encode())
    def relay(self, vip, b):
        at = 0
        while at + 10 <= len(b):
            n = struct.unpack_from(">H", b, at)[0]
            dst = b[at+2:at+6].hex()
            f = b[at:at+2] + bytes.fromhex(vip) + b[at+8:at+10] + b[at+6:at+8] + b[at+10:at+2+n]
            self.phones[dst].lib.nex_cloud_incoming(f, len(f))
            at += 2 + n

class NodeCloud(Cloud):
    """The real server code (server/src/wiiu.js) through server/test/stdio_bridge.mjs (CLOUD=node)."""
    def __init__(self, bridge):
        import subprocess, json
        super().__init__()
        self.json = json
        self.node = subprocess.Popen(["node", bridge], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    def add(self, p):
        super().add(p); self.cmd({"open": "%08x" % p.vip})
    def remove(self, p):
        self.cmd({"close": "%08x" % p.vip}); super().remove(p)
    def cmd(self, m):
        self.node.stdin.write(self.json.dumps(m) + "\n"); self.node.stdin.flush()
        while True:
            r = self.json.loads(self.node.stdout.readline())
            if r.get("done"): return
            p = self.phones[r["vip"]]
            if "text" in r:
                w = r["text"].split(" ")
                if w[0] == "pong": continue
                p.lib.nex_cloud_line(r["text"].encode())
            else:
                b = bytes.fromhex(r["hex"]); p.lib.nex_cloud_incoming(b, len(b))
    def line(self, vip, text):
        w = text.split(" ")
        if w[0] == "host": self.rooms[vip] = dict(zip(["gid", "owner", "mode", "attribs", "max", "filled", "key", "session", "station", "name"], w[1:]))
        if w[0] == "unhost": self.rooms.pop(vip, None)
        self.cmd({"vip": vip, "text": text})
    def relay(self, vip, b):
        self.cmd({"vip": vip, "hex": b.hex()})

def criteria(mode, attribs):
    out = struct.pack("<I", len(attribs)) + b"".join(string(a) if a else b"\x00\x00" for a in attribs)
    return out + string(mode) + b"\x00\x00" + b"\x00\x00" + string("1") + b"\x01\x01\x01" + struct.pack("<I", 1)
def automatchmake_body():
    # as the game: two criteria (from its log), and its MatchmakeSession: mode 1, attribs 1013,0,3,0,0,0, 1-2 players
    gathering = struct.pack("<IIIHHIIII", 0, 0, 0, 1, 2, 0, 0, 0x200, 0) + string("TTT2_ROOM")
    session = gathering + struct.pack("<I", 1) + struct.pack("<I", 6) + struct.pack("<6I", 1013, 0, 3, 0, 0, 0) + b"\x00"
    session += struct.pack("<I", 1) + struct.pack("<I", 0) + struct.pack("<I", 0) + struct.pack("<I", 0)
    holder = string("MatchmakeSession") + struct.pack("<II", len(session) + 4, len(session)) + session
    return (struct.pack("<I", 2) + criteria("1", ["1013", "0", "3", "3", "", "", "", ""]) +
            criteria("1", ["1013", "0", "5", "", "", "", "", ""]) + holder + string("let's fight"))
def read_holder(r):
    assert r.str() == "MatchmakeSession"; r.u32(); d = r.buf()
    g = R(d); gid, owner, host = g.u32(), g.u32(), g.u32(); g.u16(); mx = g.u16(); g.take(16); g.str()
    mode = g.u32(); attribs = [g.u32() for _ in range(g.u32())]; g.u8(); g.u32(); g.buf()
    count = g.u32(); key = g.buf()
    return dict(gid=gid, owner=owner, host=host, max=mx, mode=mode, attribs=attribs, count=count, key=key)
def answer_of(p):
    d = p.delivered()
    assert len(d) == 1 and d[0][0] == SERVER and d[0][2] == p.port, d
    r = R(d[0][3]); r.u32(); r.u8(); assert r.u8() == 1; r.u32(); r.u32()
    return r
def notification_of(p):
    d = p.delivered()
    assert len(d) == 1 and d[0][0] == SERVER, d
    r = R(d[0][3]); r.u32(); proto = r.u8(); r.u32(); method = r.u32()
    return proto, method, r

os.environ["TTT2_GAME_KIT"] = "0.10.2-aaaaaaaaaaaa"  # (read once by each phone's library, at its first search)
work = tempfile.mkdtemp()
shutil.copy("libnex.so", os.path.join(work, "libA.so")); shutil.copy("libnex.so", os.path.join(work, "libB.so"))
A = Phone("A", os.path.join(work, "libA.so"), tempfile.mkdtemp())
B = Phone("B", os.path.join(work, "libB.so"), tempfile.mkdtemp())
assert A.pid != B.pid and A.vip != B.vip, "two players"
A.login(); B.login()
cloud = NodeCloud(os.environ["NODE_BRIDGE"]) if os.environ.get("CLOUD") == "node" else Cloud()
cloud.add(A); cloud.add(B)
A.lib.nex_cloud_connected(1); B.lib.nex_cloud_connected(1)

# A searches: no room anywhere -> A's game hosts, published
assert A.raw_call(0x6D, 15, automatchmake_body()) == b"", "the answer waits for the server"
cloud.pump()
room = read_holder(answer_of(A))
assert room["owner"] == A.pid and room["host"] == A.pid and room["count"] == 1 and len(room["key"]) == 32
assert room["gid"] >> 16 == A.vip & 0xFFFF, "session IDs carry the phone's address"
assert cloud.rooms["%08x" % A.vip]["filled"] == "1"
print("A: no room found; hosts room", room["gid"], "published")

# B searches: finds A's room
assert B.raw_call(0x6D, 15, automatchmake_body()) == b""
cloud.pump()
joined = read_holder(answer_of(B))
assert (joined["gid"], joined["owner"], joined["host"]) == (room["gid"], A.pid, A.pid), joined
assert joined["key"] == room["key"] and joined["count"] == 2 and joined["mode"] == 1
print("B: joined A's room", joined["gid"], "(A's key, 2 players)")
# A's game is told: NotificationEvent 3001 (pidSource B, param1 the room, param2 B, B's message)
proto, method, r = notification_of(A)
assert (proto, method) == (0x8E, 1), (proto, method)
assert (r.u32(), r.u32(), r.u32(), r.u32(), r.str()) == (B.pid, 3001, room["gid"], B.pid, "let's fight")
assert cloud.rooms["%08x" % A.vip]["filled"] == "2", "the room is full on the server now"
print("A: told B joined (3001)")
g = struct.pack("<I", room["gid"])
r = A.rmc(0x15, 13, g); assert [r.u32() for _ in range(r.u32())] == [A.pid, B.pid]  # GetParticipants
r = B.rmc(0x15, 13, g); assert [r.u32() for _ in range(r.u32())] == [A.pid, B.pid]
r = B.rmc(0x15, 41, g); urls = [r.str() for _ in range(r.u32())]                  # GetSessionURLs: A's station
assert urls == [A.station], (urls, A.station)
r = A.rmc(0x15, 16, g); urls = [r.str() for _ in range(r.u32())]                  # GetParticipantsURLs: both
assert urls == [A.station, B.station], urls
r = A.rmc(0xB, 3, struct.pack("<II", 1, B.pid)); assert r.u8() == 1 and r.u32() == 1 and r.str() == B.station  # RequestURLs
r = A.rmc(0x15, 15, g); assert r.u32() == 2; r.u32(); assert r.str() == "PLAYER"   # GetDetailedParticipants
# a third search finds nothing: the room is full
assert B.raw_call(0x6D, 15, automatchmake_body()) == b""; cloud.pump()
third = read_holder(answer_of(B)); assert third["owner"] == B.pid, "nothing to join: B's own room"
assert B.rmc(0x32, 1, struct.pack("<I", third["gid"]) + string("")).u8() == 1  # (ended again)
cloud.pump()
# B asks the server to have A probe it (RequestProbeInitiationExt): A's game gets InitiateProbe(B's station)
B.rmc(0x3, 3, struct.pack("<I", 1) + string(A.station) + string(B.station.replace("type=3", "type=2")))
cloud.pump()
proto, method, r = notification_of(A)
assert (proto, method) == (0x83, 2) and r.str() == B.station, (proto, method)
print("A: asked to probe B (InitiateProbe)")
# a datagram from B's game to A's game: through the relay, from B's address and port
B.lib.nex_cloud_send(A.vip, GAME_PORT, GAME_PORT, b"\x32\xab\x01hello A", 10)
cloud.pump()
d = A.delivered()
assert d == [(B.vip, GAME_PORT, GAME_PORT, b"\x32\xab\x01hello A")], d
print("relay: B's datagram reached A's game from", "%d.%d.%d.%d" % (B.vip >> 24, B.vip >> 16 & 255, B.vip >> 8 & 255, B.vip & 255))
# B leaves: A's game is told (3008), the room is open again on the server
assert B.rmc(0x32, 1, g + string("")).u8() == 1
cloud.pump()
proto, method, r = notification_of(A)
assert (proto, method) == (0x8E, 1) and (r.u32(), r.u32(), r.u32(), r.u32()) == (B.pid, 3008, room["gid"], B.pid)
assert cloud.rooms["%08x" % A.vip]["filled"] == "1"
r = A.rmc(0x15, 13, g); assert [r.u32() for _ in range(r.u32())] == [A.pid]
print("A: told B left (3008)")
# phones with another version of the game, or one from before versions were told: neither finds A's room
modes = {"A": int(cloud.rooms["%08x" % A.vip]["mode"])}
assert modes["A"] & 0xFF == 1 and modes["A"] >> 8 != 0, modes
for name, kit in (("C", "0.10.2-bbbbbbbbbbbb"), ("D", "")):
    os.environ["TTT2_GAME_KIT"] = kit
    shutil.copy("libnex.so", os.path.join(work, "lib%s.so" % name))
    P = Phone(name, os.path.join(work, "lib%s.so" % name), tempfile.mkdtemp())
    P.login(); cloud.add(P); P.lib.nex_cloud_connected(1)
    assert P.raw_call(0x6D, 15, automatchmake_body()) == b""; cloud.pump()
    own = read_holder(answer_of(P))
    assert own["owner"] == P.pid and own["count"] == 1 and own["mode"] == 1, "%s must not join another version's room" % name
    modes[name] = int(cloud.rooms["%08x" % P.vip]["mode"])
    assert A.delivered() == [], "A is not told of a player that cannot join"
assert modes["D"] == 1 and len(set(modes.values())) == 3, modes
# ... and A, searching again, finds neither of theirs (its own room is not one to join)
assert A.raw_call(0x6D, 15, automatchmake_body()) == b""; cloud.pump()
again = read_holder(answer_of(A)); assert again["owner"] == A.pid
assert A.rmc(0x15, 2, struct.pack("<I", again["gid"])).u8() == 1; cloud.pump()
print("another version's phones: not matched, each hosts its own room")
# A ends its room: the server is told
assert A.rmc(0x15, 2, g).u8() == 1; cloud.pump()
assert "%08x" % A.vip not in cloud.rooms
# a search the server never answers: the game's own room after the wait
assert A.raw_call(0x6D, 15, automatchmake_body()) == b""
assert A.lines()[0].startswith("find ")
time.sleep(5.2); A.lib.nex_cloud_tick()
late = read_holder(answer_of(A)); assert late["owner"] == A.pid
A.lib.nex_cloud_line(b"found 99 -")  # (an answer too late is ignored)
assert A.delivered() == []
# without a connection: the game's own room at once
A.lib.nex_cloud_connected(0)
r = A.rmc(0x6D, 15, automatchmake_body()); offline = read_holder(r); assert offline["owner"] == A.pid
# connected again: that room is published
A.lib.nex_cloud_connected(1); A.lib.nex_cloud_tick(); cloud.pump()
assert cloud.rooms["%08x" % A.vip]["gid"] == str(offline["gid"]), cloud.rooms

# ---- the fighters each tells the other, and the link straight between them (os/direct.cpp), beside a server that is
# 180 ms away
import threading
def opponent(p):
    name = ctypes.create_string_buffer(32); text = ctypes.create_string_buffer(4096)
    p.lib.nex_opponent.restype = ctypes.c_uint
    vip = p.lib.nex_opponent(name, text, 4096)
    return vip, name.value.decode(), text.value.decode()
assert A.rmc(0x15, 2, struct.pack("<I", offline["gid"])).u8() == 1; cloud.pump(); A.delivered(); B.delivered()
A.lib.nex_set_name(b"Catonix"); B.lib.nex_set_name(b"Kai")
A.lib.nex_set_fighters(b"2 clv:0:-:11:Clay_Vale - clv:1:1:0123456789abcdef"); B.lib.nex_set_fighters(b"2 nct:1:-:9:Night_Knight - nct:0:0:fedcba9876543210")
assert opponent(A)[0] == 0 and opponent(B)[0] == 0, "nobody met yet"
A.lib.nex_start_direct(); B.lib.nex_start_direct()
assert A.raw_call(0x6D, 15, automatchmake_body()) == b""; cloud.pump(); room = read_holder(answer_of(A))
assert B.raw_call(0x6D, 15, automatchmake_body()) == b""; cloud.pump(); joined = read_holder(answer_of(B))
assert joined["gid"] == room["gid"]; notification_of(A)
assert opponent(A) == (B.vip, "Kai", "2 nct:1:-:9:Night_Knight - nct:0:0:fedcba9876543210"), opponent(A)
assert opponent(B) == (A.vip, "Catonix", "2 clv:0:-:11:Clay_Vale - clv:1:1:0123456789abcdef"), opponent(B)
A.lib.nex_set_fighters(b"2 - - -"); cloud.pump()
assert opponent(B)[2] == "2 - - -", "told again when it changes"
print("fighters: each phone knows the other's, by name and files")
DELAY = 0.18
late = []  # what the server has, and when it reaches the other phone
def carry(p):
    vip = "%08x" % p.vip
    for line in p.lines():
        if line != "ping": late.append((time.time() + DELAY, "line", vip, line))
    f = p.frames()
    if f: late.append((time.time() + DELAY, "frames", vip, f))
def step():
    carry(A); carry(B)
    now = time.time()
    while late and late[0][0] <= now:
        _, kind, vip, what = late.pop(0)
        if kind == "line": cloud.line(vip, what)
        else: cloud.relay(vip, what)
def fight(seconds, serve=True):
    """Each phone sends its buttons 30 times a second; how long each took, and what came twice or not at all."""
    sent = {}; took = {"A": [], "B": []}; seen = {"A": {}, "B": {}}
    begin = time.time(); n = 0
    while time.time() - begin < seconds + 0.8:
        if time.time() - begin < seconds and time.time() - begin >= n / 30:
            n += 1
            for p, q in ((A, B), (B, A)):
                sent[(q.name, n)] = time.time()
                m = struct.pack("<I", n) + bytes(120)
                p.lib.nex_cloud_send(q.vip, GAME_PORT, GAME_PORT, m, len(m))
        if serve: step()
        for p in (A, B):
            for frm, fp, port, data in p.delivered():
                if frm == SERVER: continue
                k = struct.unpack_from("<I", data)[0]
                seen[p.name][k] = seen[p.name].get(k, 0) + 1
                took[p.name].append(time.time() - sent[(p.name, k)])
        time.sleep(0.002)
    for name in seen:
        assert len(seen[name]) == n, "%s got %d of %d" % (name, len(seen[name]), n)
        assert set(seen[name].values()) == {1}, "each once"
    both = sorted(took["A"] + took["B"])
    return both[len(both) // 2] * 1000, both[-1] * 1000
now = fight(3)
ms = ctypes.c_int()
assert A.lib.nex_link(B.vip, ctypes.byref(ms)) == 1 and B.lib.nex_link(A.vip, ctypes.byref(ms)) == 1, "linked"
print("fight: straight across, %.1f ms (at most %.0f); the server is %.0f ms away" % (now[0], now[1], DELAY * 1000))
assert now[0] < 30, now
alone = fight(2, serve=False)
print("the server away for 2 s: %.1f ms, nothing lost" % alone[0])
assert B.rmc(0x32, 1, struct.pack("<I", room["gid"]) + string("")).u8() == 1; cloud.pump()
assert opponent(A)[0] == 0 and opponent(B)[0] == 0, "parted"
# ---- the connection only while someone is in Online (CloudNet.java: asks cloud_wanted, connects, connects again)
class App:
    """What CloudNet does for one phone, with a network that can be away."""
    def __init__(self, name):
        shutil.copy("libnex.so", os.path.join(work, "lib%s.so" % name))
        self.p = Phone(name, os.path.join(work, "lib%s.so" % name), tempfile.mkdtemp())
        self.on = False; self.network = True; self.made = 0
        assert not self.p.lib.nex_cloud_wanted()
        self.p.login()  # (the game signs in as it starts, to the server inside the app)
    def step(self):
        want = bool(self.p.lib.nex_cloud_wanted())
        if self.on and not (want and self.network): self.drop()
        elif not self.on and want and self.network:
            cloud.add(self.p); self.p.lib.nex_cloud_connected(1); self.on = True; self.made += 1
        self.p.lib.nex_cloud_tick()
    def drop(self):
        cloud.remove(self.p); self.p.lib.nex_cloud_connected(0); self.on = False
    def search(self): assert self.p.raw_call(0x6D, 15, automatchmake_body()) == b"", "the answer waits"
def run(seconds, *apps):
    end = time.time() + seconds
    while time.time() < end:
        for a in apps: a.step()
        cloud.pump(); time.sleep(0.02)
cloud = NodeCloud(os.environ["NODE_BRIDGE"]) if os.environ.get("CLOUD") == "node" else Cloud()
os.environ["TTT2_GAME_KIT"] = "0.10.2-cccccccccccc"; os.environ["TTT2_ONLINE_LINGER_MS"] = "1500"
E, F = App("E"), App("F")
run(2.0, E, F)
assert (E.made, F.made) == (0, 0) and E.p.lines() == [] and not cloud.phones, "an offline player never connects"
print("offline: no connection, though the game signed in to the app's own server")
# a normal start: E opens Online (its fighter select), searches, hosts; F searches before its connection is made
E.p.lib.nex_in_online(1); run(0.2, E, F); assert E.on and not F.on
E.search(); run(0.2, E, F); room = read_holder(answer_of(E.p)); assert room["owner"] == E.p.pid
F.p.lib.nex_in_online(1); F.search(); assert F.p.lines() == [] and not F.on
run(0.2, E, F); joined = read_holder(answer_of(F.p))
assert (joined["gid"], joined["owner"], joined["count"]) == (room["gid"], E.p.pid, 2) and notification_of(E.p)[1] == 1
print("Online opened: connected then, and a search made before the connection finds the other phone's room")
# the match: the title is in another mode for a while; the connection stays, as long as the room does
for a in (E, F): a.p.lib.nex_in_online(0)
run(2.5, E, F); assert E.on and F.on and (E.made, F.made) == (1, 1), "a room keeps the connection"
# the connection is lost in it, and made again: the room is published again, the datagrams go on
F.network = E.network = False; run(0.3, E, F); assert not E.on and not F.on and not cloud.phones
E.network = F.network = True; run(0.3, E, F); assert (E.made, F.made) == (2, 2)
assert cloud.rooms["%08x" % E.p.vip]["gid"] == str(room["gid"]) and cloud.rooms["%08x" % E.p.vip]["filled"] == "2"
E.p.delivered(); F.p.lib.nex_cloud_send(E.p.vip, GAME_PORT, GAME_PORT, b"\x32\xab\x01again", 8); cloud.pump()
assert [d[3] for d in E.p.delivered()] == [b"\x32\xab\x01again"]
print("lost in a match: connected again, the room and the way between the phones are back")
# both leave: a moment later nobody is connected; Online again: connected again, a match again
g = struct.pack("<I", room["gid"])
assert F.p.rmc(0x32, 1, g + string("")).u8() == 1; run(0.1, E, F)
assert notification_of(E.p)[1] == 1  # (F left; what came is read in its order)
assert E.p.rmc(0x15, 2, g).u8() == 1; run(0.5, E, F); assert E.on and F.on, "not at once: a next search comes soon"
run(1.8, E, F); assert not E.on and not F.on and not cloud.phones and not cloud.rooms
E.p.delivered(); F.p.delivered()
for a in (F, E): a.p.lib.nex_in_online(1)
run(0.2, E, F); assert (E.made, F.made) == (3, 3)
F.search(); run(0.2, E, F); room = read_holder(answer_of(F.p)); assert room["owner"] == F.p.pid
E.search(); run(0.2, E, F); joined = read_holder(answer_of(E.p)); assert joined["gid"] == room["gid"] and joined["count"] == 2
print("Online left and opened again: not connected in between, and the phones meet again")
# (E leaves the room, F closes it.) A connection lost while the server looks for a room: asked again on the new one
F.p.delivered(); g = struct.pack("<I", room["gid"])
assert E.p.rmc(0x32, 1, g + string("")).u8() == 1; run(0.1, E, F); F.p.delivered(); assert F.p.rmc(0x15, 2, g).u8() == 1; run(0.1, E, F)
F.p.delivered(); F.search(); run(0.2, E, F); room = read_holder(answer_of(F.p)); E.p.delivered()
E.search(); asked = E.p.lines(); assert len(asked) == 1 and asked[0].startswith("find "); E.drop()  # (on its way: lost)
run(0.3, E, F); joined = read_holder(answer_of(E.p)); assert joined["gid"] == room["gid"], "asked again"
print("lost while searching: asked again, and found")
# no network at all: the game gets its own room after the wait, on the server as soon as there is a connection
g = struct.pack("<I", room["gid"])
assert E.p.rmc(0x32, 1, g + string("")).u8() == 1; run(0.1, E, F); F.p.delivered(); assert F.p.rmc(0x15, 2, g).u8() == 1; run(0.1, E, F); E.p.delivered()
E.network = False; run(0.1, E); E.search(); run(5.3, E); own = read_holder(answer_of(E.p)); assert own["owner"] == E.p.pid
E.network = True; run(0.3, E); assert cloud.rooms["%08x" % E.p.vip]["gid"] == str(own["gid"])
print("no network: the game hosts after the wait, and is found once there is one")
print("two phones: ALL OK")
sys.stdout.flush()
os._exit(0)  # (the links' threads run on)
