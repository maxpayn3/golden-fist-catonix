// (CATONIX) See direct.h.

#include "os/direct.h"

#if defined(__linux__)

#include <arpa/inet.h>
#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstring>
#include <deque>
#include <map>
#include <memory>
#include <mutex>
#include <random>
#include <thread>

namespace cafe::online::direct {
namespace {

using Clock = std::chrono::steady_clock;
using Ms = std::chrono::milliseconds;

constexpr uint8_t kVersion = 1;
// control messages (over the relay), after "T2" and the version
enum : uint8_t { kHello = 1, kProbe = 2, kProbeAnswer = 3, kData = 4, kRelayPing = 5, kRelayPong = 6 };
// link packets, after the receiver's token
enum : uint8_t { kPing = 1, kPong = 2, kLinkData = 3 };

constexpr size_t kMaxPacket = 1200;
constexpr size_t kMaxCandidates = 10;
constexpr size_t kMaxData = 1380;           // with its number still within the 1400 bytes the server passes on
constexpr int kRepeats = 3;                 // earlier datagrams a packet also carries
constexpr Ms kRepeatAge{250};
constexpr Ms kKeep{700};                    // datagrams kept for the relay, should the link turn out to be gone
constexpr size_t kKeepMost = 128;
constexpr Ms kHelloEvery{1000};
constexpr int kHelloTries = 12;             // an older version never answers
constexpr Ms kPunchEvery{40};
constexpr Ms kPunchFor{4000};
constexpr Ms kSlowPunch{500};
constexpr Ms kKeepAlive{100};
constexpr Ms kQuiet{250};                   // no answer on the link this long: the relay carries copies too
constexpr Ms kDead{3000};                   // this long: the relay alone, and the link is made anew
constexpr Ms kIdle{30000};                  // no datagrams of the game's: the link rests
constexpr Ms kRelayEvery{2000};
constexpr Ms kStunAge{20000};
constexpr uint32_t kWindow = 512;

struct Addr {
    sockaddr_storage s{};
    socklen_t len = 0;
    bool v6() const { return s.ss_family == AF_INET6; }
    bool operator==(const Addr& o) const {
        if (s.ss_family != o.s.ss_family) return false;
        if (v6()) {
            auto &a = reinterpret_cast<const sockaddr_in6&>(s), &b = reinterpret_cast<const sockaddr_in6&>(o.s);
            return a.sin6_port == b.sin6_port && !std::memcmp(&a.sin6_addr, &b.sin6_addr, 16);
        }
        auto &a = reinterpret_cast<const sockaddr_in&>(s), &b = reinterpret_cast<const sockaddr_in&>(o.s);
        return a.sin_port == b.sin_port && a.sin_addr.s_addr == b.sin_addr.s_addr;
    }
};

Addr V4(uint32_t ip, uint16_t port) {
    Addr a;
    auto& s = reinterpret_cast<sockaddr_in&>(a.s);
    s.sin_family = AF_INET;
    s.sin_addr.s_addr = ip;
    s.sin_port = port;
    a.len = sizeof(sockaddr_in);
    return a;
}
Addr V6(const uint8_t* ip, uint16_t port) {
    Addr a;
    auto& s = reinterpret_cast<sockaddr_in6&>(a.s);
    s.sin6_family = AF_INET6;
    std::memcpy(&s.sin6_addr, ip, 16);
    s.sin6_port = port;
    a.len = sizeof(sockaddr_in6);
    return a;
}

bool PrivateV4(uint32_t ip) {
    uint32_t h = ntohl(ip);
    return (h >> 24) == 10 || (h >> 20) == 0xAC1 || (h >> 16) == 0xC0A8 || (h >> 16) == 0xA9FE;
}

// For the log, which players send around: the address' kind alone, no part of the address. (Carrier network: 100.64/10,
// a mobile network's own addresses behind its NAT, where a direct link is hardest.)
std::string Name(const Addr& a) {
    if (a.v6()) return "IPv6";
    const uint32_t ip = reinterpret_cast<const sockaddr_in&>(a.s).sin_addr.s_addr;
    return PrivateV4(ip) ? "IPv4 same network" : (ntohl(ip) >> 22) == (0x64400000u >> 22) ? "IPv4 carrier network" : "IPv4";
}

struct Writer {
    std::vector<uint8_t> b;
    void U8(uint8_t v) { b.push_back(v); }
    void U16(uint16_t v) { U8(uint8_t(v >> 8)), U8(uint8_t(v)); }
    void U32(uint32_t v) { U16(uint16_t(v >> 16)), U16(uint16_t(v)); }
    void U64(uint64_t v) { U32(uint32_t(v >> 32)), U32(uint32_t(v)); }
    void Bytes(const void* p, size_t n) {
        auto* q = static_cast<const uint8_t*>(p);
        b.insert(b.end(), q, q + n);
    }
};
struct Reader {
    const uint8_t* p;
    size_t n;
    bool ok = true;
    const uint8_t* Bytes(size_t k) {
        if (k > n) ok = false, n = 0;
        if (!ok) return nullptr;
        const uint8_t* q = p;
        p += k, n -= k;
        return q;
    }
    uint8_t U8() { auto* q = Bytes(1); return q ? *q : 0; }
    uint16_t U16() { auto* q = Bytes(2); return q ? uint16_t(q[0] << 8 | q[1]) : 0; }
    uint32_t U32() { uint32_t h = U16(); return h << 16 | U16(); }
    uint64_t U64() { uint64_t h = U32(); return h << 32 | U32(); }
};

struct Datagram {
    uint32_t seq = 0;
    uint16_t dst_port = 0, src_port = 0;
    std::vector<uint8_t> data;
    Clock::time_point at;
};

// a way to the peer: what it offered, or where a packet of its came from
struct Way {
    Addr addr;
    Clock::time_point heard{};  // a pong or data
    Clock::time_point pinged{};
    int rtt = -1;               // ms, smoothed
    bool offered = false;
};

struct Peer {
    uint32_t vip = 0;
    bool modern = false;
    int hellos = 0;
    Clock::time_point hello{};     // last sent
    uint64_t token = 0;            // ours: what its packets to us begin with
    uint64_t their_token = 0;
    uint64_t their_run = 0;
    std::vector<Way> ways;
    int way = -1;                  // the one in use
    Clock::time_point punch{};     // since when addresses are tried
    Clock::time_point used{};      // the game's last datagram either way
    // sending
    uint32_t seq = 0;
    std::deque<Datagram> recent;
    uint32_t relayed = 0;          // the last number the relay carried
    // receiving
    uint32_t top = 0;              // highest number that came
    std::array<uint64_t, kWindow / 64> seen{};
    Clock::time_point got{};
    Clock::time_point relay_ping{};
    int relay_rtt = -1;
    bool was_direct = false;
    Stats stats;
};

struct State {
    std::mutex lock;
    Host host;
    Config config;
    bool running = false;
    std::thread thread;
    int v4 = -1, v6 = -1, wake[2] = {-1, -1};
    uint64_t run = 0;
    std::map<uint32_t, Peer> peers;
    // our addresses
    std::vector<Addr> local;
    std::vector<Addr> mapped;
    std::vector<Addr> stun;
    std::map<std::array<uint8_t, 12>, Clock::time_point> stun_asked;
    Clock::time_point stun_at{};
    bool refresh = true;
    // probes
    std::condition_variable probed;
    uint32_t probe_id = 0;
    std::map<uint32_t, int> answers;
    Clock::time_point probe_at{};
};
State& g = *new State;  // never destroyed: its thread and the game's use it until the process ends

uint64_t Random64() {
    static std::mt19937_64 rng(std::random_device{}() * 0x9E3779B97F4A7C15ull ^
                               uint64_t(Clock::now().time_since_epoch().count()));
    return rng();
}

int MsSince(Clock::time_point t, Clock::time_point now) {
    return int(std::chrono::duration_cast<Ms>(now - t).count());
}
uint64_t Micros(Clock::time_point t) {
    return uint64_t(std::chrono::duration_cast<std::chrono::microseconds>(t.time_since_epoch()).count());
}

Writer Control(uint8_t kind) {
    Writer w;
    w.Bytes("T2", 2);
    w.U8(kVersion);
    w.U8(kind);
    return w;
}

// What waits to leave while the lock is held: the host's callbacks run without it
struct Out {
    struct Relay { uint32_t vip; std::vector<uint8_t> data; };
    struct Deliver { uint32_t vip; Datagram d; };
    std::vector<Relay> relay;
    std::vector<Deliver> deliver;
    std::vector<std::string> log;
    void Run() {
        for (auto& s : log) g.host.log(s);
        for (auto& r : relay) g.host.relay(r.vip, r.data);
        for (auto& d : deliver) {
            g.host.deliver(d.vip, d.d.src_port, d.d.dst_port, d.d.data.data(), d.d.data.size());
        }
    }
};

void Raw(const Addr& to, const std::vector<uint8_t>& b) {
    int s = to.v6() ? g.v6 : g.v4;
    if (s >= 0) ::sendto(s, b.data(), b.size(), MSG_DONTWAIT | MSG_NOSIGNAL, reinterpret_cast<const sockaddr*>(&to.s), to.len);
}

Writer Link(const Peer& p, uint8_t kind) {
    Writer w;
    w.U64(p.their_token);
    w.U8(kind);
    return w;
}

Peer& Get(uint32_t vip) {
    Peer& p = g.peers[vip];
    if (!p.vip) {
        p.vip = vip;
        p.token = Random64();
    }
    return p;
}

// Our addresses

int OpenSocket(int family) {
    int s = ::socket(family, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (s < 0) return -1;
    if (family == AF_INET6) {
        int on = 1;
        ::setsockopt(s, IPPROTO_IPV6, IPV6_V6ONLY, &on, sizeof(on));
        // DSCP EF: Wi-Fi sends it as voice
        int tos = 0xB8;
        ::setsockopt(s, IPPROTO_IPV6, IPV6_TCLASS, &tos, sizeof(tos));
        sockaddr_in6 a{};
        a.sin6_family = AF_INET6;
        if (::bind(s, reinterpret_cast<sockaddr*>(&a), sizeof(a)) != 0) return ::close(s), -1;
    } else {
        int tos = 0xB8;
        ::setsockopt(s, IPPROTO_IP, IP_TOS, &tos, sizeof(tos));
        sockaddr_in a{};
        a.sin_family = AF_INET;
        if (::bind(s, reinterpret_cast<sockaddr*>(&a), sizeof(a)) != 0) return ::close(s), -1;
    }
    return s;
}

uint16_t PortOf(int s) {
    sockaddr_storage a{};
    socklen_t n = sizeof(a);
    if (s < 0 || ::getsockname(s, reinterpret_cast<sockaddr*>(&a), &n) != 0) return 0;
    return a.ss_family == AF_INET6 ? reinterpret_cast<sockaddr_in6&>(a).sin6_port : reinterpret_cast<sockaddr_in&>(a).sin_port;
}

// the address packets to the internet leave from, with our socket's port; nothing is sent
void LocalAddress(int family, std::vector<Addr>& out) {
    int bound = family == AF_INET6 ? g.v6 : g.v4;
    uint16_t port = PortOf(bound);
    if (!port) return;
    int s = ::socket(family, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (s < 0) return;
    sockaddr_storage me{};
    socklen_t n = sizeof(me);
    Addr to;
    if (family == AF_INET6) {
        const uint8_t dns[16] = {0x20, 0x01, 0x48, 0x60, 0x48, 0x60, 0, 0, 0, 0, 0, 0, 0, 0, 0x88, 0x88};
        to = V6(dns, htons(53));
    } else {
        to = V4(htonl(0x08080808), htons(53));
    }
    if (::connect(s, reinterpret_cast<sockaddr*>(&to.s), to.len) == 0 &&
        ::getsockname(s, reinterpret_cast<sockaddr*>(&me), &n) == 0) {
        if (family == AF_INET6) {
            auto& a = reinterpret_cast<sockaddr_in6&>(me);
            if ((a.sin6_addr.s6_addr[0] & 0xE0) == 0x20) out.push_back(V6(a.sin6_addr.s6_addr, port));
        } else {
            uint32_t ip = reinterpret_cast<sockaddr_in&>(me).sin_addr.s_addr;
            // 192.0.0.x is a phone's own IPv4 over IPv6 (464XLAT), nobody else's
            if (ip && (ntohl(ip) >> 24) != 127 && (ntohl(ip) >> 8) != 0xC00000) out.push_back(V4(ip, port));
        }
    }
    ::close(s);
}

void AskStun() {
    for (const Addr& to : g.stun) {
        std::array<uint8_t, 12> id;
        uint64_t a = Random64(), b = Random64();
        std::memcpy(id.data(), &a, 8);
        std::memcpy(id.data() + 8, &b, 4);
        Writer w;
        w.U16(0x0001);
        w.U16(0);
        w.U32(0x2112A442);
        w.Bytes(id.data(), 12);
        g.stun_asked[id] = Clock::now();
        Raw(to, w.b);
    }
}

// the address a STUN server saw us at; true when b is such an answer
bool StunAnswer(const uint8_t* b, size_t n, bool& changed) {
    if (n < 20 || b[0] != 0x01 || b[1] != 0x01 || b[4] != 0x21 || b[5] != 0x12 || b[6] != 0xA4 || b[7] != 0x42) return false;
    std::array<uint8_t, 12> id;
    std::memcpy(id.data(), b + 8, 12);
    if (!g.stun_asked.erase(id)) return true;
    for (size_t at = 20; at + 4 <= n;) {
        uint16_t type = uint16_t(b[at] << 8 | b[at + 1]), len = uint16_t(b[at + 2] << 8 | b[at + 3]);
        const uint8_t* v = b + at + 4;
        if (at + 4 + len > n) break;
        if (type == 0x0020 && len >= 8) {
            uint16_t port = htons(uint16_t((v[2] << 8 | v[3]) ^ 0x2112));
            Addr a;
            if (v[1] == 1) {
                uint8_t ip[4];
                for (int i = 0; i < 4; i++) ip[i] = v[4 + i] ^ b[4 + i];
                uint32_t x;
                std::memcpy(&x, ip, 4);
                a = V4(x, port);
            } else if (v[1] == 2 && len >= 20) {
                uint8_t ip[16];
                for (int i = 0; i < 16; i++) ip[i] = v[4 + i] ^ b[4 + i];
                a = V6(ip, port);
            }
            if (a.len && std::find(g.mapped.begin(), g.mapped.end(), a) == g.mapped.end()) {
                g.mapped.push_back(a);
                if (g.mapped.size() > 6) g.mapped.erase(g.mapped.begin());
                changed = true;
            }
        }
        at += 4 + ((len + 3) & ~3);
    }
    return true;
}

// names to addresses, on a thread of its own: a lookup may take seconds
void ResolveStun() {
    std::vector<std::string> names;
    {
        std::lock_guard lock(g.lock);
        names = g.config.stun;
    }
    std::vector<Addr> found;
    for (const std::string& name : names) {
        size_t colon = name.rfind(':');
        if (colon == std::string::npos) continue;
        std::string host = name.substr(0, colon), port = name.substr(colon + 1);
        addrinfo hints{};
        hints.ai_socktype = SOCK_DGRAM;
        addrinfo* res = nullptr;
        if (::getaddrinfo(host.c_str(), port.c_str(), &hints, &res) != 0) continue;
        bool have4 = false, have6 = false;
        for (addrinfo* r = res; r; r = r->ai_next) {
            bool& have = r->ai_family == AF_INET6 ? have6 : have4;
            if (have || (r->ai_family != AF_INET && r->ai_family != AF_INET6)) continue;
            have = true;
            Addr a;
            std::memcpy(&a.s, r->ai_addr, r->ai_addrlen);
            a.len = socklen_t(r->ai_addrlen);
            found.push_back(a);
        }
        ::freeaddrinfo(res);
    }
    std::lock_guard lock(g.lock);
    if (!g.running) return;
    if (!found.empty()) g.stun = found;
    AskStun();
    g.stun_at = Clock::now();
}

// Hello: our token and where we can be reached

void SendHello(Peer& p, Out& out, Clock::time_point now) {
    Writer w = Control(kHello);
    w.U64(g.run);
    w.U64(p.token);
    std::vector<Addr> all;
    if (g.config.direct) {
        for (const auto& list : {g.local, g.mapped}) {
            for (const Addr& a : list) {
                if (std::find(all.begin(), all.end(), a) == all.end() && all.size() < kMaxCandidates) all.push_back(a);
            }
        }
    }
    w.U8(uint8_t(all.size()));
    for (const Addr& a : all) {
        if (a.v6()) {
            auto& s = reinterpret_cast<const sockaddr_in6&>(a.s);
            w.U8(6);
            w.Bytes(&s.sin6_addr, 16);
            w.Bytes(&s.sin6_port, 2);
        } else {
            auto& s = reinterpret_cast<const sockaddr_in&>(a.s);
            w.U8(4);
            w.Bytes(&s.sin_addr, 4);
            w.Bytes(&s.sin_port, 2);
        }
    }
    p.hello = now;
    p.hellos++;
    out.relay.push_back({p.vip, w.b});
}

Way* AddWay(Peer& p, const Addr& a, bool offered) {
    for (Way& w : p.ways) {
        if (w.addr == a) {
            w.offered |= offered;
            return &w;
        }
    }
    Way w;
    w.addr = a;
    w.offered = offered;
    if (p.ways.size() < 2 * kMaxCandidates) {
        p.ways.push_back(w);
        return &p.ways.back();
    }
    // full, after changes of network: in place of the one not heard for longest
    int old = -1;
    for (int i = 0; i < int(p.ways.size()); i++) {
        if (i != p.way && (old < 0 || p.ways[size_t(i)].heard < p.ways[size_t(old)].heard)) old = i;
    }
    p.ways[size_t(old)] = w;
    return &p.ways[size_t(old)];
}

void OnHello(Peer& p, Reader& r, Out& out, Clock::time_point now) {
    uint64_t run = r.U64(), token = r.U64();
    uint8_t n = r.U8();
    std::vector<Addr> offers;
    for (uint8_t i = 0; i < n && r.ok && i < kMaxCandidates; i++) {
        uint8_t kind = r.U8();
        const uint8_t* ip = r.Bytes(kind == 6 ? 16 : 4);
        const uint8_t* port = r.Bytes(2);
        if (!ip || !port || (kind != 4 && kind != 6)) return;
        uint16_t po;
        std::memcpy(&po, port, 2);
        if (!po) continue;
        if (kind == 6) {
            offers.push_back(V6(ip, po));
        } else {
            uint32_t a;
            std::memcpy(&a, ip, 4);
            offers.push_back(V4(a, po));
        }
    }
    if (!r.ok) return;
    if (p.modern && run != p.their_run) {  // its app started again: its numbers start over
        Peer fresh;
        fresh.vip = p.vip;
        fresh.token = p.token;
        fresh.seq = p.seq;
        fresh.used = p.used;
        fresh.stats = p.stats;
        p = std::move(fresh);
    }
    bool first = !p.modern;
    bool again = p.their_token != token;
    p.modern = true;
    p.stats.modern = true;
    p.their_run = run;
    p.their_token = token;
    bool added = false;
    if (g.config.direct) {
        for (const Addr& a : offers) {
            if (a.v6() ? g.v6 < 0 : g.v4 < 0) continue;
            size_t before = p.ways.size();
            AddWay(p, a, true);
            added |= p.ways.size() != before;
        }
    }
    if (added || again) p.punch = now;
    if (first) {
        std::string s;
        for (const Addr& a : offers) s += (s.empty() ? "" : ", ") + Name(a);
        out.log.push_back("the other phone can link directly, offers " + (s.empty() ? "no address" : s));
    }
    // ours may have gone out before it could take it
    if (first || again) SendHello(p, out, now);
}

// Datagrams

bool Fresh(Peer& p, uint32_t seq) {
    auto bit = [&](uint32_t s) -> uint64_t& { return p.seen[s % kWindow / 64]; };
    auto mask = [](uint32_t s) { return 1ull << (s % 64); };
    if (p.top && int32_t(seq - p.top) <= -int32_t(kWindow)) return false;
    if (!p.top || int32_t(seq - p.top) > 0) {
        if (!p.top || seq - p.top >= kWindow) {
            if (p.top) p.stats.missing += seq - p.top - 1;
            p.seen.fill(0);
        } else {
            for (uint32_t s = p.top + 1; s != seq; s++) bit(s) &= ~mask(s), p.stats.missing++;
        }
        p.top = seq;
        bit(seq) |= mask(seq);
        return true;
    }
    if (bit(seq) & mask(seq)) return false;
    bit(seq) |= mask(seq);
    if (p.stats.missing) p.stats.missing--;
    return true;
}

// several numbered datagrams, the oldest first; the last is what the packet was sent for
void WriteData(Writer& w, const std::vector<const Datagram*>& list) {
    w.U8(uint8_t(list.size()));
    for (const Datagram* d : list) {
        w.U32(d->seq);
        w.Bytes(&d->dst_port, 2);
        w.Bytes(&d->src_port, 2);
        w.U16(uint16_t(d->data.size()));
        w.Bytes(d->data.data(), d->data.size());
    }
}

void OnData(Peer& p, Reader& r, Out& out, Clock::time_point now) {
    uint8_t n = r.U8();
    bool any = false;
    for (uint8_t i = 0; i < n; i++) {
        Datagram d;
        d.seq = r.U32();
        if (auto* q = r.Bytes(2)) std::memcpy(&d.dst_port, q, 2);
        if (auto* q = r.Bytes(2)) std::memcpy(&d.src_port, q, 2);
        uint16_t len = r.U16();
        const uint8_t* b = r.Bytes(len);
        if (!r.ok || !d.seq) return;
        if (!Fresh(p, d.seq)) {
            if (i + 1 == n) p.stats.doubles++;
            continue;
        }
        if (i + 1 < n) p.stats.recovered++;
        d.data.assign(b, b + len);
        out.deliver.push_back({p.vip, std::move(d)});
        p.stats.received++;
        any = true;
    }
    if (any) {
        if (p.got.time_since_epoch().count()) p.stats.longest_gap = std::max(p.stats.longest_gap, MsSince(p.got, now));
        p.got = p.used = now;
    }
}

bool Alive(const Way& w, Clock::time_point now, Ms within) {
    return w.heard.time_since_epoch().count() && now - w.heard < within;
}

// the way with the shortest round trip that answered lately; a change needs a clear gain
void Choose(Peer& p, Out& out, Clock::time_point now) {
    int best = -1;
    for (int i = 0; i < int(p.ways.size()); i++) {
        const Way& w = p.ways[size_t(i)];
        // the ways not in use are asked less often (Tick)
        if (!Alive(w, now, i == p.way ? kQuiet : kSlowPunch * 2) || w.rtt < 0) continue;
        if (best < 0 || w.rtt < p.ways[size_t(best)].rtt) best = i;
    }
    bool current = p.way >= 0 && Alive(p.ways[size_t(p.way)], now, kQuiet);
    if (best >= 0 && (!current || p.ways[size_t(best)].rtt + 8 < p.ways[size_t(p.way)].rtt)) p.way = best;
    if (p.way >= 0 && !Alive(p.ways[size_t(p.way)], now, kDead)) {
        p.way = -1;
        p.punch = now;  // tried again from the start
        p.hellos = 0;
    }
    bool direct = p.way >= 0;
    if (direct != p.was_direct) {
        p.was_direct = direct;
        if (direct) {
            const Way& w = p.ways[size_t(p.way)];
            p.stats.path = Name(w.addr);
            out.log.push_back("direct link to the other phone: " + p.stats.path + ", " + std::to_string(w.rtt) + " ms");
        } else {
            p.stats.path.clear();
            out.log.push_back("the direct link went quiet, back to the server");
        }
    } else if (direct) {
        p.stats.path = Name(p.ways[size_t(p.way)].addr);
    }
    p.stats.direct = direct;
    p.stats.rtt = direct ? p.ways[size_t(p.way)].rtt : -1;
}

void OnPacket(const Addr& from, const uint8_t* b, size_t n, Out& out, Clock::time_point now) {
    Reader r{b, n};
    uint64_t token = r.U64();
    uint8_t kind = r.U8();
    if (!r.ok) return;
    Peer* p = nullptr;
    for (auto& [vip, x] : g.peers) {
        if (x.token == token && x.modern) p = &x;
    }
    if (!p || !g.config.direct) return;  // not from a phone the relay introduced
    Way* w = AddWay(*p, from, false);
    if (!w) return;
    if (kind == kPing) {
        uint64_t stamp = r.U64();
        if (!r.ok) return;
        Writer o = Link(*p, kPong);
        o.U64(stamp);
        Raw(from, o.b);
        // its packets reach us from here: ours are tried back at once
        if (!Alive(*w, now, kQuiet) && now - w->pinged > kPunchEvery) {
            Writer q = Link(*p, kPing);
            q.U64(Micros(now));
            w->pinged = now;
            Raw(from, q.b);
        }
    } else if (kind == kPong) {
        uint64_t stamp = r.U64();
        uint64_t mine = Micros(now);
        if (!r.ok || stamp > mine || mine - stamp > 5'000'000) return;
        int rtt = int((mine - stamp + 500) / 1000);
        w->rtt = w->rtt < 0 ? rtt : (w->rtt * 7 + rtt + 4) / 8;
        w->heard = now;
        Choose(*p, out, now);
    } else if (kind == kLinkData) {
        OnData(*p, r, out, now);  // no sign that ours arrive: only an answered ping is
    }
}

void Tick(Out& out, Clock::time_point now) {
    if (g.refresh) {
        g.refresh = false;
        std::vector<Addr> local;
        LocalAddress(AF_INET, local);
        LocalAddress(AF_INET6, local);
        bool same = local == g.local;
        g.local = local;
        if (!same) g.mapped.clear();
        AskStun();
        g.stun_at = now;
        for (auto& [vip, p] : g.peers) {
            if (!p.modern) continue;
            p.hellos = 0;
            p.hello = {};
            p.punch = now;
        }
    }
    bool active = false;
    for (auto& [vip, p] : g.peers) {
        const bool busy = p.used.time_since_epoch().count() && now - p.used < kIdle;
        active |= busy;
        if (!busy) continue;
        if (!p.modern) {
            if (p.hellos < kHelloTries && now - p.hello > kHelloEvery) SendHello(p, out, now);
            continue;
        }
        if (p.way < 0 && p.hellos < kHelloTries && now - p.hello > kHelloEvery * 2) SendHello(p, out, now);
        if (now - p.relay_ping > kRelayEvery) {
            p.relay_ping = now;
            Writer w = Control(kRelayPing);
            w.U64(Micros(now));
            out.relay.push_back({vip, w.b});
        }
        if (!g.config.direct) continue;
        const Ms every = p.way < 0 && now - p.punch < kPunchFor ? kPunchEvery : kSlowPunch;
        for (size_t i = 0; i < p.ways.size(); i++) {
            Way& w = p.ways[i];
            Ms gap = int(i) == p.way ? kKeepAlive : (p.way >= 0 && Alive(w, now, kDead) ? kSlowPunch : every);
            if (now - w.pinged < gap) continue;
            w.pinged = now;
            Writer q = Link(p, kPing);
            q.U64(Micros(now));
            Raw(w.addr, q.b);
        }
        Choose(p, out, now);
    }
    // the router keeps our port open, and a new address is noticed, while someone plays
    if (active && now - g.stun_at > kStunAge) {
        g.stun_at = now;
        std::vector<Addr> local;
        LocalAddress(AF_INET, local);
        LocalAddress(AF_INET6, local);
        if (!(local == g.local)) g.refresh = true;
        else AskStun();
    }
    for (auto it = g.stun_asked.begin(); it != g.stun_asked.end();) {
        if (now - it->second > Ms(10000)) it = g.stun_asked.erase(it);
        else ++it;
    }
}

void Loop() {
    std::vector<uint8_t> buf(2048);
    for (;;) {
        pollfd f[3] = {{g.v4, POLLIN, 0}, {g.v6, POLLIN, 0}, {g.wake[0], POLLIN, 0}};
        bool active;
        {
            std::lock_guard lock(g.lock);
            if (!g.running) return;
            const auto now = Clock::now();
            active = std::any_of(g.peers.begin(), g.peers.end(), [&](const auto& x) {
                return x.second.used.time_since_epoch().count() && now - x.second.used < kIdle;
            });
        }
        ::poll(f, 3, active ? 10 : 250);
        if (f[2].revents & POLLIN) {
            while (::read(g.wake[0], buf.data(), buf.size()) > 0) {}
        }
        Out out;
        {
            std::lock_guard lock(g.lock);
            if (!g.running) return;
            const auto now = Clock::now();
            for (int s : {g.v4, g.v6}) {
                for (int k = 0; s >= 0 && k < 64; k++) {
                    Addr from;
                    from.len = sizeof(from.s);
                    ssize_t n = ::recvfrom(s, buf.data(), buf.size(), MSG_DONTWAIT, reinterpret_cast<sockaddr*>(&from.s), &from.len);
                    if (n < 0) break;
                    bool changed = false;
                    if (StunAnswer(buf.data(), size_t(n), changed)) {
                        // a new address of ours: offered to who plays with us
                        for (auto& [vip, p] : g.peers) {
                            if (changed && p.used.time_since_epoch().count() && now - p.used < kIdle && p.way < 0) {
                                SendHello(p, out, now);
                            }
                        }
                        continue;
                    }
                    OnPacket(from, buf.data(), size_t(n), out, now);
                }
            }
            Tick(out, now);
        }
        out.Run();
    }
}

void Wake() {
    if (g.wake[1] >= 0) {
        ssize_t r = ::write(g.wake[1], "x", 1);
        (void)r;
    }
}

}  // namespace

void Start(const Host& host, const Config& config) {
    std::lock_guard lock(g.lock);
    if (g.running) return;
    g.host = host;
    g.config = config;
    g.run = Random64();
    if (config.direct) {
        g.v4 = OpenSocket(AF_INET);
        g.v6 = OpenSocket(AF_INET6);
    }
    if (::pipe2(g.wake, O_NONBLOCK | O_CLOEXEC) != 0) g.wake[0] = g.wake[1] = -1;
    g.running = true;
    g.refresh = true;
    g.thread = std::thread(Loop);
    if (config.direct) std::thread(ResolveStun).detach();
}

void Stop() {
    {
        std::lock_guard lock(g.lock);
        if (!g.running) return;
        g.running = false;
    }
    Wake();
    g.thread.join();
    std::lock_guard lock(g.lock);
    for (int* s : {&g.v4, &g.v6, &g.wake[0], &g.wake[1]}) {
        if (*s >= 0) ::close(*s);
        *s = -1;
    }
    g.peers.clear();
}

void Meet(uint32_t vip) {
    {
        std::lock_guard lock(g.lock);
        if (!g.running) return;
        Peer& p = Get(vip);
        p.used = p.punch = Clock::now();
        p.hellos = 0;
    }
    Wake();
}

bool Send(uint32_t vip, uint16_t dst_port, uint16_t src_port, const uint8_t* data, size_t len) {
    Out out;
    bool taken = false;
    bool wake = false;
    if (len > kMaxData) return false;
    {
        std::lock_guard lock(g.lock);
        if (!g.running) return false;
        const auto now = Clock::now();
        Peer& p = Get(vip);
        wake = !p.used.time_since_epoch().count() || now - p.used >= kIdle;
        if (wake) p.hellos = 0, p.punch = now;
        p.used = now;
        p.stats.sent++;
        if (p.modern) {
            taken = true;
            Datagram d;
            d.seq = ++p.seq;
            d.dst_port = dst_port;
            d.src_port = src_port;
            d.data.assign(data, data + len);
            d.at = now;
            p.recent.push_back(std::move(d));
            while (p.recent.size() > kKeepMost || now - p.recent.front().at > kKeep) p.recent.pop_front();
            const bool linked = p.way >= 0;
            const bool sure = linked && Alive(p.ways[size_t(p.way)], now, kQuiet);
            if (linked) {
                std::vector<const Datagram*> list;
                size_t size = 16;
                for (auto it = p.recent.rbegin(); it != p.recent.rend(); ++it) {
                    size += it->data.size() + 10;
                    bool enough = list.size() > size_t(kRepeats) || size > kMaxPacket || now - it->at > kRepeatAge;
                    if (!list.empty() && enough) break;
                    list.insert(list.begin(), &*it);
                }
                Writer w = Link(p, kLinkData);
                WriteData(w, list);
                Raw(p.ways[size_t(p.way)].addr, w.b);
            }
            if (!sure) {
                // with what the link alone carried just before, which may not have arrived
                std::vector<const Datagram*> list;
                size_t size = 16;
                auto flush = [&] {
                    if (list.empty()) return;
                    Writer w = Control(kData);
                    WriteData(w, list);
                    out.relay.push_back({vip, w.b});
                    list.clear();
                    size = 16;
                };
                for (const Datagram& x : p.recent) {
                    if (x.seq <= p.relayed) continue;
                    if (size + x.data.size() + 10 > kMaxPacket || list.size() == 255) flush();
                    size += x.data.size() + 10;
                    list.push_back(&x);
                }
                flush();
                p.relayed = p.seq;
            } else {
                // a while on the link: older ones have arrived
                p.relayed = std::max(p.relayed, p.recent.front().seq - 1);
            }
        }
    }
    out.Run();
    if (wake) Wake();
    return taken;
}

void OnControl(uint32_t vip, const uint8_t* data, size_t len) {
    if (len < 4 || std::memcmp(data, "T2", 2) != 0 || data[2] != kVersion) return;
    Out out;
    {
        std::lock_guard lock(g.lock);
        if (!g.running) return;
        const auto now = Clock::now();
        Reader r{data + 4, len - 4};
        switch (data[3]) {
            case kHello: {
                // our addresses go to who plays with us or joins us, no one else
                auto known = g.peers.find(vip);
                bool playing = known != g.peers.end() && known->second.used.time_since_epoch().count() &&
                               now - known->second.used < kIdle;
                if (!playing && !(g.host.hosting && g.host.hosting())) break;
                Peer& p = Get(vip);
                OnHello(p, r, out, now);
                if (!p.used.time_since_epoch().count() || now - p.used >= kIdle) p.used = now;  // it is about to play
                break;
            }
            case kData: OnData(Get(vip), r, out, now); break;
            case kRelayPing: {
                Writer w = Control(kRelayPong);
                w.U64(r.U64());
                if (r.ok) out.relay.push_back({vip, w.b});
                break;
            }
            case kRelayPong: {
                uint64_t stamp = r.U64(), mine = Micros(now);
                if (r.ok && stamp <= mine && mine - stamp < 30'000'000) {
                    Peer& p = Get(vip);
                    p.relay_rtt = p.stats.relay_rtt = int((mine - stamp) / 1000);
                }
                break;
            }
            case kProbe: {
                uint32_t id = r.U32();
                if (!r.ok) break;
                Writer w = Control(kProbeAnswer);
                w.U32(id);
                w.U8(g.host.hosting && g.host.hosting() ? 1 : 0);
                out.relay.push_back({vip, w.b});
                break;
            }
            case kProbeAnswer: {
                uint32_t id = r.U32();
                uint8_t hosts = r.U8();
                if (r.ok && id == g.probe_id) {
                    g.answers[vip] = hosts ? MsSince(g.probe_at, now) : -2;
                    g.probed.notify_all();
                }
                break;
            }
            default: break;
        }
    }
    out.Run();
}

void Refresh() {
    {
        std::lock_guard lock(g.lock);
        g.refresh = true;
    }
    Wake();
}

std::vector<int> Probe(const std::vector<uint32_t>& vips, int wait_ms) {
    std::vector<int> out(vips.size(), -1);
    if (vips.empty()) return out;
    std::vector<uint8_t> ask;
    {
        std::lock_guard lock(g.lock);
        if (!g.running) return out;
        g.probe_id = uint32_t(Random64());
        g.answers.clear();
        g.probe_at = Clock::now();
        Writer w = Control(kProbe);
        w.U32(g.probe_id);
        ask = w.b;
    }
    for (uint32_t v : vips) g.host.relay(v, ask);
    std::unique_lock lock(g.lock);
    const auto end = g.probe_at + Ms(wait_ms);
    // the slower ones get as long again as the first took, 150 ms at least
    auto until = end;
    while (Clock::now() < until && g.answers.size() < vips.size()) {
        g.probed.wait_until(lock, until);
        if (!g.answers.empty()) {
            int first = 1 << 30;
            for (auto& [v, ms] : g.answers) first = std::min(first, ms < 0 ? 0 : ms);
            until = std::min(end, g.probe_at + Ms(first * 2 + 150));
        }
    }
    for (size_t i = 0; i < vips.size(); i++) {
        auto it = g.answers.find(vips[i]);
        if (it != g.answers.end()) out[i] = it->second;
    }
    return out;
}

Stats Of(uint32_t vip) {
    std::lock_guard lock(g.lock);
    auto it = g.peers.find(vip);
    if (it == g.peers.end()) return {};
    Stats s = it->second.stats;
    it->second.stats.longest_gap = 0;
    return s;
}

}  // namespace cafe::online::direct

#endif  // __linux__
