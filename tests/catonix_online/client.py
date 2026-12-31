import ctypes, struct, hashlib, hmac, os, sys
from Crypto.Cipher import ARC4
lib = ctypes.CDLL('./libnex.so')
lib.nex_handle.restype = ctypes.c_int
AK = b"0f037f64"
SERVER = 0x0A4F0001
ME, MYPORT = 0x0A4F0203, 50000
# MINOR=0 talks as Tekken Tag Tournament 2 does (PRUDP minor version 0, old-style signatures: CONNECT and its
# acknowledgement with no connection signature, later packets both ways with the server's SYN/ACK one).
MINOR = int(os.environ.get("MINOR", "3"))
OLD = MINOR < 2

def sig(header_tail, session_key, conn_sig, options, payload):
    key = hashlib.md5(AK).digest()
    m = hmac.new(key, digestmod=hashlib.md5)
    m.update(header_tail); m.update(session_key); m.update(struct.pack("<I", sum(AK)))
    m.update(conn_sig); m.update(options); m.update(payload)
    return m.digest()

def opts(t, minor=3, funcs=0, csig=bytes(16), useq=0, msub=0, frag=0):
    o = b""
    if t in (0, 1):
        o += struct.pack("<BBI", 0, 4, minor | funcs << 8) + struct.pack("<BB", 1, 16) + csig
        if t == 1: o += struct.pack("<BBH", 3, 2, useq)
        o += struct.pack("<BBB", 4, 1, msub)
    elif t == 2:
        o += struct.pack("<BBB", 2, 1, frag)
    return o

def packet(t, flags, src, dst, session, pid, payload, skey, csig_for_sig, **kw):
    o = opts(t, **kw)
    tail = struct.pack("<BBHBBH", src, dst, t | flags << 4, session, 0, pid)
    s = sig(tail, skey, csig_for_sig, o, payload)
    return b"\xEA\xD0" + struct.pack("<BBH", 1, len(o), len(payload)) + tail + s + o + payload

def parse(d):
    out = []; at = 0
    while at < len(d):
        assert d[at:at+2] == b"\xEA\xD0", d[at:at+8].hex()
        ver, osz, psz = struct.unpack_from("<BBH", d, at+2)
        src, dst, tf, sess, sub, pid = struct.unpack_from("<BBHBBH", d, at+6)
        s = d[at+14:at+30]; o = d[at+30:at+30+osz]; p = d[at+30+osz:at+30+osz+psz]
        out.append(dict(type=tf & 15, flags=tf >> 4, src=src, dst=dst, session=sess, id=pid, sig=s, opts=o, payload=p,
                        tail=d[at+6:at+14]))
        at += 30 + osz + psz
    return out

def send(port, data):
    buf = ctypes.create_string_buffer(65536)
    n = lib.nex_handle(port, ME, MYPORT, data, len(data), buf, 65536)
    raw = buf.raw[:n]; res = []; at = 0
    while at < n:
        l = struct.unpack_from("<I", raw, at)[0]; res.append(raw[at+4:at+4+l]); at += 4 + l
    pk = []
    for r in res: pk += parse(r)
    return pk

def check(p, skey, csig):
    exp = sig(p["tail"], skey, csig, p["opts"], p["payload"])
    assert exp == p["sig"], "bad signature on type %d flags %x" % (p["type"], p["flags"])

def conn_sig(addr, port):
    return hmac.new(bytes.fromhex("26c31f381e46d6eb38e1af6ab70d11"), struct.pack(">IH", addr, port), hashlib.md5).digest()

def rmc_req(proto, call, method, body):
    m = struct.pack("<BII", proto | 0x80, call, method) + body
    return struct.pack("<I", len(m)) + m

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

def connect(port, payload=b"", skey=b""):
    CLIENT, SERVERSTREAM = 0xA0 | 15, 0xA0 | 1   # stream type 10, ports 15 / 1
    pk = send(port, packet(0, 4, CLIENT, SERVERSTREAM, 0, 0, b"", b"", b"", minor=MINOR))
    assert len(pk) == 1 and pk[0]["type"] == 0 and pk[0]["flags"] & 1, pk
    check(pk[0], b"", b"")
    o = pk[0]["opts"]; server_sig = o[o.index(bytes([1, 16])) + 2:][:16]
    mine = conn_sig(SERVER, port)
    pk = send(port, packet(1, 2 | 4 | 8, CLIENT, SERVERSTREAM, 0x42, 1, payload, b"", b"" if OLD else server_sig,
                           csig=mine, useq=7, minor=MINOR))
    assert len(pk) == 1 and pk[0]["type"] == 1 and pk[0]["id"] == 1, pk
    # what a PRUDP client checks in the CONNECT/ACK
    check(pk[0], b"", b"" if OLD else mine)
    assert pk[0]["session"] == 0x42, pk[0]["session"]
    o = pk[0]["opts"]
    assert o[o.index(bytes([1, 16])) + 2:][:16] == bytes(16), "CONNECT/ACK connection signature not zero"
    assert struct.unpack_from("<I", o, o.index(bytes([0, 4])) + 2)[0] & 0xFF == MINOR
    return CLIENT, SERVERSTREAM, server_sig, server_sig if OLD else mine, pk[0]["payload"]

def call(port, st, request, skey, enc, dec, pid=2):
    CLIENT, SERVERSTREAM, server_sig, mine = st
    data = enc.encrypt(request)
    pk = send(port, packet(2, 2 | 4 | 8, CLIENT, SERVERSTREAM, 0x42, pid, data, skey, server_sig))
    acks = [p for p in pk if p["flags"] & 1]; datas = [p for p in pk if not p["flags"] & 1]
    assert acks and acks[0]["id"] == pid, pk
    for p in pk: check(p, skey, mine)
    msg = b"".join(dec.decrypt(p["payload"]) for p in datas)
    return msg

# ---- authentication ----
CLIENT, SS, ssig, mine, _ = connect(60000)
enc = ARC4.new(b"CD&ML"); dec = ARC4.new(b"CD&ML")
pid = lib.nex_pid(); pw = ctypes.create_string_buffer(64); lib.nex_password(pw); pw = pw.value
body = string(str(pid)) + string("AuthenticationInfo") + struct.pack("<II", 0, 0)
resp = call(60000, (CLIENT, SS, ssig, mine), rmc_req(0xA, 1, 2, body), b"", enc, dec)
r = R(resp); size = r.u32(); proto = r.u8(); ok = r.u8(); callid = r.u32(); method = r.u32()
assert ok == 1 and method == 0x8002, (ok, hex(method))
result = r.u32(); rpid = r.u32(); ticket = r.buf(); main = r.str(); nspecial = r.u32(); special = r.str(); name = r.str()
print("LoginEx:", hex(result), rpid, main, special, name)
assert result == 0x10001 and rpid == pid
key = pw
for i in range(65000 + pid % 1024): key = hashlib.md5(key).digest()
assert hmac.new(key, ticket[:-16], hashlib.md5).digest() == ticket[-16:], "ticket MAC"
plain = ARC4.new(key).decrypt(ticket[:-16]); t = R(plain)
session_key = t.take(32); target = t.u32(); internal = t.buf()
print("ticket: target", target, "internal", len(internal))
# ---- secure ----
sub = struct.pack("<III", pid, 77, 0x12345678)
kenc = ARC4.new(session_key).encrypt(sub); kenc += hmac.new(session_key, kenc, hashlib.md5).digest()
payload = struct.pack("<I", len(internal)) + internal + struct.pack("<I", len(kenc)) + kenc
CLIENT, SS, ssig, mine, answer = connect(60001, payload)
assert answer == struct.pack("<II", 4, 0x12345679), answer.hex()
enc = ARC4.new(session_key); dec = ARC4.new(session_key)
url = "prudp:/address=192.168.1.5;port=52000;Pl=2;natf=0;natm=0;pmp=0;sid=15;type=2;upnp=0"
body = struct.pack("<I", 1) + string(url) + string("NintendoLoginData") + struct.pack("<II", 8, 4) + b"\0\0\0\0"
resp = call(60001, (CLIENT, SS, ssig, mine), rmc_req(0xB, 1, 4, body), session_key, enc, dec)
r = R(resp); r.u32(); r.u8(); ok = r.u8(); r.u32(); m = r.u32(); res = r.u32(); cid = r.u32(); pub = r.str()
print("RegisterEx:", hex(res), cid, pub)
assert ok == 1 and res == 0x10001
# an unknown call: NotImplemented
resp = call(60001, (CLIENT, SS, ssig, mine), rmc_req(0x6D, 2, 6, b"\x01\x02"), session_key, enc, dec, pid=3)
r = R(resp); r.u32(); proto = r.u8(); ok = r.u8(); err = r.u32()
print("unknown call ->", "ok" if ok else hex(err))
assert ok == 0 and err == 0x80010002
# the game's first DataStore call (from its log): PrepareGetObject for its own persistence slot 0 -> NotFound
body = struct.pack("<QIIHQ", 0, 0, pid, 0, 0)
resp = call(60001, (CLIENT, SS, ssig, mine), rmc_req(0x73, 3, 25, body), session_key, enc, dec, pid=4)
r = R(resp); r.u32(); proto = r.u8(); ok = r.u8(); err = r.u32()
print("PrepareGetObject ->", "ok" if ok else hex(err))
assert proto == 0x73 and ok == 0 and err == 0x80690004
# then, as in the game's build 10 log: PreparePostObject "LICENSE DATA" (its 54 bytes), the upload, CompletePostObject
lib.nex_http.restype = ctypes.c_int
def http(method, url, body=b""):
    out = ctypes.create_string_buffer(1 << 20); st = ctypes.c_int(0)
    n = lib.nex_http(method.encode(), url.encode(), body, len(body), out, 1 << 20, ctypes.byref(st))
    return n, st.value, out.raw[:max(n, 0)]
post = bytes.fromhex("7c0d00000d004c4943454e53452044415441000000000000000000000000000000020000006d01000000000000000000000000000001")
resp = call(60001, (CLIENT, SS, ssig, mine), rmc_req(0x73, 5, 24, post), session_key, enc, dec, pid=5)
r = R(resp); r.u32(); proto = r.u8(); ok = r.u8(); r.u32(); r.u32()
assert ok == 1, resp.hex()
data_id = struct.unpack("<Q", r.take(8))[0]; url = r.str(); nh = r.u32(); nf = r.u32(); ca = r.buf()
print("PreparePostObject ->", data_id, url)
assert url.startswith("http://10.79.0.1:60002/datastore/") and nh == 0 and nf == 0 and ca == b""
licence = bytes(range(256)) * 13 + b"x" * 124  # 3452 bytes, as the game said
boundary = b"------catonixtest"
form = (b"--" + boundary[2:] + b'\r\nContent-Disposition: form-data; name="file"; filename="file"\r\n'
        b"Content-Type: application/octet-stream\r\n\r\n" + licence + b"\r\n--" + boundary[2:] + b"--\r\n")
n, st, _ = http("POST", url, form)
assert st in (204, 200, 201), st  # (the first upload is answered 204, as S3)
assert http("POST", "http://example.com/x")[0] == -1  # not the server's: not answered here
resp = call(60001, (CLIENT, SS, ssig, mine), rmc_req(0x73, 6, 26, struct.pack("<QB", data_id, 1)), session_key, enc, dec, pid=6)
r = R(resp); r.u32(); r.u8(); ok = r.u8()
assert ok == 1, resp.hex()
body = struct.pack("<QIIHQ", 0, 0, pid, 0, 0)
resp = call(60001, (CLIENT, SS, ssig, mine), rmc_req(0x73, 7, 25, body), session_key, enc, dec, pid=7)
r = R(resp); r.u32(); r.u8(); ok = r.u8(); r.u32(); r.u32()
assert ok == 1, resp.hex()
gurl = r.str(); r.u32(); size = r.u32(); r.buf()
n, st, got = http("GET", gurl)
print("PrepareGetObject again ->", gurl, size, "GET", st, n)
assert st == 200 and got == licence and size == len(licence)
# (CATONIX) Matchmaking, as build 15's game asked next: AutoMatchmakeWithSearchCriteria_Postpone with its two search
# criteria (the start of its 439 bytes, from its log) and a NEX 3.0 MatchmakeSession; the answer is that session,
# made with the game as owner and host, alone, with a 32-byte session key.
def criteria(mode):
    attribs = [b"1013", b"44", b"0", b"0", b"0", b""]
    out = struct.pack("<I", len(attribs)) + b"".join(string(a.decode()) if a else b"\x01\x00\x00" for a in attribs)
    return out + string(mode) + b"\x01\x00\x00" + b"\x01\x00\x00" + string("1") + b"\x01\x01\x01" + struct.pack("<I", 1)
gathering = struct.pack("<IIIHHIIII", 0, 0, 0, 2, 2, 0, 0, 0x200, 0) + b"\x00\x00"  # empty description
session = gathering + struct.pack("<II", 4, 3) + struct.pack("<III", 1013, 44, 0) + b"\x01" + struct.pack("<I", 1)
session += struct.pack("<I", 0) + struct.pack("<I", 0) + struct.pack("<I", 0)  # app buffer, count, session key
holder = string("MatchmakeSession") + struct.pack("<II", len(session) + 4, len(session)) + session
body = struct.pack("<I", 2) + criteria("4") + criteria("4") + holder + b"\x00\x00"
assert body[:len(bytes.fromhex("0200000006000000050031303133000300343400020030000200300002003000010000020034000100000100000200310001010101000000"))] == bytes.fromhex("0200000006000000050031303133000300343400020030000200300002003000010000020034000100000100000200310001010101000000")
resp = call(60001, (CLIENT, SS, ssig, mine), rmc_req(0x6D, 8, 15, body), session_key, enc, dec, pid=8)
r = R(resp); r.u32(); r.u8(); ok = r.u8(); r.u32(); r.u32()
assert ok == 1, resp.hex()
assert r.str() == "MatchmakeSession"; plus4 = r.u32(); d = r.buf(); assert plus4 == len(d) + 4
g = R(d); gid, owner, host = g.u32(), g.u32(), g.u32(); g.u16(); g.u16(); g.u32(); g.u32(); g.u32(); g.u32(); g.str()
assert gid != 0 and owner == pid and host == pid, (gid, owner, host, pid)
assert g.u32() == 4 and [g.u32() for _ in range(g.u32())] == [1013, 44, 0] and g.u8() == 1 and g.u32() == 1
g.buf(); count = g.u32(); key = g.buf()
assert count == 1 and len(key) == 32 and g.a == len(d), (count, len(key), g.a, len(d))
print("AutoMatchmakeWithSearchCriteria_Postpone -> session", gid, "hosted by the game, key 32 bytes")
# (CATONIX) The rest of a lobby and a match, end to end: the game's own UpdateMatchmakeSession from build 16's log
# (361 bytes, its session 65536), then every other call a host makes in a lobby, a match and after it (synthetic,
# from the Nintendo wiki's method lists), each answered with success and the reply's fields checked.
seq = [9]
def rmc(proto, method, body):
    n = seq[0]; seq[0] += 1
    resp = call(60001, (CLIENT, SS, ssig, mine), rmc_req(proto, n, method, body), session_key, enc, dec, pid=n)
    r = R(resp); r.u32(); r.u8(); okk = r.u8()
    if not okk: raise AssertionError("protocol 0x%X method %d -> error 0x%08x" % (proto, method, r.u32()))
    r.u32(); r.u32()
    return r
def lst(r): return [r for _ in range(r.u32())]
m14 = bytes.fromhex(
    "11004d617463686d616b6553657373696f6e00520100004e010000000001000030303c0030303c0100020008000000000000"
    "0020000000000000000a00545454325f524f4f4d000100000006000000f50300000000000003000000000000000000000000"
    "0000000101000000d100000054545432506c6179657200700123df0808010100003a312d332d302d302d302d302d332d3830"
    "2d302d3100000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000001301000000000003000000000000000000000350000000000001000000010000010000"
    "0000000000000000000000000000000000000000000100000020000000c4f7f21edb7daa76a0ae4e89229793fa146fc5aea0"
    "399654875dc54812ce2459")
assert len(m14) == 361
# (the game's session was 65536 in its log; this run's is gid: session IDs now carry the phone's address)
at = 2 + len(b"MatchmakeSession\0") + 8
m14 = m14[:at] + struct.pack("<I", gid) + m14[at + 4:]
rmc(0x6D, 14, m14)                                                 # UpdateMatchmakeSession (the game's own)
g = struct.pack("<I", gid)
r = rmc(0x15, 21, g); assert r.u8() == 1 and r.str() == "MatchmakeSession"  # FindBySingleID: the updated session
r.u32(); d2 = r.buf()
# the update was kept, with this server's participation count (1) and session key (the game's last 32 bytes replaced)
assert len(d2) == len(m14) - at and d2[:-36] == m14[at:-36] and d2[-36:-32] == struct.pack("<I", 32), "the update was kept"
assert d2[-32:] == key, "the session key stays the server's"
rmc(0x6D, 2, g); rmc(0x6D, 1, g)                                   # Open/CloseParticipation
rmc(0x6D, 8, g + struct.pack("<II", 0, 5))                         # ModifyCurrentGameAttribute
rmc(0x6D, 9, struct.pack("<II I", 1, 2, 3) + string("x"))           # UpdateNotificationData
assert rmc(0x6D, 13, struct.pack("<I", 0)).u32() == 0              # GetlstFriendNotificationData: none
assert rmc(0x6D, 16, struct.pack("<II", 1, pid)).u32() == 0        # GetPlayingSession: none
r = rmc(0x6D, 30, g + string("") + b"\x00"); assert len(r.buf()) == 32  # JoinMatchmakeSessionEx: the session key
r = rmc(0x15, 13, g); assert r.u32() == 1 and r.u32() == pid       # GetParticipants: the host alone
r = rmc(0x15, 41, g); urls = [r.str() for _ in range(r.u32())]; assert len(urls) == 1 and "address=10.79." in urls[0], urls
r = rmc(0x15, 29, g); assert r.u8() == 1                           # GetState
rmc(0x15, 30, g + struct.pack("<I", 2)); r = rmc(0x15, 29, g); r.u8(); assert r.u32() == 2  # SetState kept
rmc(0x15, 40, g)                                                   # UpdateSessionHostV1
r = rmc(0x15, 15, g); assert r.u32() == 1 and r.u32() == pid       # GetDetailedParticipants
r = rmc(0x32, 4, struct.pack("<II", 1, gid)); assert r.u32() == 1 and r.u32() == gid and r.u32() == 1  # GatheringURLs
assert rmc(0x15, 22, struct.pack("<III", pid, 0, 10)).u32() == 1   # FindByOwner: the one session
assert rmc(0x6D, 4, b"").u32() == 0                                # BrowseMatchmakeSession: none
r = rmc(0x3, 6, b""); r.u32(); r.take(8); r.str(); r.u16(); r.u32(); assert r.u32() == 0x10100600  # GetRelaySignatureKey
r = rmc(0xB, 3, struct.pack("<II", 1, pid)); assert r.u8() == 1 and r.u32() == 1  # RequestURLs: own station
uid = rmc(0x6E, 1, b"").take(8); assert len(uid) == 8              # AcquireNexUniqueId
rmc(0x70, 1, struct.pack("<II BB I B Q Q", 7, 1234, 0, 0, 1, 3, 0, 1))  # UploadScore category 7
r = rmc(0x70, 9, struct.pack("<B I BBBBIB Q I", 0, 7, 0, 0, 0, 0, 0, 10, 1, pid))  # GetRanking category 7
assert r.u32() == 1 and r.u32() == pid; r.take(8); assert r.u32() == 1 and r.u32() == 7 and r.u32() == 1234
assert rmc(0x70, 9, struct.pack("<B I BBBBIB Q I", 0, 8, 0, 0, 0, 0, 0, 10, 1, pid)).u32() == 0  # another: empty
r = rmc(0x73, 12, b"\x00" * 64); assert r.u32() == 0 and r.u32() == 0  # SearchObject: none
r = rmc(0x73, 29, struct.pack("<IH", pid, 0)); assert r.u32() == pid and r.u16() == 0  # GetPersistenceInfo slot 0
assert rmc(0x32, 1, g + string("")).u8() == 1                      # EndParticipation
assert rmc(0x15, 2, g).u8() == 1                                   # UnregisterGathering
print("lobby and match flow: %d calls answered" % (seq[0] - 9))
# (CATONIX) The NAT check, as build 13's game asked next: nncs1/nncs2 resolve to the app's server, and each type
# is answered from the documented address and port, with the game's own address and port as its external ones.
lib.nex_address_of.restype = ctypes.c_uint
S1, S2 = lib.nex_address_of(b"nncs1.app.nintendowifi.net"), lib.nex_address_of(b"nncs2.app.nintendowifi.net")
assert (S1, S2) == (0x0A4F0001, 0x0A4F0002) and lib.nex_address_of(b"example.com") == 0
me, my_port = 0x0A4F07CA, 54683
for to, port, typ, want in [(S1, 10025, 1, (S1, 10025)), (S1, 10025, 2, (S2, 10125)), (S1, 10025, 3, (S1, 10125)),
                            (S1, 10025, 4, (S1, 10025)), (S2, 10125, 5, (S2, 10125)), (S1, 10025, 101, (S1, 10025)),
                            (S1, 10025, 102, (S1, 10125)), (S1, 10025, 103, (S1, 10025))]:
    out = ctypes.create_string_buffer(16); fa = ctypes.c_uint(0); fp = ctypes.c_int(0)
    req = struct.pack(">IIII", typ, 0, 0, 0)
    n = lib.nex_nat(to, port, me, my_port, req, 16, out, ctypes.byref(fa), ctypes.byref(fp))
    assert n == 16, (typ, n)
    t, ext_port, ext_ip, server = struct.unpack(">IIII", out.raw)
    assert (t, ext_port, ext_ip, server) == (typ, my_port, me, to), (typ, out.raw.hex())
    assert (fa.value, fp.value) == want, (typ, fa.value, fp.value)
# (build 14's game also probed port 33335: answered too; a non-NAT datagram there is not)
out = ctypes.create_string_buffer(16); fa = ctypes.c_uint(0); fp = ctypes.c_int(0)
assert lib.nex_nat(S1, 33335, me, my_port, struct.pack(">IIII", 1, 0, 0, 0), 16, out, ctypes.byref(fa), ctypes.byref(fp)) == 16
assert (fa.value, fp.value) == (S1, 33335)
assert lib.nex_nat(S1, 60001, me, my_port, struct.pack(">IIII", 1, 0, 0, 0), 16, out, ctypes.byref(fa), ctypes.byref(fp)) == -1
print("NAT check: types 1-5 and 101-103 answered")
print("ALL OK")
