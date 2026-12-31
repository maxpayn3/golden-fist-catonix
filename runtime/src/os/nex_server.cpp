// (CATONIX) The game's online server, inside the app: see nex_server.h.
//
// Ported from kinnay's NintendoClients (MIT License, Copyright (c) 2017 Yannik Marchand): nintendo/nex/prudp.py
// (PRUDP v1 packets, signatures, payload encryption, the server side of the handshake), kerberos.py and rmc.py.

#include "os/nex_server.h"

#include "host/digest.h"

#include <algorithm>
#include <atomic>
#include <array>
#include <chrono>
#include <cctype>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <mutex>
#include <random>
#include <string_view>
#include <tuple>

namespace cafe::online {
namespace {

// ---- the title's identity (Pretendo's nex-viewer and kinnay's nexwiiu.json: game server ID 10100600) ----
constexpr char kAccessKey[] = "0f037f64";
constexpr uint32_t kSecurePid = 2;  // the secure server's own principal ID, as Nintendo's servers had it
constexpr char kServerName[] = "branch:origin/release/ngs/3.4.x.3 build:3_4_13_3_0";
constexpr size_t kKerberosKeySize = 32;
constexpr size_t kFragmentSize = 1300;

// ---- PRUDP ----
enum : uint8_t { kSyn = 0, kConnect = 1, kData = 2, kDisconnect = 3, kPing = 4 };
enum : uint16_t { kFlagAck = 1, kFlagReliable = 2, kFlagNeedAck = 4, kFlagHasSize = 8, kFlagMultiAck = 0x200 };
enum : uint8_t { kOptSupport = 0, kOptConnectionSig = 1, kOptFragmentId = 2, kOptUnreliableSeq = 3, kOptMaxSubstream = 4 };

// ---- results ----
constexpr uint32_t kSuccess = 0x00010001;
constexpr uint32_t kNotImplemented = 0x80010002;
constexpr uint32_t kDataStoreNotFound = 0x80690004;  // DataStore::NotFound

using Bytes = std::vector<uint8_t>;

// ---------------------------------------------------------------- crypto
std::array<uint8_t, 16> md5(std::span<const uint8_t> data) { return host::digest<16>(data); }

std::array<uint8_t, 16> hmac_md5(std::span<const uint8_t> key_in, std::span<const uint8_t> data) {
    std::array<uint8_t, 64> key{};
    if (key_in.size() > 64) {
        const auto k = md5(key_in);
        std::copy(k.begin(), k.end(), key.begin());
    } else {
        std::copy(key_in.begin(), key_in.end(), key.begin());
    }
    Bytes inner(64 + data.size()), outer(64 + 16);
    for (int i = 0; i < 64; ++i) {
        inner[i] = key[i] ^ 0x36;
        outer[i] = key[i] ^ 0x5c;
    }
    std::copy(data.begin(), data.end(), inner.begin() + 64);
    const auto ih = md5(inner);
    std::copy(ih.begin(), ih.end(), outer.begin() + 64);
    return md5(outer);
}

class Rc4 {
public:
    Rc4() { set_key(std::span<const uint8_t>{}); }
    explicit Rc4(std::span<const uint8_t> key) { set_key(key); }
    void set_key(std::span<const uint8_t> key) {
        for (int i = 0; i < 256; ++i) s_[i] = static_cast<uint8_t>(i);
        i_ = j_ = 0;
        if (key.empty()) return;
        uint8_t j = 0;
        for (int i = 0; i < 256; ++i) {
            j = static_cast<uint8_t>(j + s_[i] + key[i % key.size()]);
            std::swap(s_[i], s_[j]);
        }
    }
    void apply(uint8_t* data, size_t size) {
        for (size_t n = 0; n < size; ++n) {
            i_ = static_cast<uint8_t>(i_ + 1);
            j_ = static_cast<uint8_t>(j_ + s_[i_]);
            std::swap(s_[i_], s_[j_]);
            data[n] ^= s_[static_cast<uint8_t>(s_[i_] + s_[j_])];
        }
    }

private:
    uint8_t s_[256];
    uint8_t i_ = 0, j_ = 0;
};

std::span<const uint8_t> as_bytes(std::string_view s) { return {reinterpret_cast<const uint8_t*>(s.data()), s.size()}; }

// Kerberos: RC4 with the key, then an HMAC-MD5 of the encrypted bytes after them.
Bytes kerberos_encrypt(std::span<const uint8_t> key, std::span<const uint8_t> data) {
    Bytes out(data.begin(), data.end());
    Rc4(key).apply(out.data(), out.size());
    const auto mac = hmac_md5(key, out);
    out.insert(out.end(), mac.begin(), mac.end());
    return out;
}
bool kerberos_decrypt(std::span<const uint8_t> key, std::span<const uint8_t> data, Bytes& out) {
    if (data.size() < 16) return false;
    const auto body = data.first(data.size() - 16);
    const auto mac = hmac_md5(key, body);
    if (!std::equal(mac.begin(), mac.end(), data.end() - 16)) return false;
    out.assign(body.begin(), body.end());
    Rc4(key).apply(out.data(), out.size());
    return true;
}

// The user's key from their NEX password: MD5, 65000 + pid % 1024 times (kerberos.KeyDerivationOld).
Bytes derive_key(std::string_view password, uint32_t pid) {
    Bytes key(password.begin(), password.end());
    for (uint32_t i = 0; i < 65000 + pid % 1024; ++i) {
        const auto d = md5(key);
        key.assign(d.begin(), d.end());
    }
    return key;
}

// ---------------------------------------------------------------- byte streams (NEX: little-endian)
struct Out {
    Bytes b;
    Out& u8(uint8_t v) { b.push_back(v); return *this; }
    Out& u16(uint16_t v) { return u8(v & 0xFF).u8(v >> 8); }
    Out& u32(uint32_t v) { return u16(v & 0xFFFF).u16(v >> 16); }
    Out& u64(uint64_t v) { return u32(static_cast<uint32_t>(v)).u32(static_cast<uint32_t>(v >> 32)); }
    Out& raw(std::span<const uint8_t> d) { b.insert(b.end(), d.begin(), d.end()); return *this; }
    Out& buffer(std::span<const uint8_t> d) { return u32(static_cast<uint32_t>(d.size())).raw(d); }
    Out& string(std::string_view s) {
        if (s.empty()) return u16(0);
        u16(static_cast<uint16_t>(s.size() + 1)).raw(as_bytes(s));
        return u8(0);
    }
};
struct In {
    std::span<const uint8_t> d;
    size_t at = 0;
    bool bad = false;
    bool need(size_t n) {
        if (bad || at + n > d.size()) bad = true;
        return !bad;
    }
    uint8_t u8() { return need(1) ? d[at++] : 0; }
    uint16_t u16() { const uint16_t v = u8(); return static_cast<uint16_t>(v | u8() << 8); }
    uint32_t u32() { const uint32_t v = u16(); return v | static_cast<uint32_t>(u16()) << 16; }
    uint64_t u64() { const uint64_t v = u32(); return v | static_cast<uint64_t>(u32()) << 32; }
    std::span<const uint8_t> take(size_t n) {
        if (!need(n)) return {};
        const auto s = d.subspan(at, n);
        at += n;
        return s;
    }
    std::span<const uint8_t> buffer() { return take(u32()); }
    std::string string() {
        const auto s = take(u16());
        std::string out(s.begin(), s.end());
        while (!out.empty() && out.back() == '\0') out.pop_back();
        return out;
    }
    size_t left() const { return bad ? 0 : d.size() - at; }
};

// A NEX DateTime of now (seconds | minutes << 6 | hours << 12 | day << 17 | month << 22 | year << 26).
uint64_t nex_now() {
    const std::time_t t = std::time(nullptr);
    std::tm tm{};
#if defined(_WIN32)
    gmtime_s(&tm, &t);
#else
    gmtime_r(&t, &tm);
#endif
    return static_cast<uint64_t>(tm.tm_sec) | static_cast<uint64_t>(tm.tm_min) << 6 |
           static_cast<uint64_t>(tm.tm_hour) << 12 | static_cast<uint64_t>(tm.tm_mday) << 17 |
           static_cast<uint64_t>(tm.tm_mon + 1) << 22 | static_cast<uint64_t>(tm.tm_year + 1900) << 26;
}

std::string ip_text(uint32_t a) {
    char s[16];
    std::snprintf(s, sizeof s, "%u.%u.%u.%u", a >> 24, (a >> 16) & 0xFF, (a >> 8) & 0xFF, a & 0xFF);
    return s;
}

std::string hex(std::span<const uint8_t> d, size_t max = 96) {
    static const char kDigits[] = "0123456789abcdef";
    std::string s;
    for (size_t i = 0; i < d.size() && i < max; ++i) {
        s += kDigits[d[i] >> 4];
        s += kDigits[d[i] & 15];
    }
    if (d.size() > max) s += "...";
    return s;
}

// ---------------------------------------------------------------- PRUDP v1 packets
struct Packet {
    uint8_t type = 0;
    uint16_t flags = 0;
    uint8_t source = 0, dest = 0;  // port | type << 4
    uint8_t session = 0, substream = 0;
    uint16_t id = 0;
    uint8_t fragment = 0;
    std::array<uint8_t, 16> signature{};
    std::array<uint8_t, 16> connection_sig{};
    uint8_t minor_version = 0;
    uint32_t functions = 0;
    uint8_t max_substream = 0;
    uint16_t unreliable_seq = 0;
    Bytes payload;
    // A packet read off the wire keeps its own header and option bytes: its signature covers them as sent, whatever
    // the order or set of options the game wrote.
    bool from_wire = false;
    Bytes wire_header, wire_options;
};

Bytes encode_options(const Packet& p) {
    Out o;
    if (p.type == kSyn || p.type == kConnect) {
        o.u8(kOptSupport).u8(4).u32(p.minor_version | p.functions << 8);
        o.u8(kOptConnectionSig).u8(16).raw(p.connection_sig);
        if (p.type == kConnect) o.u8(kOptUnreliableSeq).u8(2).u16(p.unreliable_seq);
        o.u8(kOptMaxSubstream).u8(1).u8(p.max_substream);
    } else if (p.type == kData) {
        o.u8(kOptFragmentId).u8(1).u8(p.fragment);
    }
    return o.b;
}

// The 8 header bytes after version, option size and payload size: what the signature covers of the header.
Bytes header_tail(const Packet& p) {
    Out o;
    o.u8(p.source).u8(p.dest).u16(static_cast<uint16_t>(p.type | p.flags << 4)).u8(p.session).u8(p.substream).u16(p.id);
    return o.b;
}

std::array<uint8_t, 16> signature(const Packet& p, std::span<const uint8_t> session_key,
                                  std::span<const uint8_t> connection_sig) {
    const auto key = md5(as_bytes(kAccessKey));
    uint32_t sum = 0;
    for (const char c : std::string_view(kAccessKey)) sum += static_cast<uint8_t>(c);
    Out d;
    d.raw(p.from_wire ? p.wire_header : header_tail(p)).raw(session_key).u32(sum).raw(connection_sig);
    d.raw(p.from_wire ? p.wire_options : encode_options(p)).raw(p.payload);
    return hmac_md5(key, d.b);
}

Bytes encode(const Packet& p) {
    const Bytes options = encode_options(p);
    Out o;
    o.u8(0xEA).u8(0xD0).u8(1).u8(static_cast<uint8_t>(options.size())).u16(static_cast<uint16_t>(p.payload.size()));
    o.raw(header_tail(p)).raw(p.signature).raw(options).raw(p.payload);
    return o.b;
}

bool decode(std::span<const uint8_t> data, std::vector<Packet>& out, std::string& error) {
    In in{data};
    while (in.left() > 0) {
        if (in.u8() != 0xEA || in.u8() != 0xD0) {
            error = "not PRUDP v1 (no EA D0)";
            return false;
        }
        if (in.u8() != 1) {
            error = "PRUDP version is not 1";
            return false;
        }
        const uint8_t option_size = in.u8();
        const uint16_t payload_size = in.u16();
        Packet p;
        p.from_wire = true;
        if (in.left() >= 8) p.wire_header.assign(data.begin() + in.at, data.begin() + in.at + 8);
        p.source = in.u8();
        p.dest = in.u8();
        const uint16_t tf = in.u16();
        p.type = tf & 0xF;
        p.flags = tf >> 4;
        p.session = in.u8();
        p.substream = in.u8();
        p.id = in.u16();
        const auto sig = in.take(16);
        if (!in.bad) std::copy(sig.begin(), sig.end(), p.signature.begin());
        const auto options = in.take(option_size);
        p.wire_options.assign(options.begin(), options.end());
        In opt{options};
        while (opt.left() > 0) {
            const uint8_t kind = opt.u8(), size = opt.u8();
            const auto v = opt.take(size);
            if (opt.bad) break;
            In vi{v};
            switch (kind) {
            case kOptSupport: {
                const uint32_t s = vi.u32();
                p.minor_version = s & 0xFF;
                p.functions = s >> 8;
                break;
            }
            case kOptConnectionSig:
                if (v.size() == 16) std::copy(v.begin(), v.end(), p.connection_sig.begin());
                break;
            case kOptFragmentId: p.fragment = vi.u8(); break;
            case kOptUnreliableSeq: p.unreliable_seq = vi.u16(); break;
            case kOptMaxSubstream: p.max_substream = vi.u8(); break;
            default: break;
            }
        }
        const auto payload = in.take(payload_size);
        if (in.bad || opt.bad) {
            error = "truncated packet";
            return false;
        }
        p.payload.assign(payload.begin(), payload.end());
        out.push_back(std::move(p));
    }
    return true;
}

const char* type_name(uint8_t t) {
    static const char* const kNames[] = {"SYN", "CONNECT", "DATA", "DISCONNECT", "PING", "USER", "ROUTE", "RAW"};
    return t < 8 ? kNames[t] : "?";
}

// ---------------------------------------------------------------- the server's state
std::mutex g_mutex;

struct Client {
    uint16_t server_port = 0;
    uint8_t server_stream = 0;      // the server's port | type << 4 (the game's destination)
    uint8_t client_stream = 0;      // the game's port | type << 4
    uint8_t local_session = 0, remote_session = 0;
    std::array<uint8_t, 16> our_sig{};    // what we sent in SYN/ACK
    std::array<uint8_t, 16> their_sig{};  // what the game sent in CONNECT
    uint8_t minor_version = 0;
    uint32_t functions = 0;
    uint8_t max_substream = 0;
    // PRUDP minor versions 0 and 1 sign the old way, as Nintendo's NEX 3.0 servers did for this game: CONNECT and
    // its acknowledgement with no connection signature, every later packet with the server's own one (the SYN/ACK's).
    // Version 2 and up: CONNECT/ACK and later packets with the game's (the CONNECT's).
    bool old_signatures = false;
    unsigned told = 0;              // which kinds of signature check were already logged (one bit per type)
    Bytes session_key;              // empty on the authentication server
    Rc4 send_rc4, recv_rc4;         // reliable substream 0
    uint16_t next_send = 1;         // reliable substream 0
    uint16_t next_recv = 2;         // (the CONNECT was 1)
    std::map<uint16_t, Packet> early;
    Bytes fragments;
    uint32_t pid = 0, cid = 0;
    bool logged_in = false;
};

std::map<std::tuple<uint32_t, uint16_t, uint8_t, uint16_t>, Client> g_clients;  // (address, port, stream, server port)
std::mt19937 g_random{std::random_device{}()};
uint32_t g_next_cid = 1;
Bytes g_secure_key;  // the secure server's own key for tickets: random per run

const Bytes& secure_key() {
    if (g_secure_key.empty()) {
        g_secure_key.resize(16);
        for (auto& b : g_secure_key) b = static_cast<uint8_t>(g_random());
    }
    return g_secure_key;
}

// ---------------------------------------------------------------- signature checks
// The first handshakes' bytes go to the log, so a log shows exactly what the game sent and what it got.
void handshake_hex(const char* what, uint8_t type, std::span<const uint8_t> data) {
    static int lines = 0;
    if (lines >= 16) return;
    ++lines;
    log("%s %s: %s", what, type == kSyn ? "SYN" : "CONNECT", hex(data, 160).c_str());
}

// Which signature a packet carries, of those the two PRUDP signing styles can give; nullptr: none of them.
const char* signed_with(const Packet& p, const Client* c) {
    struct Way { const char* name; Bytes key; Bytes sig; };
    std::vector<Way> ways;
    const Bytes none;
    if (p.type == kSyn) {
        ways = {{"no connection signature", none, none}, {"16 zero bytes", none, Bytes(16, 0)}};
    } else if (p.type == kConnect) {
        ways = {{"no connection signature (old style)", none, none},
                {"the server's (SYN/ACK) signature", none, Bytes(c->our_sig.begin(), c->our_sig.end())},
                {"its own (CONNECT) signature", none, Bytes(p.connection_sig.begin(), p.connection_sig.end())}};
    } else {
        const Bytes ours(c->our_sig.begin(), c->our_sig.end()), theirs(c->their_sig.begin(), c->their_sig.end());
        ways = {{"the server's (SYN/ACK) signature", c->session_key, ours},
                {"its own (CONNECT) signature", c->session_key, theirs},
                {"no connection signature", c->session_key, none}};
    }
    for (const Way& w : ways)
        if (p.signature == signature(p, w.key, w.sig)) return w.name;
    return nullptr;
}

// Logs, once a connection (a few times in all for SYN), how the game signed a packet. Nothing is refused for it.
void check_signature(const char* server, const Packet& p, Client* c) {
    static int syns = 0;
    const unsigned bit = 1u << (p.type & 15);
    if (c) {
        if (c->told & bit) return;
        c->told |= bit;
    } else if (syns++ >= 4) {
        return;
    }
    if (const char* how = signed_with(p, c)) log("%s: the game signs %s with %s", server, type_name(p.type), how);
    else log("%s: %s signature matches no known style (access key %s)", server, type_name(p.type), kAccessKey);
}

// ---------------------------------------------------------------- sending
void send_packet(Client& c, Packet p, std::vector<Datagram>& replies, bool encrypt_payload) {
    p.source = c.server_stream;
    p.dest = c.client_stream;
    if (p.type != kSyn) p.session = c.local_session;
    if (encrypt_payload && !p.payload.empty()) c.send_rc4.apply(p.payload.data(), p.payload.size());
    if (p.type == kSyn) p.signature = signature(p, {}, {});
    else if (p.type == kConnect) p.signature = c.old_signatures ? signature(p, {}, {}) : signature(p, {}, c.their_sig);
    else p.signature = signature(p, c.session_key, c.old_signatures ? c.our_sig : c.their_sig);
    replies.push_back({encode(p)});
    if (p.type == kSyn || p.type == kConnect) handshake_hex("sent", p.type, replies.back().data);
}

void send_ack(Client& c, const Packet& in, std::vector<Datagram>& replies) {
    Packet ack;
    ack.type = in.type;
    ack.flags = kFlagAck;
    ack.id = in.id;
    ack.fragment = in.fragment;
    ack.substream = in.substream;
    const int times = in.type == kDisconnect ? 3 : 1;
    for (int i = 0; i < times; ++i) send_packet(c, ack, replies, false);
}

void send_data(Client& c, const Bytes& message, std::vector<Datagram>& replies) {
    size_t at = 0;
    uint8_t fragment = 1;
    do {
        const size_t n = std::min(kFragmentSize, message.size() - at);
        Packet p;
        p.type = kData;
        p.flags = kFlagReliable | kFlagNeedAck | kFlagHasSize;
        p.id = c.next_send++;
        p.fragment = at + n >= message.size() ? 0 : fragment++;
        p.payload.assign(message.begin() + static_cast<std::ptrdiff_t>(at),
                         message.begin() + static_cast<std::ptrdiff_t>(at + n));
        send_packet(c, std::move(p), replies, true);
        at += n;
    } while (at < message.size());
}

// ---------------------------------------------------------------- RMC
struct Request {
    uint16_t protocol = 0;
    uint32_t call = 0, method = 0;
    std::span<const uint8_t> body;
};

bool parse_request(const Bytes& m, Request& r) {
    In in{m};
    const uint32_t size = in.u32();
    if (in.bad || size + 4 != m.size()) return false;
    const uint8_t p = in.u8();
    if (!(p & 0x80)) return false;  // (a response: the game answering a call of ours, which this server never makes)
    r.protocol = p & 0x7F;
    if (r.protocol == 0x7F) r.protocol = in.u16();
    r.call = in.u32();
    r.method = in.u32();
    r.body = in.take(in.left());
    return !in.bad;
}

Bytes response(const Request& r, std::span<const uint8_t> body) {
    Out o;
    if (r.protocol < 0x80) o.u8(static_cast<uint8_t>(r.protocol));
    else o.u8(0x7F).u16(r.protocol);
    o.u8(1).u32(r.call).u32(r.method | 0x8000).raw(body);
    Out framed;
    framed.u32(static_cast<uint32_t>(o.b.size())).raw(o.b);
    return framed.b;
}

Bytes error_response(const Request& r, uint32_t error) {
    Out o;
    if (r.protocol < 0x80) o.u8(static_cast<uint8_t>(r.protocol));
    else o.u8(0x7F).u16(r.protocol);
    o.u8(0).u32(error).u32(r.call);
    Out framed;
    framed.u32(static_cast<uint32_t>(o.b.size())).raw(o.b);
    return framed.b;
}

std::string secure_station(const Client&) {
    return "prudps:/address=" + ip_text(kServerAddress) + ";port=" + std::to_string(kSecurePort) +
           ";CID=1;PID=" + std::to_string(kSecurePid) + ";sid=1;stream=10;type=2";
}

// The tickets: the game's (session key, the target, the secure server's ticket) under the game's own key, and the
// secure server's (time, the game's pid, the session key) under a key of its own, as kinnay's ServerTicket v1.
Bytes make_ticket(uint32_t pid, uint32_t target, const Bytes& session_key) {
    Out inner;
    inner.u64(nex_now()).u32(pid).raw(session_key);
    std::array<uint8_t, 16> ticket_key{};
    for (auto& b : ticket_key) b = static_cast<uint8_t>(g_random());
    Bytes final_key(secure_key());
    final_key.insert(final_key.end(), ticket_key.begin(), ticket_key.end());
    const auto k = md5(final_key);
    Out internal;
    internal.buffer(ticket_key).buffer(kerberos_encrypt(k, inner.b));
    Out client;
    client.raw(session_key).u32(target).buffer(internal.b);
    return kerberos_encrypt(derive_key(nex_password(), pid), client.b);
}

bool open_ticket(std::span<const uint8_t> data, uint32_t& pid, Bytes& session_key) {
    In in{data};
    const auto ticket_key = in.buffer();
    const auto encrypted = in.buffer();
    if (in.bad) return false;
    Bytes final_key(secure_key());
    final_key.insert(final_key.end(), ticket_key.begin(), ticket_key.end());
    const auto k = md5(final_key);
    Bytes plain;
    if (!kerberos_decrypt(k, encrypted, plain)) return false;
    In p{plain};
    p.take(8);
    pid = p.u32();
    const auto key = p.take(kKerberosKeySize);
    if (p.bad) return false;
    session_key.assign(key.begin(), key.end());
    return true;
}

void login_answer(Client& c, const Request& r, std::vector<Datagram>& replies, const char* what) {
    const uint32_t pid = principal_id();
    Bytes session_key(kKerberosKeySize);
    for (auto& b : session_key) b = static_cast<uint8_t>(g_random());
    Out body;
    body.u32(kSuccess).u32(pid).buffer(make_ticket(pid, kSecurePid, session_key));
    // RVConnectionData (3.0.1: no structure header, no server time): main station, special protocols, special station.
    body.string(secure_station(c)).u32(0).string("prudp:/");
    body.string(kServerName);
    log("auth: %s -> pid %u, secure server %s", what, pid, secure_station(c).c_str());
    send_data(c, response(r, body.b), replies);
}

void auth_call(Client& c, const Request& r, std::vector<Datagram>& replies) {
    In in{r.body};
    if (r.protocol == 0xA && r.method == 1) {  // Login(string user)
        const std::string user = in.string();
        login_answer(c, r, replies, ("Login " + user).c_str());
    } else if (r.protocol == 0xA && r.method == 2) {  // LoginEx(string user, AnyData extra)
        const std::string user = in.string();
        const std::string data_name = in.string();
        login_answer(c, r, replies, ("LoginEx " + user + " (" + data_name + ")").c_str());
    } else if (r.protocol == 0xA && r.method == 3) {  // RequestTicket(pid source, pid target)
        const uint32_t source = in.u32(), target = in.u32();
        Bytes session_key(kKerberosKeySize);
        for (auto& b : session_key) b = static_cast<uint8_t>(g_random());
        Out body;
        body.u32(kSuccess).buffer(make_ticket(source, target, session_key));
        log("auth: RequestTicket %u -> %u", source, target);
        send_data(c, response(r, body.b), replies);
    } else if (r.protocol == 0xA && r.method == 4) {  // GetPID(string name)
        log("auth: GetPID %s", in.string().c_str());
        Out body;
        body.u32(principal_id());
        send_data(c, response(r, body.b), replies);
    } else if (r.protocol == 0xA && r.method == 5) {  // GetName(pid)
        const uint32_t pid = in.u32();
        log("auth: GetName %u", pid);
        Out body;
        body.string(pid == principal_id() ? player_name() : std::to_string(pid));
        send_data(c, response(r, body.b), replies);
    } else {
        log("auth: protocol 0x%X method %u not implemented, body %s", r.protocol, r.method, hex(r.body).c_str());
        send_data(c, error_response(r, kNotImplemented), replies);
    }
}

// The game's own station URL with this phone's address on the virtual network: what other players reach it at.
std::string public_station(std::string url) {
    const std::string key = "address=";
    if (const auto a = url.find(key); a != std::string::npos) {
        const auto end = url.find(';', a);
        url.replace(a + key.size(), (end == std::string::npos ? url.size() : end) - a - key.size(),
                    ip_text(local_address()));
    }
    if (const auto t = url.find("type="); t != std::string::npos) {
        const auto end = url.find(';', t);
        url.replace(t + 5, (end == std::string::npos ? url.size() : end) - t - 5, "3");
    }
    return url;
}

// ---------------------------------------------------------------- DataStore (0x73)
// The game's stored objects: what it posts (PreparePostObject, an HTTP upload to the URL given, then
// CompletePostObject) is kept here and in the game's data folder (online/datastore), and found again by its data ID
// or by its owner's persistence slot (PrepareGetObject). The first is the player's "LICENSE DATA" (3452 bytes, slot 0).
std::filesystem::path data_folder();

struct StoredObject {
    uint32_t owner = 0;
    uint16_t slot = 0xFFFF;  // (65535: in no persistence slot)
    uint16_t data_type = 0;
    std::string name;
    uint32_t size = 0;       // as the game said it would be
    bool complete = false;   // CompletePostObject said it was uploaded
    bool uploaded = false;
};
std::map<uint64_t, StoredObject> g_objects;
std::map<uint32_t, std::string> g_stations; // (CATONIX) each player's public station URL, from Register
int g_upload_status = 0; // (CATONIX) the HTTP status the last upload was answered with
bool g_objects_read = false;

std::filesystem::path objects_folder() { return data_folder() / "online" / "datastore"; }

void read_objects() {
    if (g_objects_read) return;
    g_objects_read = true;
    std::ifstream index(objects_folder() / "index");
    uint64_t id;
    StoredObject o;
    int complete = 0, slot = 0, type = 0;
    while (index >> id >> o.owner >> slot >> type >> o.size >> complete) {
        o.slot = static_cast<uint16_t>(slot);
        o.data_type = static_cast<uint16_t>(type);
        o.complete = o.uploaded = complete != 0;
        std::error_code ec;
        if (o.complete && std::filesystem::is_regular_file(objects_folder() / (std::to_string(id) + ".bin"), ec))
            g_objects[id] = o;
    }
}

void write_objects() {
    std::error_code ec;
    std::filesystem::create_directories(objects_folder(), ec);
    std::ofstream index(objects_folder() / "index.part");
    for (const auto& [id, o] : g_objects)
        if (o.complete) index << id << ' ' << o.owner << ' ' << o.slot << ' ' << o.data_type << ' ' << o.size << " 1\n";
    index.close();
    std::filesystem::rename(objects_folder() / "index.part", objects_folder() / "index", ec);
}

uint64_t next_object_id() {
    uint64_t id = 1;
    for (const auto& [k, o] : g_objects) id = std::max(id, k + 1);
    return id;
}

std::string object_url(uint64_t id) {
    return "http://" + ip_text(kServerAddress) + ":" + std::to_string(kObjectPort) + "/datastore/" + std::to_string(id);
}

// The newest complete object in an owner's slot, or 0.
uint64_t object_in_slot(uint32_t owner, uint16_t slot) {
    uint64_t found = 0;
    for (const auto& [id, o] : g_objects)
        if (o.complete && o.owner == owner && o.slot == slot) found = id;
    return found;
}

// DataStoreReqGetInfo (NEX before 3.5): url, request headers, size, root CA certificate.
Bytes get_info(uint64_t id) {
    Out o;
    o.string(object_url(id)).u32(0).u32(g_objects[id].size).buffer({});
    return o.b;
}

void datastore_call(Client& c, const Request& r, std::vector<Datagram>& replies) {
    read_objects();
    In in{r.body};
    const auto ok = [&](const Bytes& body) { send_data(c, response(r, body), replies); };
    const auto not_found = [&] { send_data(c, error_response(r, kDataStoreNotFound), replies); };
    switch (r.method) {
    case 24: {  // PreparePostObject(DataStorePreparePostParam) -> DataStoreReqPostInfo
        StoredObject o;
        o.owner = c.pid;
        o.size = in.u32();
        o.name = in.string();
        o.data_type = in.u16();
        in.take(in.u16());  // meta binary (qBuffer)
        for (int i = 0; i < 2; ++i) {  // permission, delete permission: u8 and a list of PIDs
            in.u8();
            for (uint32_t n = in.u32(), k = 0; k < n && !in.bad; ++k) in.u32();
        }
        const uint32_t flag = in.u32();
        const uint16_t period = in.u16();
        in.u32();  // refer data ID
        for (uint32_t n = in.u32(), k = 0; k < n && !in.bad; ++k) in.string();  // tags
        const uint32_t ratings = in.u32();
        for (uint32_t k = 0; k < ratings && !in.bad; ++k) in.take(1 + 1 + 1 + 1 + 8 + 4 + 4 + 1 + 2);  // slot, then flag, internal flag, lock type, initial value, range, period
        o.slot = in.u16();
        const bool delete_last = in.u8() != 0;
        if (in.bad) {
            log("secure: DataStore PreparePostObject that this server cannot read: %s", hex(r.body).c_str());
            send_data(c, error_response(r, 0x80690002), replies);  // DataStore::InvalidArgument
            return;
        }
        const uint64_t id = next_object_id();
        g_objects[id] = o;
        log("secure: DataStore PreparePostObject \"%s\" (%u bytes, type %u, flag 0x%X, %u days, slot %u%s) -> data %llu, "
            "upload to %s", o.name.c_str(), o.size, o.data_type, flag, period, o.slot,
            delete_last ? ", replacing the last" : "", static_cast<unsigned long long>(id), object_url(id).c_str());
        Out out;
        out.u64(id).string(object_url(id)).u32(0).u32(0).buffer({});
        ok(out.b);
        return;
    }
    case 26: {  // CompletePostObject(DataStoreCompletePostParam: data ID, success)
        const uint64_t id = in.u64();
        const bool success = in.u8() != 0;
        const auto it = g_objects.find(id);
        if (it == g_objects.end() || it->second.owner != c.pid) {
            log("secure: DataStore CompletePostObject %llu: no such upload of this player's",
                static_cast<unsigned long long>(id));
            not_found();
            return;
        }
        if (success && it->second.uploaded) {
            // (A slot keeps one object: the one before goes.)
            for (auto o = g_objects.begin(); o != g_objects.end();) {
                if (o->first != id && it->second.slot != 0xFFFF && o->second.owner == it->second.owner &&
                    o->second.slot == it->second.slot) {
                    std::error_code ec;
                    std::filesystem::remove(objects_folder() / (std::to_string(o->first) + ".bin"), ec);
                    o = g_objects.erase(o);
                } else {
                    ++o;
                }
            }
            it->second.complete = true;
            write_objects();
            log("secure: DataStore CompletePostObject %llu: kept (%u bytes; the game took HTTP %d)",
                static_cast<unsigned long long>(id), it->second.size, g_upload_status);
        } else {
            log("secure: DataStore CompletePostObject %llu: %s (the upload was answered HTTP %d)",
                static_cast<unsigned long long>(id),
                success ? "the game says it is done, but no upload reached the server: dropped"
                        : "the game says the upload failed: dropped",
                g_upload_status);
            g_objects.erase(it);
        }
        ok({});
        return;
    }
    case 25: {  // PrepareGetObject(data ID u64, lock ID, owner, slot, access password) -> DataStoreReqGetInfo
        uint64_t id = in.u64();
        in.u32();
        const uint32_t owner = in.u32();
        const uint16_t slot = in.u16();
        if (id == 0) id = object_in_slot(owner, slot);
        const auto it = g_objects.find(id);
        if (id == 0 || it == g_objects.end() || !it->second.complete) {
            log("secure: DataStore PrepareGetObject data %llu, owner %u slot %u -> not found (nothing stored yet)",
                static_cast<unsigned long long>(id), owner, slot);
            not_found();
            return;
        }
        log("secure: DataStore PrepareGetObject owner %u slot %u -> data %llu (%u bytes)", owner, slot,
            static_cast<unsigned long long>(id), it->second.size);
        ok(get_info(id));
        return;
    }
    case 1: {  // PrepareGetObjectV1(data ID u32, lock ID) -> DataStoreReqGetInfoV1 (the same fields)
        const uint64_t id = in.u32();
        const auto it = g_objects.find(id);
        if (it == g_objects.end() || !it->second.complete) {
            log("secure: DataStore PrepareGetObjectV1 data %llu -> not found", static_cast<unsigned long long>(id));
            not_found();
            return;
        }
        ok(get_info(id));
        return;
    }
    case 4: {  // DeleteObject(data ID u64, update password u64)
        const uint64_t id = in.u64();
        const bool had = g_objects.erase(id) > 0;
        std::error_code ec;
        std::filesystem::remove(objects_folder() / (std::to_string(id) + ".bin"), ec);
        write_objects();
        log("secure: DataStore DeleteObject %llu (%s)", static_cast<unsigned long long>(id), had ? "deleted" : "none");
        ok({});
        return;
    }
    case 6: case 22: case 31: case 32: case 37: case 38:  // ChangeMetaV1, TouchObject, Perpetuate/UnperpetuateObject,
        // CompletePostObjects, ChangeMeta: nothing the in-app store keeps changes
        log("secure: DataStore method %u (done), body %s", r.method, hex(r.body).c_str());
        ok({});
        return;
    case 12: case 46: {  // SearchObject, SearchObjectLight -> DataStoreSearchResult: none found (stage 1)
        log("secure: DataStore Search%s: nothing to find on one phone", r.method == 46 ? "ObjectLight" : "Object");
        Out o;
        o.u32(0).u32(0).u8(0);  // total count, result (empty list), total count type
        ok(o.b);
        return;
    }
    case 29: {  // GetPersistenceInfo(owner, slot) -> DataStorePersistenceInfo (owner, slot, data ID)
        const uint32_t owner = in.u32();
        const uint16_t slot = in.u16();
        const uint64_t id = object_in_slot(owner, slot);
        log("secure: DataStore GetPersistenceInfo owner %u slot %u -> %s", owner, slot, id ? "found" : "not found");
        if (!id) {
            not_found();
            return;
        }
        Out o;
        o.u32(owner).u16(slot).u64(id);
        ok(o.b);
        return;
    }
    default:  // GetMeta (8) and the rest: nothing is kept that they could find
        log("secure: DataStore method %u, body (%zu bytes) %s -> not found (nothing stored for it)", r.method,
            r.body.size(), hex(r.body, 600).c_str());
        not_found();
        return;
    }
}

// ---------------------------------------------------------------- MatchmakeExtension (0x6D)
// (CATONIX) Stage 1 matchmaking on one phone: every search finds no other session, so the game's own proposed
// session is made, with the game as its owner and host, alone in it. Its Data<Gathering> (an AnyDataHolder: the
// type's name, the length + 4, the length, then the structure) is the game's own, in the game's NEX version's
// layout: only the fields NEX 3.0's Gathering and MatchmakeSession put in front are changed (the id, owner, host,
// participation count) and the session key is given. Structures from the Nintendo wiki's MatchmakeExtension and
// match-making types pages (NEX 3.0: no structure headers).
struct Session {
    uint32_t gid = 0, owner = 0;
    std::string type;
    Bytes data;  // the structure, as answered
    Bytes key;
    // (CATONIX) Who is in it (its owner first), and where its host is: 0 when this phone hosts it, else the host
    // phone's address (a room found on CATONIX Online).
    std::vector<uint32_t> members;
    uint32_t host_vip = 0;
    // What a search compares, read from a MatchmakeSession's structure, and where its participation count and
    // session key are in it (0: not a MatchmakeSession that could be read).
    uint32_t mode = 0;
    uint16_t max = 0;
    std::vector<uint32_t> attribs;
    size_t count_at = 0;
};
std::map<uint32_t, Session> g_sessions;
std::map<uint32_t, std::string> g_names;  // (CATONIX) other players' names, from their rooms and joins
std::map<uint32_t, uint32_t> g_vips;      // (CATONIX) other players' phones (their addresses), by principal ID

// (CATONIX) Session IDs unique across phones: this phone's address in the top half.
uint32_t next_gid() {
    static uint32_t n = 0;
    return (local_address() & 0xFFFF) << 16 | (++n & 0xFFFF);
}

void put32_at(Bytes& d, size_t at, uint32_t v) {
    if (at + 4 <= d.size())
        for (int i = 0; i < 4; ++i) d[at + i] = static_cast<uint8_t>(v >> (8 * i));
}

// A MatchmakeSession's (NEX 3.0) mode, attributes, size, and where its participation count and key are.
void read_layout(Session& s) {
    s.count_at = 0;
    s.attribs.clear();
    if (s.type != "MatchmakeSession") return;
    In g{s.data};
    g.take(12);
    g.u16();
    s.max = g.u16();
    g.u32(), g.u32(), g.u32(), g.u32();  // policy, argument, flags, state
    g.string();
    s.mode = g.u32();
    for (uint32_t n = g.u32(), i = 0; i < n && !g.bad && i < 64; ++i) s.attribs.push_back(g.u32());
    g.u8();
    g.u32();
    g.buffer();  // m_ApplicationBuffer
    if (!g.bad && g.left() >= 8) s.count_at = g.at;
}
// The participation count (the members) and the session key written into the structure.
void write_members_and_key(Session& s) {
    if (!s.count_at) return;
    put32_at(s.data, s.count_at, static_cast<uint32_t>(std::max<size_t>(1, s.members.size())));
    In g{s.data};
    g.at = s.count_at + 4;
    const size_t key_at = g.at;
    g.buffer();
    if (g.bad) return;
    Bytes rebuilt(s.data.begin(), s.data.begin() + static_cast<std::ptrdiff_t>(key_at));
    Out k;
    k.buffer(s.key);
    rebuilt.insert(rebuilt.end(), k.b.begin(), k.b.end());
    rebuilt.insert(rebuilt.end(), s.data.begin() + static_cast<std::ptrdiff_t>(g.at), s.data.end());
    s.data = std::move(rebuilt);
}

struct Criterion {
    std::string mode;
    std::vector<std::string> attribs;
};
std::string search_criteria_text(In& in, std::vector<Criterion>* parsed = nullptr) {
    std::string all;
    for (uint32_t n = in.u32(), i = 0; i < n && !in.bad && i < 8; ++i) {
        std::string attribs;
        Criterion cr;
        for (uint32_t k = in.u32(), j = 0; j < k && !in.bad && j < 32; ++j) {
            cr.attribs.push_back(in.string());
            attribs += (j ? "," : "") + cr.attribs.back();
        }
        const std::string mode = in.string(), min = in.string(), max = in.string(), system = in.string();
        cr.mode = mode;
        if (parsed) parsed->push_back(cr);
        const bool vacant = in.u8(), unlocked = in.u8(), host_pid = in.u8();
        const uint32_t selection = in.u32();
        char t[256];
        std::snprintf(t, sizeof t, "%s[mode %s, attribs %s, min %s, max %s, system %s, vacant %d, unlocked %d, host %d, "
                      "selection %u]", i ? " " : "", mode.c_str(), attribs.c_str(), min.c_str(), max.c_str(),
                      system.c_str(), vacant, unlocked, host_pid, selection);
        all += t;
    }
    return all;
}

// The game's Data<Gathering> made a session of: the session (its stored answer), or none when it cannot be read.
bool make_session(Client& c, In& in, Session& out, std::string& about) {
    const std::string type = in.string();
    in.u32();  // (the length + 4)
    const auto data = in.buffer();
    if (in.bad) return false;
    Bytes d(data.begin(), data.end());
    const auto put32 = [&](size_t at, uint32_t v) {
        if (at + 4 <= d.size())
            for (int i = 0; i < 4; ++i) d[at + i] = static_cast<uint8_t>(v >> (8 * i));
    };
    out.gid = next_gid();
    out.owner = c.pid;
    out.members = {c.pid};
    out.type = type;
    out.key.resize(32);
    for (auto& b : out.key) b = static_cast<uint8_t>(g_random());
    put32(0, out.gid);  // Gathering: m_idMyself, m_pidOwner, m_pidHost
    put32(4, c.pid);
    put32(8, c.pid);
    // On to MatchmakeSession's m_ParticipationCount and m_SessionKey (NEX 3.0), past the variable fields.
    In g{d};
    g.take(12);
    const uint16_t min = g.u16(), max = g.u16();
    g.u32(), g.u32(), g.u32(), g.u32();  // policy, argument, flags, state
    const std::string description = g.string();
    const uint32_t mode = g.u32();
    std::string attribs;
    for (uint32_t n = g.u32(), i = 0; i < n && !g.bad && i < 64; ++i) attribs += (i ? "," : "") + std::to_string(g.u32());
    const bool open = g.u8();
    const uint32_t system = g.u32();
    g.buffer();  // m_ApplicationBuffer
    char t[320];
    if (type == "MatchmakeSession" && !g.bad && g.left() >= 4) {
        put32(g.at, 1);  // m_ParticipationCount: the game alone
        g.u32();
        const size_t key_at = g.at;
        const auto old_key = g.buffer();
        if (!g.bad) {
            Bytes rebuilt(d.begin(), d.begin() + static_cast<std::ptrdiff_t>(key_at));
            Out k;
            k.buffer(out.key);
            rebuilt.insert(rebuilt.end(), k.b.begin(), k.b.end());
            rebuilt.insert(rebuilt.end(), d.begin() + static_cast<std::ptrdiff_t>(g.at), d.end());
            d = std::move(rebuilt);
        }
        std::snprintf(t, sizeof t, "%s %u: mode %u, %u-%u players, system %u, open %d, attribs %s, \"%s\", "
                      "session key %zu -> 32 bytes", type.c_str(), out.gid, mode, min, max, system, open,
                      attribs.c_str(), description.c_str(), old_key.size());
    } else {
        std::snprintf(t, sizeof t, "%s %u (%zu bytes; read only up to its id)", type.c_str(), out.gid, d.size());
    }
    about = t;
    out.data = std::move(d);
    read_layout(out);
    return true;
}

Out session_holder(const Session& s) {
    Out o;
    o.string(s.type).u32(static_cast<uint32_t>(s.data.size() + 4)).buffer(s.data);
    return o;
}

// ---------------------------------------------------------------- (CATONIX) other phones, through CATONIX Online
// A search for a room goes to the server (cloud.cpp: "find"); the game's answer waits for the server's ("found"):
// another phone's room is joined (its structure, its key, its host's station URL; its host is told: "to <vip> join"),
// or, when there is none (or no answer within kSearchWaitMs, or no connection), the game's own proposed room is made
// here and published ("host") for other phones to find. The host's game is told of each player that joins and leaves
// (NotificationEvent 3001 / 3008, as NEX servers send the owner), and of each NAT probe asked of it (InitiateProbe).
constexpr uint64_t kSearchWaitMs = 5000;
using ClientKey = std::tuple<uint32_t, uint16_t, uint8_t, uint16_t>;
struct Search {
    bool on = false;
    std::string q;
    Session s;           // the game's own proposed room, made if nothing is found
    std::string message; // the game's join message
    ClientKey client{};
    uint16_t protocol = 0;
    uint32_t call = 0, method = 0;
    uint64_t since = 0;
    std::string line;        // what is asked of the server
    unsigned asked = 0;      // the connection it was asked on (cloud::generation; 0: not yet)
} g_search;
// The connection stays this long after Online is left (TTT2_ONLINE_LINGER_MS: a test's, shorter).
uint64_t linger_ms() {
    static const uint64_t ms = [] {
        const char* v = std::getenv("TTT2_ONLINE_LINGER_MS");
        return v && *v ? std::strtoull(v, nullptr, 10) : 60000ull;
    }();
    return ms;
}
std::atomic<bool> g_in_online{false}, g_open{false};
bool g_app_asks = false;                    // the app makes the connection when it is wanted (cloud_wanted)
uint64_t g_wanted_until = 0;
unsigned g_search_count = 0, g_published_generation = 0;
uint32_t g_hosted = 0;   // the room this phone has published (0: none)
uint32_t g_server_call = 0x7000;

uint64_t now_ms() {
    return static_cast<uint64_t>(std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::steady_clock::now().time_since_epoch()).count());
}
std::string to_hex(std::span<const uint8_t> d) {
    static const char k[] = "0123456789abcdef";
    std::string s;
    s.reserve(d.size() * 2);
    for (uint8_t b : d) s += k[b >> 4], s += k[b & 15];
    return s;
}
std::string to_hex(std::string_view t) { return to_hex(as_bytes(t)); }
Bytes from_hex(std::string_view h) {
    Bytes out;
    const auto v = [](char c) { return c >= 'a' ? c - 'a' + 10 : c >= 'A' ? c - 'A' + 10 : c - '0'; };
    for (size_t i = 0; i + 1 < h.size(); i += 2) out.push_back(static_cast<uint8_t>(v(h[i]) << 4 | v(h[i + 1])));
    return out;
}
std::vector<std::string> words_of(const std::string& line) {
    std::vector<std::string> w;
    for (size_t at = 0; at <= line.size();) {
        const size_t sp = line.find(' ', at);
        w.push_back(line.substr(at, sp == std::string::npos ? std::string::npos : sp - at));
        if (sp == std::string::npos) break;
        at = sp + 1;
    }
    return w;
}
std::string vip_text(uint32_t a) {
    char t[12];
    std::snprintf(t, sizeof t, "%08x", a);
    return t;
}
// A station URL's address (address=10.79.x.y), or 0.
uint32_t station_address(const std::string& url) {
    const auto a = url.find("address=");
    if (a == std::string::npos) return 0;
    unsigned b[4];
    if (std::sscanf(url.c_str() + a + 8, "%u.%u.%u.%u", &b[0], &b[1], &b[2], &b[3]) != 4) return 0;
    return b[0] << 24 | (b[1] & 0xFF) << 16 | (b[2] & 0xFF) << 8 | (b[3] & 0xFF);
}

// This phone's game on the secure server (its connection), or none.
Client* game_client(ClientKey* key = nullptr) {
    for (auto& [k, c] : g_clients)
        if (std::get<3>(k) == kSecurePort && c.logged_in && c.pid == principal_id()) {
            if (key) *key = k;
            return &c;
        }
    return nullptr;
}
// A message from the server to the game, outside any call of the game's (sent through network.cpp's deliver).
void send_later(Client& c, const ClientKey& key, const Bytes& message) {
    std::vector<Datagram> replies;
    send_data(c, message, replies);
    for (auto& d : replies) deliver(kServerAddress, std::get<3>(key), std::get<1>(key), std::move(d.data));
}
// A call the server makes to the game (no answer is waited for).
void call_game(uint8_t protocol, uint32_t method, const Out& body, const char* what) {
    ClientKey key;
    Client* c = game_client(&key);
    if (!c) {
        log("secure: %s not sent: the game is not connected", what);
        return;
    }
    Out o;
    o.u8(protocol | 0x80).u32(++g_server_call).u32(method).raw(body.b);
    Out framed;
    framed.u32(static_cast<uint32_t>(o.b.size())).raw(o.b);
    send_later(*c, key, framed.b);
    log("secure: %s sent to the game", what);
}
void notify_game(uint32_t type, uint32_t source, uint32_t param1, uint32_t param2, const std::string& text,
                 const char* what) {
    Out body;  // NotificationEvent (NEX 3): pidSource, type, param1, param2, strParam
    body.u32(source).u32(type).u32(param1).u32(param2).string(text);
    call_game(0x0E, 1, body, what);  // Notifications: ProcessNotificationEvent
}

// (CATONIX) The other phones in the room (by address): their players, and what they say of their fighters.
struct Other {
    uint32_t pid = 0;
    std::string fighters;
    unsigned meeting = 0;
};
std::map<uint32_t, Other> g_others;
std::map<uint32_t, std::string> g_early; // a phone's fighters told before it was met
std::string g_fighters;                  // this phone's own
unsigned g_meetings = 0;
void tell_fighters(uint32_t vip) {
    if (!g_fighters.empty()) cloud::send_text("to " + vip_text(vip) + " fighters " + g_fighters);
}
void meet(uint32_t vip, uint32_t pid) {
    Other& o = g_others[vip];
    o.pid = pid;
    o.meeting = ++g_meetings;
    if (const auto early = g_early.find(vip); early != g_early.end()) {
        o.fighters = early->second;
        g_early.erase(early);
    }
    cloud::meet(vip);
    tell_fighters(vip);
}
void part_all() {
    g_others.clear();
    g_early.clear();
}

// (CATONIX) Two phones play a match in step, so both need the same game program. The room list compares a room's mode
// exactly and only hands it on, so the mode sent there carries the program's version (TTT2_GAME_KIT: the kit it was
// built from, GameActivity) above the game's own small number: rooms of another version are not found. The game never
// sees it (a found room's mode is in its own data).
uint32_t version_tag() {
    static const uint32_t tag = [] {
        const char* kit = std::getenv("TTT2_GAME_KIT");
        if (!kit || !*kit) return 0u;
        uint32_t h = 2166136261u;  // (FNV-1a)
        for (const char* p = kit; *p; ++p) h = (h ^ static_cast<uint8_t>(*p)) * 16777619u;
        h = (h ^ h >> 24) & 0xFFFFFF;
        return h ? h : 1u;
    }();
    return tag;
}
std::string cloud_mode(uint32_t mode) { return std::to_string(mode < 256 ? version_tag() << 8 | mode : mode); }

// The room this phone hosts, on the server for other phones (only a MatchmakeSession, only while connected).
void publish(const Session& s) {
    if (s.host_vip || !s.count_at || !cloud::connected()) return;
    if (s.data.size() > 1200) {
        log("cloud: room %u not published: its structure is %zu bytes", s.gid, s.data.size());
        return;
    }
    std::string attribs;
    for (size_t i = 0; i < s.attribs.size() && i < 16; ++i) attribs += (i ? "," : "") + std::to_string(s.attribs[i]);
    const auto st = g_stations.find(s.owner);
    const std::string station = st == g_stations.end() ? "prudp:/" : st->second.substr(0, 400);
    cloud::send_text("host " + std::to_string(s.gid) + " " + std::to_string(s.owner) + " " + cloud_mode(s.mode) +
                     " " + (attribs.empty() ? "0" : attribs) + " " + std::to_string(std::max<uint16_t>(s.max, 1)) +
                     " " + std::to_string(std::max<size_t>(1, s.members.size())) + " " + to_hex(s.key) + " " +
                     to_hex(s.data) + " " + to_hex(station) + " " + to_hex(player_name()));
    if (g_hosted != s.gid) log("cloud: room %u published on CATONIX Online (%zu of %u players)", s.gid,
                               s.members.size(), s.max);
    g_hosted = s.gid;
    g_published_generation = cloud::generation();
}
// After a room of this phone's ends: the server is told when none is left.
void unpublish_if_gone() {
    if (!g_hosted || g_sessions.count(g_hosted)) return;
    for (auto& [gid, s] : g_sessions)
        if (!s.host_vip && s.count_at) return publish(s);
    g_hosted = 0;
    part_all();
    cloud::send_text("unhost");
    log("cloud: this phone hosts no room now");
}

// The search's answer to the game: the room found, or (found empty) the game's own room made here.
void finish_search(Session* found_room) {
    ClientKey key = g_search.client;
    g_search.on = false;
    const auto it = g_clients.find(key);
    Session& s = found_room ? *found_room : g_search.s;
    if (!found_room) {
        g_sessions[s.gid] = s;
        publish(g_sessions[s.gid]);
    }
    if (it == g_clients.end()) {
        log("secure: the search's answer not sent: the game's connection is gone");
        return;
    }
    Request r;
    r.protocol = g_search.protocol;
    r.call = g_search.call;
    r.method = g_search.method;
    send_later(it->second, key, response(r, session_holder(found_room ? *found_room : g_sessions[s.gid]).b));
}

// What a search compares (cloud "find"): each criterion as <mode>:<attrib>,... ("*" any, "a~b" a range).
std::string cloud_criterion(std::string mode, const std::vector<std::string>& attribs) {
    const auto clean = [](std::string v) {
        std::string out;
        for (char ch : v) {
            if (ch == ',') out += '~';
            else if (std::isdigit(static_cast<unsigned char>(ch))) out += ch;
        }
        return out.empty() ? std::string("*") : out;
    };
    std::string c = clean(mode);
    if (!c.empty() && c.size() < 4 && c.find_first_not_of("0123456789") == std::string::npos)
        c = cloud_mode(static_cast<uint32_t>(std::stoul(c)));
    c += ":";
    for (size_t i = 0; i < attribs.size() && i < 16; ++i) c += (i ? "," : "") + clean(attribs[i]);
    return c;
}

// The search goes to the server once there is a connection, and again on a new one (what was on its way is lost with
// the old one); the server gets at least half the wait to answer.
void ask_search() {
    if (!g_search.on || !cloud::connected() || g_search.asked == cloud::generation()) return;
    g_search.asked = cloud::generation();
    g_search.since = std::max(g_search.since, now_ms() - kSearchWaitMs / 2);
    cloud::send_text(g_search.line);
}

// Starts a search on the server for the game's AutoMatchmake call; false (the room is made at once) without a
// connection, now or on its way.
bool start_search(Client& c, const Request& r, Session& s, const std::string& criteria, const std::string& message) {
    if (!cloud::connected() && !g_app_asks) return false;
    if (g_search.on) finish_search(nullptr);  // (a new search replaces one still waiting)
    part_all();
    g_search.on = true;
    g_search.q = std::to_string(++g_search_count);
    g_search.s = s;
    g_search.message = message;
    for (auto& [k, v] : g_clients)
        if (&v == &c) g_search.client = k;
    g_search.protocol = r.protocol;
    g_search.call = r.call;
    g_search.method = r.method;
    g_search.since = now_ms();
    g_search.line = "find " + g_search.q + " " + criteria;
    g_search.asked = 0;
    ask_search();
    log("cloud: looking for a room on CATONIX Online (%s; the game's version %06x)%s", criteria.c_str(), version_tag(),
        g_search.asked ? "" : ": as soon as it is connected");
    return true;
}

void matchmake_extension_call(Client& c, const Request& r, std::vector<Datagram>& replies) {
    In in{r.body};
    const auto ok = [&](const Out& body) { send_data(c, response(r, body.b), replies); };
    switch (r.method) {
    case 15:  // AutoMatchmakeWithSearchCriteria_Postpone(list<criteria>, Data<Gathering>, string) -> Data<Gathering>
    case 3: {  // AutoMatchmake_Postpone(Data<Gathering>, string) -> Data<Gathering>
        std::vector<Criterion> parsed;
        const std::string criteria = r.method == 15 ? search_criteria_text(in, &parsed) : std::string("none");
        Session s;
        std::string about;
        if (!make_session(c, in, s, about)) break;
        const std::string message = in.string();
        const char* call = r.method == 15 ? "AutoMatchmakeWithSearchCriteria_Postpone" : "AutoMatchmake_Postpone";
        // (CATONIX) Other phones' rooms first: the room the game proposes is made only when none is found.
        std::string cloud_criteria;
        for (const auto& cr : parsed) cloud_criteria += (cloud_criteria.empty() ? "" : "|") + cloud_criterion(cr.mode, cr.attribs);
        if (parsed.empty()) {
            std::vector<std::string> mine;
            for (size_t i = 0; i < s.attribs.size() && i < 3; ++i) mine.push_back(std::to_string(s.attribs[i]));
            cloud_criteria = cloud_criterion(std::to_string(s.mode), mine);
        }
        if (s.count_at && start_search(c, r, s, cloud_criteria, message)) {
            log("secure: Matchmake %s: searched %s; asked CATONIX Online (the game's own room if none: %s)", call,
                criteria.c_str(), about.c_str());
            return;  // (answered when the server answers: cloud_line)
        }
        log("secure: Matchmake %s: searched %s; %s: made %s, the game its host%s%s", call, criteria.c_str(),
            cloud::connected() ? "not a room this phone can publish" : "not connected to CATONIX Online",
            about.c_str(), message.empty() ? "" : ", message ", message.c_str());
        g_sessions[s.gid] = s;
        publish(g_sessions[s.gid]);
        ok(session_holder(s));
        return;
    }
    case 6: {  // CreateMatchmakeSession(Data<Gathering>, string) -> gid, session key (NEX 3.0)
        Session s;
        std::string about;
        if (!make_session(c, in, s, about)) break;
        log("secure: Matchmake CreateMatchmakeSession: made %s", about.c_str());
        g_sessions[s.gid] = s;
        publish(g_sessions[s.gid]);
        Out o;
        o.u32(s.gid).buffer(s.key);
        ok(o);
        return;
    }
    case 7: {  // JoinMatchmakeSession(gid, string) -> session key
        const uint32_t gid = in.u32();
        const auto it = g_sessions.find(gid);
        log("secure: Matchmake JoinMatchmakeSession %u -> %s", gid, it == g_sessions.end() ? "no such session" : "joined");
        if (it == g_sessions.end()) break;
        Out o;
        o.buffer(it->second.key);
        ok(o);
        return;
    }
    case 33: {  // AutoMatchmakeWithGatheringId_Postpone(list<gid>, Data<Gathering>, string) -> Data<Gathering>
        for (uint32_t n = in.u32(), i = 0; i < n && !in.bad && i < 64; ++i) in.u32();
        Session s;
        std::string about;
        if (!make_session(c, in, s, about)) break;
        log("secure: Matchmake AutoMatchmakeWithGatheringId_Postpone: made %s, the game its host", about.c_str());
        g_sessions[s.gid] = s;
        publish(g_sessions[s.gid]);
        ok(session_holder(s));
        return;
    }
    case 14: {  // UpdateMatchmakeSession(Data<Gathering>): the host's session as it is now (its buffer, its state)
        const std::string type = in.string();
        in.u32();
        const auto data = in.buffer();
        if (in.bad || data.size() < 4) break;
        const uint32_t gid = static_cast<uint32_t>(data[0]) | data[1] << 8 | data[2] << 16 |
                             static_cast<uint32_t>(data[3]) << 24;
        const auto it = g_sessions.find(gid);
        if (it != g_sessions.end()) {
            it->second.data.assign(data.begin(), data.end());
            it->second.type = type;
            read_layout(it->second);
            write_members_and_key(it->second);  // (CATONIX) the players in it and its key stay this server's
            publish(it->second);
        }
        log("secure: Matchmake UpdateMatchmakeSession %u (%zu bytes)%s", gid, data.size(),
            it == g_sessions.end() ? ": no such session (taken as done)" : "");
        ok(Out{});
        return;
    }
    case 30: {  // JoinMatchmakeSessionEx(gid, string, bool) -> session key
        const uint32_t gid = in.u32();
        const auto it = g_sessions.find(gid);
        log("secure: Matchmake JoinMatchmakeSessionEx %u -> %s", gid, it == g_sessions.end() ? "no such session" : "joined");
        if (it == g_sessions.end()) break;
        Out o;
        o.buffer(it->second.key);
        ok(o);
        return;
    }
    case 4: case 10: case 13: case 16: case 24: case 31: {  // BrowseMatchmakeSession, Get(lst)FriendNotificationData,
        // GetPlayingSession, GetMyBlackList, GetSimplePlayingSession: an empty list (no other player on one phone)
        log("secure: Matchmake method %u: an empty list (no other player here), body %s", r.method, hex(r.body).c_str());
        ok(Out{}.u32(0));
        return;
    }
    case 5:  // BrowseMatchmakeSessionWithHostUrls: two empty lists
        log("secure: Matchmake BrowseMatchmakeSessionWithHostUrls: none found (no other player here)");
        ok(Out{}.u32(0).u32(0));
        return;
    case 29:  // IsViolationUser -> flag, score
        ok(Out{}.u8(0).u32(0));
        return;
    case 1: case 2: case 8: case 9: case 11: case 12: case 23: case 25: case 26: case 27: case 28: case 34:
        // Close/OpenParticipation, ModifyCurrentGameAttribute, UpdateNotificationData, UpdateApplicationBuffer,
        // UpdateMatchmakeSessionAttribute, UpdatePrivacySetting, the black list's changes, ReportViolation,
        // UpdateProgressScore: nothing to answer
        log("secure: Matchmake method %u (done), body %s", r.method, hex(r.body).c_str());
        ok(Out{});
        return;
    default: break;
    }
    log("secure: Matchmake method %u not implemented (or unreadable), body (%zu bytes) %s", r.method, r.body.size(),
        hex(r.body, 1200).c_str());
    send_data(c, error_response(r, kNotImplemented), replies);
}

// ---------------------------------------------------------------- MatchMaking (0x15) and MatchMakingExt (0x32)
// (CATONIX) The gatherings are MatchmakeExtension's sessions (and any RegisterGathering makes); each has its owner
// alone in it on one phone. Methods from the Nintendo wiki's match-making and match-making-ext pages (NEX 3.0:
// UpdateSessionHostV1 and MigrateGatheringOwnershipV1 under their old ids).
uint32_t session_state(const Session& s) {
    return s.data.size() >= 32 ? static_cast<uint32_t>(s.data[28]) | s.data[29] << 8 | s.data[30] << 16 |
                                     static_cast<uint32_t>(s.data[31]) << 24
                               : 0;
}
void set_session_state(Session& s, uint32_t v) {
    if (s.data.size() >= 32)
        for (int i = 0; i < 4; ++i) s.data[28 + i] = static_cast<uint8_t>(v >> (8 * i));
}
Out station_list(uint32_t owner) {
    Out o;
    const auto it = g_stations.find(owner);
    if (it == g_stations.end()) return o.u32(0);
    return o.u32(1).string(it->second);
}
std::string name_of(uint32_t pid) {
    if (pid == principal_id()) return player_name();
    const auto it = g_names.find(pid);
    return it == g_names.end() ? std::to_string(pid) : it->second;
}
Out participant_details(const Session* s, uint32_t) {  // ParticipantDetails: pid, name, message, participants
    Out o;
    if (!s) return o.u32(0);
    o.u32(static_cast<uint32_t>(s->members.size()));
    for (uint32_t m : s->members) o.u32(m).string(name_of(m)).string("").u16(1);
    return o;
}
Out member_list(const Session* s) {
    Out o;
    if (!s) return o.u32(0);
    o.u32(static_cast<uint32_t>(s->members.size()));
    for (uint32_t m : s->members) o.u32(m);
    return o;
}
Out member_stations(const Session* s) {
    Out o;
    std::vector<const std::string*> urls;
    if (s)
        for (uint32_t m : s->members)
            if (const auto it = g_stations.find(m); it != g_stations.end()) urls.push_back(&it->second);
    o.u32(static_cast<uint32_t>(urls.size()));
    for (const auto* u : urls) o.string(*u);
    return o;
}
// (CATONIX) This phone leaves a room another phone hosts: its host is told.
void leave_remote(Session& s) {
    if (!s.host_vip) return;
    cloud::send_text("to " + vip_text(s.host_vip) + " leave " + std::to_string(s.gid) + " " +
                     std::to_string(principal_id()));
    log("cloud: left room %u (its host told)", s.gid);
    part_all();
}

void match_making_call(Client& c, const Request& r, std::vector<Datagram>& replies) {
    In in{r.body};
    const auto ok = [&](const Out& body) { send_data(c, response(r, body.b), replies); };
    const bool ext = r.protocol == 0x32;
    const auto find = [&](uint32_t gid) -> Session* {
        const auto it = g_sessions.find(gid);
        return it == g_sessions.end() ? nullptr : &it->second;
    };
    const auto lst_holders = [&](const std::vector<Session*>& found) {
        Out o;
        o.u32(static_cast<uint32_t>(found.size()));
        for (Session* f : found) o.raw(session_holder(*f).b);
        return o;
    };
    const char* name = ext ? "MatchMakingExt" : "MatchMaking";
    if (ext) {
        switch (r.method) {
        case 1: {  // EndParticipation(gid, string) -> bool
            const uint32_t gid = in.u32();
            if (Session* s = find(gid); s && s->owner == c.pid) g_sessions.erase(gid);
            else if (s && s->host_vip) leave_remote(*s), g_sessions.erase(gid);
            unpublish_if_gone();
            log("secure: %s EndParticipation %u", name, gid);
            ok(Out{}.u8(1));
            return;
        }
        case 2: {  // GetParticipants(gid, bool) -> list<pid>
            ok(member_list(find(in.u32())));
            return;
        }
        case 3: {  // GetDetailedParticipants(gid, bool) -> list<ParticipantDetails>
            ok(participant_details(find(in.u32()), c.pid));
            return;
        }
        case 4: {  // GetParticipantsURLs(list<gid>) -> list<GatheringURLs (gid, list<StationURL>)>
            Out o;
            std::vector<uint32_t> gids;
            for (uint32_t n = in.u32(), i = 0; i < n && !in.bad && i < 64; ++i) gids.push_back(in.u32());
            o.u32(static_cast<uint32_t>(gids.size()));
            for (uint32_t gid : gids) o.u32(gid).raw(member_stations(find(gid)).b);
            ok(o);
            return;
        }
        case 5: ok(Out{}.string("")); return;  // GetGatheringRelations -> string
        case 6: ok(Out{}); return;              // DeleteFromDeletions
        default: break;
        }
    } else {
        switch (r.method) {
        case 1: {  // RegisterGathering(Data<Gathering>) -> gid
            Session s;
            std::string about;
            if (!make_session(c, in, s, about)) break;
            log("secure: %s RegisterGathering: made %s", name, about.c_str());
            g_sessions[s.gid] = s;
            ok(Out{}.u32(s.gid));
            return;
        }
        case 2: {  // UnregisterGathering(gid) -> bool
            const uint32_t gid = in.u32();
            log("secure: %s UnregisterGathering %u", name, gid);
            if (Session* s = find(gid); s && s->host_vip) leave_remote(*s);
            g_sessions.erase(gid);
            unpublish_if_gone();
            ok(Out{}.u8(1));
            return;
        }
        case 3: {  // UnregisterGatherings(list<gid>) -> bool
            for (uint32_t n = in.u32(), i = 0; i < n && !in.bad && i < 64; ++i) {
                const uint32_t gid = in.u32();
                if (Session* s = find(gid); s && s->host_vip) leave_remote(*s);
                g_sessions.erase(gid);
            }
            unpublish_if_gone();
            ok(Out{}.u8(1));
            return;
        }
        case 4: {  // UpdateGathering(Data<Gathering>) -> bool
            const std::string type = in.string();
            in.u32();
            const auto data = in.buffer();
            if (data.size() >= 4) {
                const uint32_t gid = static_cast<uint32_t>(data[0]) | data[1] << 8 | data[2] << 16 |
                                     static_cast<uint32_t>(data[3]) << 24;
                if (Session* s = find(gid)) s->data.assign(data.begin(), data.end()), s->type = type;
                log("secure: %s UpdateGathering %u", name, gid);
            }
            ok(Out{}.u8(1));
            return;
        }
        case 5: case 6: case 7: case 8: case 11: case 12: case 14: case 26: case 27: case 31: case 33: case 35:
        case 36: case 43:
            // Invite, Accept/Decline/CancelInvitation, Participate, CancelParticipation, AddParticipants,
            // LaunchSession, UpdateSessionURL, ReportStats, DeleteGathering, DeleteFromDeletions,
            // MigrateGatheringOwnershipV1, UpdateGatheringOwnership -> bool
            log("secure: %s method %u (done), body %s", name, r.method, hex(r.body).c_str());
            ok(Out{}.u8(1));
            return;
        case 38: case 39: case 40:  // RegisterLocalURL(s), UpdateSessionHostV1 -> nothing
            log("secure: %s method %u (done), body %s", name, r.method, hex(r.body).c_str());
            ok(Out{});
            return;
        case 9: case 10: case 17: case 18: case 19: case 23: case 24: case 25: case 37:
            // GetInvitationsSent/Received, FindByType, FindByDescription(Regex), FindByParticipants, FindInvitations,
            // FindBySQLQuery, FindByDescriptionLike: an empty list (no other player on one phone)
            log("secure: %s method %u: an empty list (no other player here)", name, r.method);
            ok(Out{}.u32(0));
            return;
        case 13: {  // GetParticipants(gid) -> list<pid>
            ok(member_list(find(in.u32())));
            return;
        }
        case 15: ok(participant_details(find(in.u32()), c.pid)); return;  // GetDetailedParticipants
        case 16: {  // GetParticipantsURLs(gid) -> list<StationURL>
            ok(member_stations(find(in.u32())));
            return;
        }
        case 41: {  // GetSessionURLs(gid) -> list<StationURL> (its host's)
            Session* s = find(in.u32());
            ok(station_list(s ? s->owner : 0));
            return;
        }
        case 20: {  // FindByID(list<gid>) -> list<Data<Gathering>>
            std::vector<Session*> found;
            for (uint32_t n = in.u32(), i = 0; i < n && !in.bad && i < 64; ++i)
                if (Session* s = find(in.u32())) found.push_back(s);
            ok(lst_holders(found));
            return;
        }
        case 21: {  // FindBySingleID(gid) -> bool, Data<Gathering>
            Session* s = find(in.u32());
            if (s) ok(Out{}.u8(1).raw(session_holder(*s).b));
            else ok(Out{}.u8(0).string("").u32(4).u32(0));
            return;
        }
        case 22: {  // FindByOwner(pid, ResultRange) -> list<Data<Gathering>>
            const uint32_t owner = in.u32();
            std::vector<Session*> found;
            for (auto& [gid, s] : g_sessions)
                if (s.owner == owner) found.push_back(&s);
            ok(lst_holders(found));
            return;
        }
        case 28: {  // GetSessionURL(gid) -> bool, string
            Session* s = find(in.u32());
            const auto st = s ? g_stations.find(s->owner) : g_stations.end();
            ok(Out{}.u8(st != g_stations.end()).string(st != g_stations.end() ? st->second : ""));
            return;
        }
        case 29: {  // GetState(gid) -> bool, state
            Session* s = find(in.u32());
            ok(Out{}.u8(s != nullptr).u32(s ? session_state(*s) : 0));
            return;
        }
        case 30: {  // SetState(gid, state) -> bool
            const uint32_t gid = in.u32(), state = in.u32();
            if (Session* s = find(gid)) set_session_state(*s, state);
            log("secure: %s SetState %u -> %u", name, gid, state);
            ok(Out{}.u8(1));
            return;
        }
        case 32: ok(Out{}.u8(1).u32(0)); return;  // GetStats -> bool, list<GatheringStats> (empty)
        case 34: ok(Out{}.u8(1).u32(0)); return;  // GetPendingDeletions -> bool, list (empty)
        default: break;
        }
    }
    log("secure: %s method %u not implemented (or unreadable), body (%zu bytes) %s", name, r.method, r.body.size(),
        hex(r.body, 1200).c_str());
    send_data(c, error_response(r, kNotImplemented), replies);
}

// ---------------------------------------------------------------- Ranking (0x70) and Utility (0x6E)
// (CATONIX) The player's own scores and common data, kept while the game runs; the rankings hold only them (no other
// player on one phone). NEX 3.0's RankingRankData (no update time) and RankingResult (Nintendo wiki: ranking).
struct Score {
    uint32_t score = 0;
    Bytes groups;
    uint64_t param = 0, unique = 0;
};
std::map<uint32_t, Score> g_scores;  // category -> the player's score
Bytes g_common_data;
uint64_t g_unique_id = 0;

Out ranking_result(uint32_t category, uint32_t pid) {
    Out o;
    const auto it = g_scores.find(category);
    if (it == g_scores.end()) {
        o.u32(0);
    } else {
        o.u32(1).u32(pid).u64(it->second.unique).u32(1).u32(category).u32(it->second.score);
        o.u32(static_cast<uint32_t>(it->second.groups.size())).raw(it->second.groups);
        o.u64(it->second.param).buffer(g_common_data);
    }
    return o.u32(it == g_scores.end() ? 0 : 1).u64(nex_now());
}

void ranking_call(Client& c, const Request& r, std::vector<Datagram>& replies) {
    In in{r.body};
    const auto ok = [&](const Out& body) { send_data(c, response(r, body.b), replies); };
    const auto skip_order = [&] { in.u8(), in.u8(), in.u8(), in.u8(), in.u32(), in.u8(); };  // RankingOrderParam
    switch (r.method) {
    case 1: {  // UploadScore(RankingScoreData, unique id)
        const uint32_t category = in.u32();
        Score s;
        s.score = in.u32();
        in.u8(), in.u8();  // order by, update mode
        const auto groups = in.take(in.u32());
        s.groups.assign(groups.begin(), groups.end());
        s.param = in.u64();
        s.unique = in.u64();
        log("secure: Ranking UploadScore category %u score %u", category, s.score);
        g_scores[category] = s;
        ok(Out{});
        return;
    }
    case 2: g_scores.erase(in.u32()); ok(Out{}); return;  // DeleteScore
    case 3: g_scores.clear(); ok(Out{}); return;           // DeleteAllScores
    case 4: {                                              // UploadCommonData(buffer, unique id)
        const auto d = in.buffer();
        g_common_data.assign(d.begin(), d.end());
        ok(Out{});
        return;
    }
    case 5: g_common_data.clear(); ok(Out{}); return;  // DeleteCommonData
    case 6: ok(Out{}.buffer(g_common_data)); return;    // GetCommonData -> buffer
    case 7: case 8: ok(Out{}); return;                  // ChangeAttributes, ChangeAllAttributes
    case 9: {  // GetRanking(mode u8, category, RankingOrderParam, unique id, pid) -> RankingResult
        in.u8();
        const uint32_t category = in.u32();
        log("secure: Ranking GetRanking category %u -> %s", category,
            g_scores.count(category) ? "your score alone" : "empty");
        ok(ranking_result(category, c.pid));
        return;
    }
    case 10: ok(Out{}.u32(1)); return;  // GetApproxOrder -> 1st
    case 11: ok(Out{}.u32(0)); return;  // GetStats -> RankingStats (an empty list of doubles)
    case 12: case 13: {  // GetRankingByPIDList / ByUniqueIdList(list, mode, category, order, unique id)
        const uint32_t n = in.u32();
        for (uint32_t i = 0; i < n && !in.bad && i < 256; ++i) r.method == 12 ? in.u32() : (in.u64(), 0u);
        in.u8();
        const uint32_t category = in.u32();
        ok(ranking_result(category, c.pid));
        return;
    }
    case 14: {  // GetCachedTopXRanking(category, order) -> RankingCachedResult
        const uint32_t category = in.u32();
        skip_order();
        ok(ranking_result(category, c.pid).u64(nex_now()).u64(nex_now()).u8(10));
        return;
    }
    case 15: {  // GetCachedTopXRankings(list<category>, list<order>) -> list<RankingCachedResult>
        std::vector<uint32_t> categories;
        for (uint32_t n = in.u32(), i = 0; i < n && !in.bad && i < 64; ++i) categories.push_back(in.u32());
        Out o;
        o.u32(static_cast<uint32_t>(categories.size()));
        for (uint32_t cat : categories) o.raw(ranking_result(cat, c.pid).u64(nex_now()).u64(nex_now()).u8(10).b);
        ok(o);
        return;
    }
    default: break;
    }
    log("secure: Ranking method %u not implemented, body (%zu bytes) %s", r.method, r.body.size(), hex(r.body, 1200).c_str());
    send_data(c, error_response(r, kNotImplemented), replies);
}

void utility_call(Client& c, const Request& r, std::vector<Datagram>& replies) {
    const auto ok = [&](const Out& body) { send_data(c, response(r, body.b), replies); };
    if (g_unique_id == 0) g_unique_id = (static_cast<uint64_t>(c.pid) << 32) | 1;
    switch (r.method) {
    case 1: ok(Out{}.u64(g_unique_id)); return;                  // AcquireNexUniqueId
    case 2: case 5: ok(Out{}.u64(g_unique_id).u64(0)); return;   // ...WithPassword, GetAssociated...: UniqueIdInfo
    case 6: ok(Out{}.u32(1).u64(g_unique_id).u64(0)); return;    // GetAssociatedNexUniqueIdsWithMyPrincipalId
    case 3: case 4: ok(Out{}); return;                           // Associate...
    case 7: case 8: ok(Out{}.u32(0)); return;                    // Get(Integer|String)Settings: an empty map
    default: break;
    }
    log("secure: Utility method %u not implemented, body (%zu bytes) %s", r.method, r.body.size(), hex(r.body, 1200).c_str());
    send_data(c, error_response(r, kNotImplemented), replies);
}

void secure_call(Client& c, const Request& r, std::vector<Datagram>& replies) {
    In in{r.body};
    const auto ok = [&](const Out& body) { send_data(c, response(r, body.b), replies); };
    if (r.protocol == 0xB && (r.method == 1 || r.method == 4)) {  // Register / RegisterEx(list<StationURL>, ...)
        std::vector<std::string> urls;
        for (uint32_t n = in.u32(), i = 0; i < n && !in.bad && i < 16; ++i) urls.push_back(in.string());
        std::string all;
        for (const auto& u : urls) all += " " + u;
        const std::string pub = urls.empty() ? "prudp:/" : public_station(urls[0]);
        g_stations[c.pid] = pub;
        log("secure: Register%s%s -> cid %u, public %s", r.method == 4 ? "Ex" : "", all.c_str(), c.cid, pub.c_str());
        Out body;
        body.u32(kSuccess).u32(c.cid).string(pub);
        ok(body);
    } else if (r.protocol == 0xB && (r.method == 6 || r.method == 7 || r.method == 8)) {  // UpdateURLs, ReplaceURL,
        log("secure: method %u (no answer needed), body %s", r.method, hex(r.body).c_str());  // SendReport
        // (CATONIX) the game's station URL as it is now: what other phones are given
        std::string url;
        if (r.method == 6 && in.u32() > 0) url = in.string();
        if (r.method == 7) in.string(), url = in.string();
        if (!in.bad && url.starts_with("prudp")) {
            g_stations[c.pid] = public_station(url);
            log("secure: station URL now %s", g_stations[c.pid].c_str());
            if (const auto it = g_sessions.find(g_hosted); it != g_sessions.end()) publish(it->second);
        }
        ok(Out{});
    } else if (r.protocol == 0xB && r.method == 5) {  // TestConnectivity
        log("secure: TestConnectivity");
        ok(Out{});
    } else if (r.protocol == 0x73) {
        datastore_call(c, r, replies);
    } else if (r.protocol == 0x6D) {
        matchmake_extension_call(c, r, replies);
    } else if (r.protocol == 0x15 || r.protocol == 0x32) {
        match_making_call(c, r, replies);
    } else if (r.protocol == 0x70) {
        ranking_call(c, r, replies);
    } else if (r.protocol == 0x6E) {
        utility_call(c, r, replies);
    } else if (r.protocol == 0xB && r.method == 3) {  // RequestURLs(cid, pid) -> bool, list<StationURL>
        in.u32();
        const uint32_t pid = in.u32();
        ok(Out{}.u8(g_stations.count(pid) ? 1 : 0).raw(station_list(pid).b));
    } else if (r.protocol == 0xB && r.method == 2) {  // RequestConnectionData(cid, pid) -> bool, list (empty)
        ok(Out{}.u8(0).u32(0));
    } else if (r.protocol == 0x3 && r.method == 6) {  // NAT traversal GetRelaySignatureKey
        log("secure: NATTraversal GetRelaySignatureKey: no relay");
        ok(Out{}.u32(0).u64(nex_now()).string("").u16(0).u32(0).u32(0x10100600));
    } else if (r.protocol == 0x3) {  // NAT traversal: answered as done (the relay needs no hole punching)
        log("secure: NATTraversal method %u, body %s", r.method, hex(r.body).c_str());
        // (CATONIX) RequestProbeInitiation(list<StationURL>) / RequestProbeInitiationExt(list<StationURL>, StationURL):
        // each target phone's game is asked to probe this one (InitiateProbe), as a NEX server does.
        if (r.method == 1 || r.method == 3) {
            std::vector<std::string> targets;
            for (uint32_t n = in.u32(), i = 0; i < n && !in.bad && i < 16; ++i) targets.push_back(in.string());
            std::string self = r.method == 3 ? in.string() : std::string();
            if (self.empty() || in.bad) {
                const auto st = g_stations.find(c.pid);
                self = st == g_stations.end() ? "" : st->second;
            } else {
                self = public_station(self);
            }
            for (const auto& t : targets) {
                const uint32_t a = station_address(t);
                if (!is_remote(a) || self.empty()) continue;
                cloud::send_text("to " + vip_text(a) + " probe " + to_hex(self));
                log("cloud: %s asked to probe this phone", ip_text(a).c_str());
            }
        }
        ok(Out{});
    } else {
        log("secure: protocol 0x%X method %u not implemented, body (%zu bytes) %s", r.protocol, r.method, r.body.size(),
            hex(r.body, 1200).c_str());
        send_data(c, error_response(r, kNotImplemented), replies);
    }
}

// ---------------------------------------------------------------- packets
void handle_message(Client& c, const Bytes& m, std::vector<Datagram>& replies) {
    Request r;
    if (m.size() > 4 && !(m[4] & 0x80)) {  // (CATONIX) the game's answer to a call of the server's (a notification)
        static int answered = 0;
        if (answered++ < 8) log("secure: the game answered the server's call (%zu bytes)", m.size());
        return;
    }
    if (!parse_request(m, r)) {
        log("%s: a message that is not an RMC request (%zu bytes) %s", c.server_port == kAuthPort ? "auth" : "secure",
            m.size(), hex(m).c_str());
        return;
    }
    if (c.server_port == kAuthPort) auth_call(c, r, replies);
    else secure_call(c, r, replies);
}

void handle_reliable(Client& c, Packet p, std::vector<Datagram>& replies) {
    if (p.substream != 0) {
        log("packet on substream %u ignored", p.substream);
        return;
    }
    if (static_cast<int16_t>(p.id - c.next_recv) < 0) return;  // a resend we had
    c.early.emplace(p.id, std::move(p));
    for (auto it = c.early.find(c.next_recv); it != c.early.end(); it = c.early.find(c.next_recv)) {
        Packet q = std::move(it->second);
        c.early.erase(it);
        ++c.next_recv;
        if (q.type == kData) {
            c.recv_rc4.apply(q.payload.data(), q.payload.size());
            c.fragments.insert(c.fragments.end(), q.payload.begin(), q.payload.end());
            if (q.fragment == 0) {
                const Bytes m = std::move(c.fragments);
                c.fragments.clear();
                handle_message(c, m, replies);
            }
        } else if (q.type == kDisconnect) {
            log("%s: the game closed its connection", c.server_port == kAuthPort ? "auth" : "secure");
        }
    }
}

void handle_packet(uint16_t port, uint32_t from, uint16_t from_port, Packet& p, std::vector<Datagram>& replies) {
    const auto key = std::make_tuple(from, from_port, p.source, port);
    const char* server = port == kAuthPort ? "auth" : "secure";
    if (p.type == kSyn && !(p.flags & kFlagAck)) {
        check_signature(server, p, nullptr);
        Client& c = g_clients[key];
        c = Client{};
        c.minor_version = p.minor_version;
        c.old_signatures = p.minor_version < 2;
        c.server_port = port;
        c.server_stream = p.dest;
        c.client_stream = p.source;
        Out sig;
        sig.u32(from).u16(from_port).u16(port).u32(g_random()).u32(g_random()).u16(0);
        std::copy(sig.b.begin(), sig.b.begin() + 16, c.our_sig.begin());
        Packet ack;
        ack.type = kSyn;
        ack.flags = kFlagAck;
        ack.connection_sig = c.our_sig;
        ack.minor_version = p.minor_version;
        ack.functions = p.functions;
        ack.max_substream = p.max_substream;
        log("%s: SYN from %s:%u (minor version %u, functions 0x%X, substreams %u): %s signatures", server,
            ip_text(from).c_str(), from_port, p.minor_version, p.functions, p.max_substream,
            c.old_signatures ? "old-style" : "new-style");
        send_packet(c, ack, replies, false);
        return;
    }
    const auto it = g_clients.find(key);
    if (it == g_clients.end()) {
        log("%s: %s from an unknown connection %s:%u", server, type_name(p.type), ip_text(from).c_str(), from_port);
        return;
    }
    Client& c = it->second;
    if (p.type == kConnect && !(p.flags & kFlagAck)) {
        check_signature(server, p, &c);
        c.their_sig = p.connection_sig;
        c.remote_session = p.session;
        c.local_session = p.session;  // (as Nintendo's servers answer: the game's own session id back)
        c.minor_version = p.minor_version;
        c.functions = p.functions;
        c.max_substream = p.max_substream;
        c.send_rc4.set_key(as_bytes("CD&ML"));
        c.recv_rc4.set_key(as_bytes("CD&ML"));
        Bytes answer;
        if (port == kSecurePort) {
            In in{p.payload};
            const auto ticket = in.buffer();
            const auto request = in.buffer();
            uint32_t pid = 0;
            Bytes session_key, plain;
            if (in.bad || !open_ticket(ticket, pid, session_key) || !kerberos_decrypt(session_key, request, plain) ||
                plain.size() != 12) {
                log("secure: CONNECT with a ticket this server cannot read (%zu bytes)", p.payload.size());
                return;
            }
            In pl{plain};
            const uint32_t claimed = pl.u32();
            pl.u32();  // (the game's connection id: this server gives its own in Register)
            const uint32_t check = pl.u32();
            if (claimed != pid) log("secure: the ticket is %u's but the game says %u", pid, claimed);
            c.pid = pid;
            c.cid = g_next_cid++;
            c.session_key = session_key;
            c.send_rc4.set_key(session_key);
            c.recv_rc4.set_key(session_key);
            c.logged_in = true;
            answer = Out{}.u32(4).u32(check + 1).b;
            log("secure: CONNECT from pid %u", pid);
        } else {
            log("auth: CONNECT");
        }
        Packet ack;
        ack.type = kConnect;
        ack.flags = kFlagAck | kFlagHasSize;
        ack.connection_sig = {};
        ack.minor_version = p.minor_version;
        ack.functions = p.functions;
        ack.max_substream = p.max_substream;
        ack.id = 1;
        ack.payload = std::move(answer);
        send_packet(c, std::move(ack), replies, false);
        return;
    }
    check_signature(server, p, &c);
    if (p.flags & kFlagMultiAck) return;
    if (p.flags & kFlagAck) return;  // (an acknowledgement of ours: nothing is ever resent here)
    if (p.flags & kFlagNeedAck) send_ack(c, p, replies);
    if (p.flags & kFlagReliable) {
        handle_reliable(c, std::move(p), replies);
    } else if (p.type == kDisconnect) {
        log("%s: disconnected", server);
        g_clients.erase(it);
    } else if (p.type == kData) {
        log("%s: unreliable DATA (%zu bytes) ignored", server, p.payload.size());
    }
}

// ---------------------------------------------------------------- the player
std::filesystem::path data_folder() {
    for (const char* name : {"XDG_DATA_HOME", "HOME"}) {
        if (const char* v = std::getenv(name); v && *v)
            return std::filesystem::path(v) / (std::string_view(name) == "HOME" ? ".local/share/ttt2" : "ttt2");
    }
    return ".";
}

struct Player {
    uint32_t pid = 0;
    std::string password;
};

const Player& player() {
    static const Player p = [] {
        Player out;
        const std::filesystem::path file = data_folder() / "catonix_online_id.txt";
        std::ifstream in(file);
        unsigned long pid = 0;
        std::string password;
        if (in >> pid >> password && pid >= 0x10000000 && pid < 0x7FFFFFFF && password.size() == 16) {
            out.pid = static_cast<uint32_t>(pid);
            out.password = password;
            return out;
        }
        std::random_device rd;
        std::mt19937 r{rd()};
        out.pid = 0x10000000u + r() % 0x6FFFFFFFu;
        static const char kChars[] = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
        for (int i = 0; i < 16; ++i) out.password += kChars[r() % 62];
        std::error_code ec;
        std::filesystem::create_directories(file.parent_path(), ec);
        std::ofstream(file) << out.pid << " " << out.password << "\n";
        return out;
    }();
    return p;
}


// An upload's bytes: a multipart/form-data body's file part (the last part, or the one named "file"), else the body.
Bytes upload_data(std::span<const uint8_t> body) {
    const std::string text(body.begin(), body.end());
    if (!text.starts_with("--")) return Bytes(body.begin(), body.end());
    const size_t eol = text.find("\r\n");
    if (eol == std::string::npos) return Bytes(body.begin(), body.end());
    const std::string boundary = text.substr(0, eol);
    Bytes chosen;
    for (size_t at = 0; (at = text.find(boundary, at)) != std::string::npos;) {
        const size_t head = at + boundary.size();
        if (text.compare(head, 2, "--") == 0) break;  // the closing boundary
        const size_t data = text.find("\r\n\r\n", head);
        const size_t next = text.find("\r\n" + boundary, head);
        if (data == std::string::npos || next == std::string::npos || data > next) break;
        const std::string headers = text.substr(head, data - head);
        Bytes part(body.begin() + static_cast<long>(data + 4), body.begin() + static_cast<long>(next));
        if (chosen.empty() || headers.find("name=\"file\"") != std::string::npos ||
            headers.find("filename=") != std::string::npos)
            chosen = std::move(part);
        at = next + 2;
    }
    return chosen;
}

} // namespace

bool http(const std::string& method, const std::string& url, std::span<const uint8_t> body, int& status,
          std::vector<uint8_t>& response) {
    const std::string prefix = "http://" + ip_text(kServerAddress) + ":" + std::to_string(kObjectPort) + "/datastore/";
    if (!url.starts_with(prefix)) return false;
    std::lock_guard lock(g_mutex);
    read_objects();
    const uint64_t id = std::strtoull(url.c_str() + prefix.size(), nullptr, 10);
    const auto it = g_objects.find(id);
    const std::filesystem::path file = objects_folder() / (std::to_string(id) + ".bin");
    if (method == "GET") {
        std::ifstream in(file, std::ios::binary);
        if (it == g_objects.end() || !it->second.complete || !in) {
            status = 404;
            log("http: GET %s -> 404 (no such object)", url.c_str());
            return true;
        }
        response.assign(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
        status = 200;
        log("http: GET %s -> 200, %zu bytes", url.c_str(), response.size());
        return true;
    }
    if (it == g_objects.end() || it->second.complete) {
        status = 409;
        log("http: %s %s (%zu bytes) -> 409 (not waiting for an upload)", method.c_str(), url.c_str(), body.size());
        return true;
    }
    const Bytes data = upload_data(body);
    std::error_code ec;
    std::filesystem::create_directories(objects_folder(), ec);
    std::ofstream(file, std::ios::binary).write(reinterpret_cast<const char*>(data.data()),
                                                 static_cast<std::streamsize>(data.size()));
    it->second.uploaded = true;
    it->second.size = static_cast<uint32_t>(data.size());
    // (CATONIX) The status an upload is answered with: S3's form upload answers 204 unless the form asks for 200 or
    // 201 (success_action_status), and the game's code may take only one of them: each try of the game's takes the
    // next, 204 first (what S3 and MinIO answer by default), until the game takes one (CompletePostObject's log).
    static const int kStatuses[] = {204, 200, 201};
    static size_t tries = 0;
    status = kStatuses[tries++ % 3];
    g_upload_status = status;
    log("http: %s %s, %zu bytes (%zu of data) -> %d", method.c_str(), url.c_str(), body.size(), data.size(), status);
    return true;
}

uint32_t address_of(std::string_view host) {
    if (host == "nncs1.app.nintendowifi.net") return kServerAddress;
    if (host == "nncs2.app.nintendowifi.net") return kNatAddress2;
    return 0;
}

// The NAT check (the documented behaviour of Nintendo's nncs servers): types 1, 4, 5, 101 and 103 are answered from
// the address and port the request went to, 3 and 102 from the same address's other port, 2 from the other server's
// address and other port. Each answer is the request with the external port and address filled in, and the server's
// own address last.
bool nat_check(uint32_t to_address, uint16_t to_port, uint32_t from_address, uint16_t from_port,
               std::span<const uint8_t> data, std::vector<Datagram>& replies) {
    if (to_address != kServerAddress && to_address != kNatAddress2) return false;
    const auto be32 = [](const uint8_t* p) {
        return static_cast<uint32_t>(p[0]) << 24 | static_cast<uint32_t>(p[1]) << 16 | p[2] << 8 | p[3];
    };
    const auto known = [](uint32_t t) { return (t >= 1 && t <= 5) || (t >= 101 && t <= 103); };
    // (Build 14's game also probed a port other than 10025 and 10125, 33335: any 16-byte request of a known type to
    // a NAT check server's address is answered, but never on the NEX servers' own ports.)
    if (to_port != kNatPort && to_port != kNatPort2) {
        if (to_address == kServerAddress && (to_port == kAuthPort || to_port == kSecurePort || to_port == kObjectPort))
            return false;
        if (data.size() != 16 || !known(be32(data.data()))) {
            if (to_address == kServerAddress) return false;
            log("nat: %zu bytes to %s:%u: not a NAT check request, not answered", data.size(),
                ip_text(to_address).c_str(), to_port);
            return true;
        }
    }
    if (data.size() < 16) {
        log("nat: a request of %zu bytes to port %u ignored", data.size(), to_port);
        return true;
    }
    const auto put32 = [](uint8_t* p, uint32_t v) {
        p[0] = static_cast<uint8_t>(v >> 24), p[1] = static_cast<uint8_t>(v >> 16);
        p[2] = static_cast<uint8_t>(v >> 8), p[3] = static_cast<uint8_t>(v);
    };
    const uint32_t type = be32(data.data());
    const uint16_t other_port = to_port == kNatPort2 ? kNatPort : kNatPort2;
    const uint32_t other_address = to_address == kServerAddress ? kNatAddress2 : kServerAddress;
    Datagram d;
    d.data.assign(data.begin(), data.begin() + 16);
    put32(d.data.data() + 4, from_port);
    put32(d.data.data() + 8, from_address);
    put32(d.data.data() + 12, to_address);
    d.from_address = to_address, d.from_port = to_port;
    switch (type) {
    case 1: case 4: case 5: case 101: case 103: break;
    case 3: case 102: d.from_port = other_port; break;
    case 2: d.from_address = other_address, d.from_port = other_port; break;
    default:
        log("nat: request type %u to %s:%u not known: not answered", type, ip_text(to_address).c_str(), to_port);
        return true;
    }
    static int logged = 0;
    if (logged++ < 40)
        log("nat: type %u to %s:%u -> answered from %s:%u (no NAT: external %s:%u)", type, ip_text(to_address).c_str(),
            to_port, ip_text(d.from_address).c_str(), d.from_port, ip_text(from_address).c_str(), from_port);
    replies.push_back(std::move(d));
    return true;
}

bool is_remote(uint32_t address) {
    return (address >> 16) == (kServerAddress >> 16) && address != kServerAddress && address != kNatAddress2 &&
           (address & 0xFFFF) != 0 && address != local_address();
}

// (CATONIX) A line from CATONIX Online.
void cloud_line(const std::string& line) {
    std::lock_guard lock(g_mutex);
    const auto w = words_of(line);
    if (w.empty()) return;
    if (w[0] == "found" && w.size() >= 3) {
        if (!g_search.on || w[1] != g_search.q) return;  // (an answer that came too late)
        if (w[2] == "-" || w.size() < 9) {
            log("cloud: no room to join on CATONIX Online: the game hosts its own");
            return finish_search(nullptr);
        }
        const uint32_t vip = static_cast<uint32_t>(std::strtoul(w[2].c_str(), nullptr, 16));
        Session r;
        r.gid = static_cast<uint32_t>(std::strtoul(w[3].c_str(), nullptr, 10));
        r.owner = static_cast<uint32_t>(std::strtoul(w[4].c_str(), nullptr, 10));
        r.key = from_hex(w[5]);
        r.data = from_hex(w[6]);
        r.type = "MatchmakeSession";
        r.host_vip = vip;
        read_layout(r);
        if (!is_remote(vip) || !r.count_at || r.key.empty() || r.owner == principal_id()) {
            log("cloud: a room from CATONIX Online that cannot be read: the game hosts its own");
            return finish_search(nullptr);
        }
        r.members = {r.owner, principal_id()};
        write_members_and_key(r);
        const std::string station = [&] {
            const Bytes b = from_hex(w[7]);
            return std::string(b.begin(), b.end());
        }();
        const Bytes name = from_hex(w[8]);
        g_stations[r.owner] = station;
        g_names[r.owner] = std::string(name.begin(), name.end());
        g_vips[r.owner] = vip;
        g_sessions[r.gid] = r;
        const auto me = g_stations.find(principal_id());
        cloud::send_text("to " + w[2] + " join " + std::to_string(r.gid) + " " + std::to_string(principal_id()) + " " +
                         to_hex(player_name()) + " " + to_hex(me == g_stations.end() ? "prudp:/" : me->second) + " " +
                         (g_search.message.empty() ? "00" : to_hex(g_search.message)));
        // (No player's name in the log, which players send around: the address on the game's network tells who is who.)
        log("cloud: joined room %u (host %s, %u players at most), host station %s", r.gid, ip_text(vip).c_str(), r.max,
            station.c_str());
        part_all();
        meet(vip, r.owner);
        return finish_search(&g_sessions[r.gid]);
    }
    if (w[0] == "from" && w.size() >= 3) {
        const uint32_t vip = static_cast<uint32_t>(std::strtoul(w[1].c_str(), nullptr, 16));
        const std::string& what = w[2];
        if (what == "join" && w.size() >= 7) {
            const uint32_t gid = static_cast<uint32_t>(std::strtoul(w[3].c_str(), nullptr, 10));
            const uint32_t pid = static_cast<uint32_t>(std::strtoul(w[4].c_str(), nullptr, 10));
            const Bytes name = from_hex(w[5]), station = from_hex(w[6]);
            const Bytes message = w.size() >= 8 && w[7] != "00" ? from_hex(w[7]) : Bytes{};
            const auto it = g_sessions.find(gid);
            if (it == g_sessions.end() || it->second.host_vip || pid == principal_id()) {
                log("cloud: %s wants to join room %u, which this phone does not host", ip_text(vip).c_str(), gid);
                cloud::send_text("to " + w[1] + " gone " + std::to_string(gid));
                return;
            }
            Session& s = it->second;
            g_names[pid] = std::string(name.begin(), name.end());
            g_stations[pid] = std::string(station.begin(), station.end());
            g_vips[pid] = vip;
            if (std::find(s.members.begin(), s.members.end(), pid) == s.members.end()) s.members.push_back(pid);
            write_members_and_key(s);
            publish(s);
            log("cloud: %s joined room %u: %zu of %u players", ip_text(vip).c_str(), gid, s.members.size(), s.max);
            meet(vip, pid);
            notify_game(3001, pid, gid, pid, std::string(message.begin(), message.end()),
                        "NotificationEvent 3001 (a player joined)");
            return;
        }
        if (what == "leave" && w.size() >= 5) {
            const uint32_t gid = static_cast<uint32_t>(std::strtoul(w[3].c_str(), nullptr, 10));
            const uint32_t pid = static_cast<uint32_t>(std::strtoul(w[4].c_str(), nullptr, 10));
            const auto it = g_sessions.find(gid);
            if (it == g_sessions.end() || it->second.host_vip) return;
            Session& s = it->second;
            const auto m = std::find(s.members.begin(), s.members.end(), pid);
            if (m == s.members.end()) return;
            s.members.erase(m);
            write_members_and_key(s);
            publish(s);
            log("cloud: %s left room %u", ip_text(vip).c_str(), gid);
            g_others.erase(vip);
            notify_game(3008, pid, gid, pid, "", "NotificationEvent 3008 (a player left)");
            return;
        }
        if (what == "gone" && w.size() >= 4) {
            log("cloud: the room this phone joined (%s) is gone", w[3].c_str());
            return;
        }
        if (what == "fighters" && w.size() >= 4) {
            std::string text;
            for (size_t i = 3; i < w.size(); ++i) text += (i > 3 ? " " : "") + w[i];
            if (text.size() > 3000) return;
            if (const auto o = g_others.find(vip); o != g_others.end()) o->second.fighters = text;
            else if (g_early.size() < 8) g_early[vip] = text;
            log("cloud: %s's fighters: %s", ip_text(vip).c_str(), text.substr(0, 600).c_str());
            return;
        }
        if (what == "probe" && w.size() >= 4) {
            const Bytes url = from_hex(w[3]);
            const std::string text(url.begin(), url.end());
            Out body;
            body.string(text);
            call_game(0x03, 2, body, "NATTraversal InitiateProbe (another phone asked)");
            return;
        }
        log("cloud: from %s: %s (not known)", ip_text(vip).c_str(), what.c_str());
        return;
    }
    if (w[0] == "nobody" || w[0] == "error") log("cloud: the server says %s", line.substr(0, 120).c_str());
}

void cloud_tick() {
    std::lock_guard lock(g_mutex);
    ask_search();
    if (g_search.on && now_ms() - g_search.since > kSearchWaitMs) {
        log("cloud: %s: the game hosts its own room", g_search.asked ? "CATONIX Online did not answer the search in time"
                                                                     : "no connection to CATONIX Online in time");
        finish_search(nullptr);
    }
    // (connected again, or for the first time: the room this phone hosts, if any, published again)
    if (cloud::connected() && g_published_generation != cloud::generation()) {
        g_published_generation = cloud::generation();
        for (const auto& [vip, o] : g_others) tell_fighters(vip);
        for (auto r = g_sessions.rbegin(); r != g_sessions.rend(); ++r)  // (the newest: IDs grow on each phone)
            if (!r->second.host_vip && r->second.count_at) {
                publish(r->second);
                break;
            }
    }
}

void set_in_online(bool on) { g_in_online.store(on, std::memory_order_relaxed); }
bool cloud_open() { return g_open.load(std::memory_order_relaxed); }
bool cloud_wanted() {
    cloud_tick();
    std::lock_guard lock(g_mutex);
    g_app_asks = true;
    const uint64_t now = now_ms();
    if (g_in_online.load(std::memory_order_relaxed) || g_search.on || !g_sessions.empty() || !g_others.empty())
        g_wanted_until = now + linger_ms();
    const bool open = now < g_wanted_until;
    if (open != g_open.exchange(open, std::memory_order_relaxed))
        log("cloud: %s", open ? "the player is in Online: connecting to CATONIX Online"
                              : "Online was left: the connection to CATONIX Online ends");
    return open;
}

bool enabled() {
    static const bool on = [] {
        const char* v = std::getenv("TTT2_ONLINE");
        return v && std::string_view(v) == "1";
    }();
    return on;
}

uint32_t principal_id() { return player().pid; }
std::string nex_password() { return player().password; }
// 10.79.x.y from the principal ID (x, y: 1-254), never the server's 10.79.0.1.
uint32_t local_address() {
    const uint32_t pid = player().pid;
    return 0x0A4F0000u | (1 + pid % 254) << 8 | (1 + (pid / 254) % 254);
}
namespace {
std::mutex g_name_lock;
std::string g_player_name;
}
void set_player_name(const std::string& name) {
    std::lock_guard lock(g_name_lock);
    g_player_name = name.substr(0, 16);
}
std::string player_name() {
    if (const char* v = std::getenv("TTT2_ONLINE_NAME"); v && *v) return std::string(v).substr(0, 16);
    std::lock_guard lock(g_name_lock);
    return g_player_name.empty() ? "PLAYER" : g_player_name;
}

void set_fighters(const std::string& text) {
    std::lock_guard lock(g_mutex);
    if (g_fighters == text) return;
    g_fighters = text;
    for (const auto& [vip, o] : g_others) tell_fighters(vip);
}
Opponent opponent() {
    std::lock_guard lock(g_mutex);
    if (g_others.size() != 1) return {};
    const auto& [vip, o] = *g_others.begin();
    return {vip, name_of(o.pid), o.fighters, o.meeting};
}

void log(const char* format, ...) {
    char text[1024];
    va_list args;
    va_start(args, format);
    std::vsnprintf(text, sizeof text, format, args);
    va_end(args);
    std::fprintf(stderr, "online: %s\n", text);
}

void handle(uint16_t port, uint32_t from_address, uint16_t from_port, std::span<const uint8_t> data,
            std::vector<Datagram>& replies) {
    std::lock_guard lock(g_mutex);
    std::vector<Packet> packets;
    std::string error;
    if (!decode(data, packets, error)) {
        // (CATONIX) The game's keep-alives (2 bytes, 0001) and its 16 zero bytes: told once each, not answered.
        static int short_ones = 0;
        if (data.size() <= 16 && short_ones++ >= 3) return;
        log("%s: %s (%zu bytes) %s", port == kAuthPort ? "auth" : "secure", error.c_str(), data.size(),
            hex(data, 64).c_str());
        return;
    }
    for (const Packet& p : packets)
        if ((p.type == kSyn || p.type == kConnect) && !(p.flags & kFlagAck)) handshake_hex("got", p.type, data);
    for (Packet& p : packets) handle_packet(port, from_address, from_port, p, replies);
}

} // namespace cafe::online
