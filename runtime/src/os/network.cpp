// nsysnet (sockets, SSL) and nlibcurl for an offline console: the libraries
// initialise, but no socket can be created, no name resolves, and every curl
// transfer finishes at once with "could not resolve host". Byte-order and
// address-formatting helpers work normally.
//
// (CATONIX) With TTT2_ONLINE=1 (the launcher's Online switch), UDP sockets work on a virtual network inside the
// app: datagrams to the online server's address (nex_server.h) reach it in the sending thread, datagrams to this
// phone's own address reach its sockets, and the rest are logged (stage 1: the relay to other phones comes next).
// TCP stays refused.

#include "kernel.h"
#include "os/nex_server.h"

#include "cafe/export.h"
#include "cafe/sysmem.h"

#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstring>
#include <algorithm>
#include <deque>
#include <map>
#include <mutex>
#include <string>
#include <vector>

namespace cafe::os {
namespace {

constexpr int32_t kSocketNotConnected = 0x0009;
constexpr int32_t kWouldBlock = 0x0006;
constexpr int32_t kInvalid = 0x000B;
constexpr int32_t kNoSupport = 0x0021;
thread_local int32_t t_socket_error = 0;

// ------------------------------------------------------------------ nsysnet
int32_t socket_lib_init() { return 0; }
int32_t socket_lib_finish() { return 0; }
int32_t socketlasterr() { return t_socket_error; }

int32_t fail_socket() {
    t_socket_error = kSocketNotConnected;
    return -1;
}
int32_t fail_with(int32_t error) {
    t_socket_error = error;
    return -1;
}

// ---- the virtual network (online only) ----
constexpr int kSockets = 32;  // (the console's own limit; the select masks are 32 bits)
constexpr int32_t kSolSocket = -1;
constexpr int32_t kSoNbio = 0x1014, kSoBio = 0x1015, kSoNonBlock = 0x1016;
constexpr int32_t kMsgPeek = 0x02, kMsgDontWait = 0x20;
constexpr int32_t kSockDgram = 2;

struct Packet {
    uint32_t address;
    uint16_t port;
    std::vector<uint8_t> data;
};
struct Socket {
    bool open = false;
    int32_t type = 0;
    uint16_t port = 0;
    bool nonblocking = false;
    bool connected = false;
    uint32_t peer_address = 0;
    uint16_t peer_port = 0;
    std::deque<Packet> received;
};
std::mutex g_net;
std::condition_variable g_net_changed;
Socket g_sockets[kSockets];
uint16_t g_next_port = 49152;
int g_dropped_logged = 0;

// sockaddr_in in guest memory: family (16-bit big-endian), port, address (network order, as the console's).
bool read_address(uint32_t sockaddr, uint32_t& address, uint16_t& port) {
    if (!sockaddr) return false;
    const uint8_t* a = guest<uint8_t>(sockaddr);
    port = static_cast<uint16_t>(a[2] << 8 | a[3]);
    address = static_cast<uint32_t>(a[4]) << 24 | a[5] << 16 | a[6] << 8 | a[7];
    return true;
}
void write_address(uint32_t sockaddr, uint32_t address, uint16_t port) {
    if (!sockaddr) return;
    uint8_t* a = guest<uint8_t>(sockaddr);
    std::memset(a, 0, 16);
    a[1] = 2;  // AF_INET
    a[2] = static_cast<uint8_t>(port >> 8);
    a[3] = static_cast<uint8_t>(port);
    a[4] = static_cast<uint8_t>(address >> 24);
    a[5] = static_cast<uint8_t>(address >> 16);
    a[6] = static_cast<uint8_t>(address >> 8);
    a[7] = static_cast<uint8_t>(address);
}
std::string text_of(uint32_t a, uint16_t port) {
    char s[32];
    std::snprintf(s, sizeof s, "%u.%u.%u.%u:%u", a >> 24, (a >> 16) & 0xFF, (a >> 8) & 0xFF, a & 0xFF, port);
    return s;
}

Socket* socket_at(int32_t fd) {
    if (fd < 0 || fd >= kSockets || !g_sockets[fd].open) return nullptr;
    return &g_sockets[fd];
}

uint16_t free_port() {  // (with g_net held)
    for (int tries = 0; tries < 16384; ++tries) {
        const uint16_t p = g_next_port;
        g_next_port = g_next_port >= 65535 ? 49152 : g_next_port + 1;
        bool used = false;
        for (const Socket& s : g_sockets) used = used || (s.open && s.port == p);
        if (!used) return p;
    }
    return 0;
}

// A datagram from this phone's src_port to dst: to the server (its answers come back to the sender), to a socket of
// this phone, or (stage 1) nowhere.
void route(uint16_t src_port, uint32_t dst, uint16_t dst_port, std::span<const uint8_t> data) {
    const uint32_t self = online::local_address();
    if (dst == online::kServerAddress || dst == online::kNatAddress2) {
        std::vector<online::Datagram> replies;
        // (CATONIX) The NAT check's servers (nncs1/nncs2), else the NEX servers.
        if (!online::nat_check(dst, dst_port, self, src_port, data, replies) && dst == online::kServerAddress)
            online::handle(dst_port, self, src_port, data, replies);
        std::lock_guard lock(g_net);
        for (Socket& s : g_sockets) {
            if (!s.open || s.port != src_port) continue;
            for (auto& r : replies)
                s.received.push_back({r.from_address ? r.from_address : dst, r.from_port ? r.from_port : dst_port,
                                      std::move(r.data)});
            break;
        }
        g_net_changed.notify_all();
        return;
    }
    // (CATONIX) Another phone (10.79.x.y): through CATONIX Online's relay.
    if (online::is_remote(dst)) {
        online::cloud::send_datagram(dst, src_port, dst_port, data);
        return;
    }
    std::lock_guard lock(g_net);
    if (dst == self || dst == 0x7F000001u) {
        for (Socket& s : g_sockets) {
            if (!s.open || s.port != dst_port) continue;
            s.received.push_back({self, src_port, std::vector<uint8_t>(data.begin(), data.end())});
            g_net_changed.notify_all();
            return;
        }
    }
    if (g_dropped_logged < 200) {
        ++g_dropped_logged;
        char head[40] = "";
        for (size_t i = 0; i < std::min<size_t>(data.size(), 16); ++i)
            std::snprintf(head + 2 * i, 3, "%02x", data[i]);
        online::log("net: %zu bytes from port %u to %s not delivered (no such host): %s", data.size(),
                    src_port, text_of(dst, dst_port).c_str(), head);
    }
}

// (CATONIX) A datagram another phone sent this one (through the relay): to the socket bound to `port`.
void deliver_here(uint32_t from, uint16_t from_port, uint16_t port, std::vector<uint8_t> data) {
    std::lock_guard lock(g_net);
    for (Socket& s : g_sockets) {
        if (!s.open || s.port != port) continue;
        if (s.received.size() < 512) s.received.push_back({from, from_port, std::move(data)});
        g_net_changed.notify_all();
        return;
    }
    static int logged = 0;
    if (logged++ < 40)
        online::log("net: %zu bytes from %s for port %u: no socket there", data.size(), text_of(from, from_port).c_str(),
                    port);
}

int32_t socket_create(int32_t family, int32_t type, int32_t protocol) {
    if (!online::enabled()) return fail_socket();
    if (family != 2 || type != kSockDgram) {
        online::log("net: socket(%d, %d, %d) refused: only UDP is on the virtual network", family, type, protocol);
        return fail_with(kNoSupport);
    }
    std::lock_guard lock(g_net);
    for (int fd = 1; fd < kSockets; ++fd) {
        if (g_sockets[fd].open) continue;
        g_sockets[fd] = Socket{};
        g_sockets[fd].open = true;
        g_sockets[fd].type = type;
        online::log("net: socket %d (UDP)", fd);
        t_socket_error = 0;
        return fd;
    }
    return fail_with(kInvalid);
}

int32_t socket_bind(int32_t fd, uint32_t sockaddr, uint32_t) {
    if (!online::enabled()) return fail_socket();
    uint32_t address = 0;
    uint16_t port = 0;
    std::lock_guard lock(g_net);
    Socket* s = socket_at(fd);
    if (!s || !read_address(sockaddr, address, port)) return fail_with(kInvalid);
    if (port == 0) port = free_port();
    s->port = port;
    online::log("net: bind %d to %s", fd, text_of(address, port).c_str());
    t_socket_error = 0;
    return 0;
}

int32_t socket_connect(int32_t fd, uint32_t sockaddr, uint32_t) {
    if (!online::enabled()) return fail_socket();
    std::lock_guard lock(g_net);
    Socket* s = socket_at(fd);
    if (!s || !read_address(sockaddr, s->peer_address, s->peer_port)) return fail_with(kInvalid);
    if (s->port == 0) s->port = free_port();
    s->connected = true;
    online::log("net: connect %d to %s", fd, text_of(s->peer_address, s->peer_port).c_str());
    t_socket_error = 0;
    return 0;
}

int32_t socket_getsockname(int32_t fd, uint32_t sockaddr, be<int32_t>* length) {
    if (!online::enabled()) return fail_socket();
    std::lock_guard lock(g_net);
    Socket* s = socket_at(fd);
    if (!s) return fail_with(kInvalid);
    if (s->port == 0) s->port = free_port();
    write_address(sockaddr, online::local_address(), s->port);
    if (length) *length = 16;
    t_socket_error = 0;
    return 0;
}

int32_t socket_setsockopt(int32_t fd, int32_t level, int32_t option, uint32_t value, uint32_t size) {
    if (!online::enabled()) return fail_socket();
    std::lock_guard lock(g_net);
    Socket* s = socket_at(fd);
    if (!s) return fail_with(kInvalid);
    const int32_t v = value && size >= 4 ? static_cast<int32_t>(*guest<be<int32_t>>(value)) : 1;
    if (level == kSolSocket && option == kSoNbio) s->nonblocking = true;
    else if (level == kSolSocket && option == kSoBio) s->nonblocking = false;
    else if (level == kSolSocket && option == kSoNonBlock) s->nonblocking = v != 0;
    else online::log("net: setsockopt %d level %d option 0x%X = %d (accepted)", fd, level, option, v);
    t_socket_error = 0;
    return 0;
}

int32_t send_on(int32_t fd, uint32_t buffer, uint32_t size, bool to_peer, uint32_t sockaddr) {
    uint32_t dst = 0;
    uint16_t dst_port = 0, src_port = 0;
    {
        std::lock_guard lock(g_net);
        Socket* s = socket_at(fd);
        if (!s) return fail_with(kInvalid);
        if (to_peer) {
            if (!s->connected) return fail_with(kSocketNotConnected);
            dst = s->peer_address;
            dst_port = s->peer_port;
        } else if (!read_address(sockaddr, dst, dst_port)) {
            return fail_with(kInvalid);
        }
        if (s->port == 0) s->port = free_port();
        src_port = s->port;
    }
    route(src_port, dst, dst_port, {guest<uint8_t>(buffer), size});
    t_socket_error = 0;
    return static_cast<int32_t>(size);
}

int32_t socket_send(int32_t fd, uint32_t buffer, uint32_t size, int32_t) {
    if (!online::enabled()) return fail_socket();
    return send_on(fd, buffer, size, true, 0);
}
int32_t socket_sendto(int32_t fd, uint32_t buffer, uint32_t size, int32_t, uint32_t sockaddr, uint32_t) {
    if (!online::enabled()) return fail_socket();
    return send_on(fd, buffer, size, false, sockaddr);
}

int32_t receive_on(int32_t fd, uint32_t buffer, uint32_t size, int32_t flags, uint32_t from, be<int32_t>* from_length) {
    held_up_mutex(5); // (also with datagrams there all the time: the next lock is the waiting thread's)
    std::unique_lock lock(g_net);
    Socket* s = socket_at(fd);
    if (!s) return fail_with(kInvalid);
    const bool wait = !s->nonblocking && !(flags & kMsgDontWait);
    while (s->received.empty()) {
        if (!wait) return fail_with(kWouldBlock);
        // (CATONIX) The title's receive threads wait in here with their transport's mutex held. Its main thread takes
        // that one to pause a transport (a match over, a player gone); while datagrams come all the time it gets it
        // within a few milliseconds. When the other phone has gone silent none comes any more, and the game stood
        // still for good ("Syncing", in a test, 8 s after the other phone's game had ended). So whoever keeps another
        // thread waiting like that gets a datagram that says nothing: 16 zero bytes, as the title itself sends to keep
        // a way open; what is no PRUDP packet it drops.
        if (g_net_changed.wait_for(lock, std::chrono::milliseconds(10)) == std::cv_status::timeout) {
            lock.unlock();
            const uint32_t mutex = held_up_mutex(5);
            lock.lock();
            s = socket_at(fd);
            if (!s) return fail_with(kInvalid);
            if (mutex != 0 && s->received.empty()) {
                static int logged = 0;
                if (logged++ < 40) online::log("net: receive on %d let go: the title waits for its mutex 0x%08X", fd, mutex);
                s->received.push_back({online::kServerAddress, online::kSecurePort, std::vector<uint8_t>(16)});
            }
            continue;
        }
        s = socket_at(fd);
        if (!s) return fail_with(kInvalid);
    }
    Packet& p = s->received.front();
    const uint32_t n = std::min<uint32_t>(size, static_cast<uint32_t>(p.data.size()));
    if (n) std::memcpy(guest<uint8_t>(buffer), p.data.data(), n);
    write_address(from, p.address, p.port);
    if (from_length) *from_length = 16;
    if (!(flags & kMsgPeek)) s->received.pop_front();
    t_socket_error = 0;
    return static_cast<int32_t>(n);
}

int32_t socket_recv(int32_t fd, uint32_t buffer, uint32_t size, int32_t flags) {
    if (!online::enabled()) return fail_socket();
    return receive_on(fd, buffer, size, flags, 0, nullptr);
}
int32_t socket_recvfrom(int32_t fd, uint32_t buffer, uint32_t size, int32_t flags, uint32_t from,
                        be<int32_t>* from_length) {
    if (!online::enabled()) return fail_socket();
    return receive_on(fd, buffer, size, flags, from, from_length);
}

// select(nfds, read, write, except, timeout): each set one 32-bit big-endian mask; timeout {seconds, microseconds}.
int32_t socket_select(int32_t count, be<uint32_t>* read, be<uint32_t>* write, be<uint32_t>* except, be<int32_t>* timeout) {
    if (!online::enabled()) return fail_socket();
    const uint32_t want_read = read ? uint32_t{*read} : 0, want_write = write ? uint32_t{*write} : 0;
    const auto deadline = timeout ? std::chrono::steady_clock::now() + std::chrono::seconds(int32_t{timeout[0]}) +
                                        std::chrono::microseconds(int32_t{timeout[1]})
                                  : std::chrono::steady_clock::time_point::max();
    std::unique_lock lock(g_net);
    for (;;) {
        uint32_t ready_read = 0, ready_write = 0;
        for (int fd = 0; fd < std::min(count, kSockets); ++fd) {
            if (!g_sockets[fd].open) continue;
            if ((want_read >> fd & 1) && !g_sockets[fd].received.empty()) ready_read |= 1u << fd;
            if (want_write >> fd & 1) ready_write |= 1u << fd;
        }
        const int n = __builtin_popcount(ready_read) + __builtin_popcount(ready_write);
        if (n > 0 || std::chrono::steady_clock::now() >= deadline) {
            if (read) *read = ready_read;
            if (write) *write = ready_write;
            if (except) *except = 0u;
            t_socket_error = 0;
            return n;
        }
        g_net_changed.wait_until(lock, std::min(deadline, std::chrono::steady_clock::now() + std::chrono::milliseconds(100)));
    }
}

int32_t socket_shutdown(int32_t fd, int32_t) {
    if (!online::enabled()) return fail_socket();
    t_socket_error = 0;
    return socket_at(fd) ? 0 : fail_with(kInvalid);
}
int32_t socketclose(int32_t fd) {
    if (!online::enabled()) return fail_socket();
    std::lock_guard lock(g_net);
    Socket* s = socket_at(fd);
    if (!s) return fail_with(kInvalid);
    *s = Socket{};
    online::log("net: close %d", fd);
    g_net_changed.notify_all();
    t_socket_error = 0;
    return 0;
}

// Guest data is already big-endian: network order is host order there.
uint32_t byte_order32(uint32_t v) { return v; }
uint16_t byte_order16(uint16_t v) { return v; }

uint32_t g_ntoa_buffer = 0;
// (CATONIX) inet_ntoa(struct in_addr): the PowerPC ABI the title is built for passes a struct by reference (a
// pointer to a copy), so r3 is where the address is, not the address. Build 14's log showed it: the game's own
// address and the NAT check servers' both came back as 23.3.x.x, the copies' place in guest memory, printed. A value
// below guest memory (10.79.x.y, the virtual network's addresses) is taken as the address itself.
uint32_t inet_ntoa(uint32_t in) {
    const bool by_reference = in >= 0x10000000u && in < 0x50000000u;
    const uint32_t address = by_reference ? static_cast<uint32_t>(*guest<be<uint32_t>>(in)) : in;
    static bool logged = false;
    if (online::enabled() && !logged) {
        logged = true;
        online::log("net: inet_ntoa gets its address %s (%u.%u.%u.%u)", by_reference ? "by reference" : "by value",
                    address >> 24, (address >> 16) & 0xFF, (address >> 8) & 0xFF, address & 0xFF);
    }
    if (g_ntoa_buffer == 0) g_ntoa_buffer = system_alloc(16);
    std::snprintf(guest<char>(g_ntoa_buffer), 16, "%u.%u.%u.%u", address >> 24, (address >> 16) & 0xFF,
                  (address >> 8) & 0xFF, address & 0xFF);
    return g_ntoa_buffer;
}

// AF_INET only; returns 1 on success like POSIX.
int32_t inet_pton(int32_t family, uint32_t text, uint8_t* out) {
    if (family != 2 || out == nullptr) return -1;
    unsigned a, b, c, d;
    char tail;
    if (std::sscanf(guest<char>(text), "%u.%u.%u.%u%c", &a, &b, &c, &d, &tail) != 4 || a > 255 ||
        b > 255 || c > 255 || d > 255) {
        return 0;
    }
    out[0] = static_cast<uint8_t>(a);
    out[1] = static_cast<uint8_t>(b);
    out[2] = static_cast<uint8_t>(c);
    out[3] = static_cast<uint8_t>(d);
    return 1;
}

// hostent { char* h_name; char** h_aliases; int h_addrtype; int h_length; char** h_addr_list; } in guest memory:
// (CATONIX) the virtual network's hosts (online::address_of: the NAT check's servers) are answered, others are not.
uint32_t g_hostent = 0;
uint32_t gethostbyname(uint32_t name) {
    const std::string host(guest_string(name));
    const uint32_t address = online::enabled() ? online::address_of(host) : 0;
    if (address == 0) {
        if (online::enabled()) online::log("net: gethostbyname %s (not answered)", host.c_str());
        return 0;
    }
    std::lock_guard lock(g_net);
    // hostent (20 bytes), the name (64), the aliases' list (4), the addresses' list (8), the address (4).
    if (g_hostent == 0) g_hostent = system_alloc(20 + 64 + 4 + 8 + 4);
    const uint32_t h = g_hostent, text = h + 20, aliases = text + 64, list = aliases + 4, addr = list + 8;
    std::memset(guest<uint8_t>(h), 0, 20 + 64 + 4 + 8 + 4);
    std::memcpy(guest<char>(text), host.data(), std::min<size_t>(host.size(), 63));
    *guest<be<uint32_t>>(h) = text;
    *guest<be<uint32_t>>(h + 4) = aliases;
    *guest<be<int32_t>>(h + 8) = 2; // AF_INET
    *guest<be<int32_t>>(h + 12) = 4;
    *guest<be<uint32_t>>(h + 16) = list;
    *guest<be<uint32_t>>(list) = addr;
    uint8_t* a = guest<uint8_t>(addr);
    a[0] = static_cast<uint8_t>(address >> 24), a[1] = static_cast<uint8_t>(address >> 16);
    a[2] = static_cast<uint8_t>(address >> 8), a[3] = static_cast<uint8_t>(address);
    online::log("net: gethostbyname %s -> %u.%u.%u.%u (the app's own server)", host.c_str(), address >> 24,
                (address >> 16) & 0xFF, (address >> 8) & 0xFF, address & 0xFF);
    return h;
}

// NSSL: initialises; contexts cannot be created without a network.
constexpr int32_t kSslError = -0x10000;
int32_t NSSLInit() { return 0; }
int32_t NSSLFinish() { return 0; }
int32_t NSSLCreateContext(int32_t) { return kSslError; }
int32_t NSSLDestroyContext(int32_t) { return 0; }
int32_t NSSLAddServerPKIGroups(int32_t, uint32_t, uint32_t, uint32_t) { return kSslError; }

// ----------------------------------------------------------------- nlibcurl
// Every transfer finishes with "could not resolve host", but (CATONIX) one to the in-app online server's object
// store (nex_server.h: http://10.79.0.1:60002/datastore/ID, the URLs DataStore gives the game) is carried out: its
// upload read from the game (POSTFIELDS, or its read callback), its answer given to the game's write callback.
constexpr int32_t kCurlOk = 0;
constexpr int32_t kCurlCouldntResolveHost = 6;
constexpr int32_t kCurlWriteError = 23;
constexpr int32_t kCurlMsgDone = 1;
// (libcurl's option and info numbers)
constexpr int32_t kOptHttpHeader = 10023, kOptHeaderData = 10029, kOptHeaderFunction = 20079;
constexpr int32_t kOptWriteData = 10001, kOptUrl = 10002, kOptReadData = 10009, kOptPostFields = 10015,
                  kOptCustomRequest = 10036, kOptWriteFunction = 20011, kOptReadFunction = 20012,
                  kOptInFileSize = 14, kOptUpload = 46, kOptPost = 47, kOptPostFieldSize = 60, kOptHttpGet = 80,
                  kOptInFileSizeLarge = 30115, kOptPostFieldSizeLarge = 30120;
constexpr int32_t kInfoLong = 0x200000, kInfoDouble = 0x300000, kInfoTypeMask = 0xF00000;
constexpr int32_t kInfoResponseCode = 0x200002;
constexpr uint32_t kReadAbort = 0x10000000;

struct Easy {
    std::string url, custom;
    uint32_t write_fn = 0, write_data = 0, read_fn = 0, read_data = 0, post_fields = 0;
    uint32_t header_fn = 0, header_data = 0, headers = 0; // (CATONIX) the answer's header lines; the request's
    std::vector<int32_t> options; // (CATONIX) every option the game set, for the log
    int64_t post_size = -1, in_size = -1;
    bool upload = false, post = false;
    // the transfer's end, once carried out
    bool ours = false, done = false;
    int32_t result = kCurlCouldntResolveHost;
    int status = 0;
    double downloaded = 0, uploaded = 0;
};

std::mutex g_curl_mutex;
std::map<uint32_t, Easy> g_easy;
std::map<uint32_t, std::vector<uint32_t>> g_multi_handles; // multi -> easy handles
std::map<uint32_t, std::deque<uint32_t>> g_multi_done;     // multi -> finished, unreported
uint32_t g_curl_message = 0;
uint32_t g_curl_buffer = 0;
constexpr uint32_t kCurlBufferSize = 16384;
int g_curl_logged = 0;

uint32_t new_handle() { return system_alloc(16); }

bool ours(const std::string& url) {
    return url.starts_with("http://" + std::to_string(online::kServerAddress >> 24) + "." +
                           std::to_string(online::kServerAddress >> 16 & 0xFF) + "." +
                           std::to_string(online::kServerAddress >> 8 & 0xFF) + "." +
                           std::to_string(online::kServerAddress & 0xFF) + ":");
}

// (CATONIX) One line to the game's callback (CURLOPT_HEADERFUNCTION, or the write function with CURLOPT_HEADERDATA
// as libcurl does without one): false when the game refused it.
bool give_line(PPCContext& ctx, uint32_t fn, uint32_t data, const std::string& line) {
    const uint32_t n = static_cast<uint32_t>(std::min<size_t>(kCurlBufferSize, line.size()));
    std::memcpy(guest<uint8_t>(g_curl_buffer), line.data(), n);
    return call_guest(ctx, fn, {g_curl_buffer, 1u, n, data}) == n;
}

const char* reason_of(int status) {
    switch (status) {
    case 200: return "OK";
    case 201: return "Created";
    case 204: return "No Content";
    case 404: return "Not Found";
    case 409: return "Conflict";
    default: return "";
    }
}

// The transfer of an easy handle to the in-app server, carried out in the game's thread (its callbacks are called).
void carry_out(PPCContext& ctx, uint32_t handle, Easy& e) {
    e.done = true;
    if (!e.ours) return;
    if (g_curl_buffer == 0) g_curl_buffer = system_alloc(kCurlBufferSize);
    // (CATONIX) What the game set for this transfer, and the request's headers: what its online code expects.
    if (g_curl_logged < 48) {
        ++g_curl_logged;
        std::string set;
        for (const int32_t o : e.options) set += (set.empty() ? "" : " ") + std::to_string(o);
        std::string sent;
        for (uint32_t node = e.headers; node != 0 && sent.size() < 400; node = *guest<be<uint32_t>>(node + 4))
            sent += (sent.empty() ? "" : " | ") + std::string(guest_string(*guest<be<uint32_t>>(node)));
        online::log("http: the game's options %s; header function %s, header data %s; its headers: %s", set.c_str(),
                    e.header_fn ? "yes" : "no", e.header_data ? "yes" : "no", sent.empty() ? "none" : sent.c_str());
    }
    std::string method = e.custom;
    std::vector<uint8_t> body;
    if (e.post_fields != 0 && (e.post || e.post_size >= 0)) {
        const size_t n = e.post_size >= 0 ? static_cast<size_t>(e.post_size) : guest_string(e.post_fields).size();
        body.assign(guest<uint8_t>(e.post_fields), guest<uint8_t>(e.post_fields) + n);
        if (method.empty()) method = "POST";
    } else if ((e.upload || e.post) && e.read_fn != 0) {
        for (;;) {
            const uint32_t got = call_guest(ctx, e.read_fn, {g_curl_buffer, 1u, kCurlBufferSize, e.read_data});
            if (got == 0) break;
            if (got == kReadAbort || got > kCurlBufferSize || body.size() > (64u << 20)) {
                online::log("http: the game stopped its upload to %s", e.url.c_str());
                e.result = 42; // CURLE_ABORTED_BY_CALLBACK
                return;
            }
            body.insert(body.end(), guest<uint8_t>(g_curl_buffer), guest<uint8_t>(g_curl_buffer) + got);
        }
        if (method.empty()) method = e.upload ? "PUT" : "POST";
    }
    if (method.empty()) method = "GET";
    std::vector<uint8_t> answer;
    if (!online::http(method, e.url, body, e.status, answer)) {
        e.result = kCurlCouldntResolveHost;
        return;
    }
    e.uploaded = static_cast<double>(body.size());
    e.result = kCurlOk;
    // (CATONIX) The answer's header lines first, as libcurl gives them: the status line, its headers, an empty line.
    const uint32_t header_fn = e.header_fn ? e.header_fn : e.header_data ? e.write_fn : 0;
    if (header_fn != 0) {
        const std::string lines[] = {"HTTP/1.1 " + std::to_string(e.status) + " " + reason_of(e.status) + "\r\n",
                                     "Content-Length: " + std::to_string(answer.size()) + "\r\n",
                                     "Connection: close\r\n", "\r\n"};
        for (const std::string& line : lines) {
            if (!give_line(ctx, header_fn, e.header_fn ? e.header_data : e.header_data, line)) {
                online::log("http: the game refused the answer's header line %s", line.c_str());
                e.result = kCurlWriteError;
                return;
            }
        }
    }
    for (size_t at = 0; at < answer.size() && e.write_fn != 0;) {
        const uint32_t n = static_cast<uint32_t>(std::min<size_t>(kCurlBufferSize, answer.size() - at));
        std::memcpy(guest<uint8_t>(g_curl_buffer), answer.data() + at, n);
        if (call_guest(ctx, e.write_fn, {g_curl_buffer, 1u, n, e.write_data}) != n) {
            e.result = kCurlWriteError;
            break;
        }
        at += n;
        e.downloaded += n;
    }
    (void)handle;
}

int32_t curl_global_init_mem(uint32_t, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t) { return kCurlOk; }
void curl_global_cleanup() {}
uint32_t curl_easy_init() {
    const uint32_t h = new_handle();
    std::lock_guard lock(g_curl_mutex);
    g_easy[h] = Easy{};
    return h;
}
void curl_easy_cleanup(uint32_t handle) {
    {
        std::lock_guard lock(g_curl_mutex);
        g_easy.erase(handle);
    }
    if (handle) system_free(handle);
}
void curl_easy_reset(uint32_t handle) {
    std::lock_guard lock(g_curl_mutex);
    g_easy[handle] = Easy{};
}
int32_t curl_easy_pause(uint32_t, int32_t) { return kCurlOk; }
// (r5 the value; r6 the low word of a 64-bit one, which libcurl's off_t options take)
int32_t curl_easy_setopt(uint32_t handle, int32_t option, uint32_t value, uint32_t low) {
    std::lock_guard lock(g_curl_mutex);
    Easy& e = g_easy[handle];
    if (std::find(e.options.begin(), e.options.end(), option) == e.options.end()) e.options.push_back(option);
    switch (option) {
    case kOptHeaderFunction: e.header_fn = value; break;
    case kOptHeaderData: e.header_data = value; break;
    case kOptHttpHeader: e.headers = value; break;
    case kOptUrl:
        e.url = value ? std::string(guest_string(value)) : std::string();
        e.ours = online::enabled() && ours(e.url);
        if (e.ours && g_curl_logged++ < 32) online::log("http: the game opens %s", e.url.c_str());
        break;
    case kOptCustomRequest: e.custom = value ? std::string(guest_string(value)) : std::string(); break;
    case kOptWriteFunction: e.write_fn = value; break;
    case kOptWriteData: e.write_data = value; break;
    case kOptReadFunction: e.read_fn = value; break;
    case kOptReadData: e.read_data = value; break;
    case kOptPostFields: e.post_fields = value; break;
    case kOptPostFieldSize: e.post_size = static_cast<int32_t>(value); break;
    case kOptPostFieldSizeLarge: e.post_size = static_cast<int64_t>(static_cast<uint64_t>(value) << 32 | low); break;
    case kOptInFileSize: e.in_size = static_cast<int32_t>(value); break;
    case kOptInFileSizeLarge: e.in_size = static_cast<int64_t>(static_cast<uint64_t>(value) << 32 | low); break;
    case kOptUpload: e.upload = value != 0; break;
    case kOptPost: e.post = value != 0; break;
    case kOptHttpGet: if (value) e.post = e.upload = false; break;
    default: break;
    }
    return kCurlOk;
}
int32_t curl_easy_getinfo(uint32_t handle, int32_t info, uint32_t out) {
    if (out == 0) return kCurlOk;
    std::lock_guard lock(g_curl_mutex);
    const auto it = g_easy.find(handle);
    const bool answered = it != g_easy.end() && it->second.ours && it->second.done && it->second.result == kCurlOk;
    if ((info & kInfoTypeMask) == kInfoDouble) {
        double v = 0;
        if (answered && info == 0x300008) v = it->second.downloaded; // SIZE_DOWNLOAD
        if (answered && info == 0x300007) v = it->second.uploaded;   // SIZE_UPLOAD
        uint64_t bits;
        std::memcpy(&bits, &v, 8);
        for (int i = 0; i < 8; ++i) guest<uint8_t>(out)[i] = static_cast<uint8_t>(bits >> (56 - 8 * i));
        return kCurlOk;
    }
    *guest<be<uint32_t>>(out) = answered && info == kInfoResponseCode ? static_cast<uint32_t>(it->second.status) : 0u;
    if (it != g_easy.end() && it->second.ours && g_curl_logged++ < 48)
        online::log("http: the game asks curl's info 0x%X (answered %u)", static_cast<unsigned>(info),
                    static_cast<unsigned>(answered && info == kInfoResponseCode ? it->second.status : 0));
    return kCurlOk;
}
uint32_t g_curl_error_text = 0;
uint32_t curl_easy_strerror(int32_t) {
    if (g_curl_error_text == 0) {
        static const char kText[] = "Couldn't resolve host name";
        g_curl_error_text = system_alloc(sizeof kText);
        std::memcpy(guest<char>(g_curl_error_text), kText, sizeof kText);
    }
    return g_curl_error_text;
}

uint32_t curl_multi_init() { return new_handle(); }
int32_t curl_multi_cleanup(uint32_t multi) {
    std::lock_guard lock(g_curl_mutex);
    g_multi_handles.erase(multi);
    g_multi_done.erase(multi);
    if (multi) system_free(multi);
    return kCurlOk;
}
int32_t curl_multi_add_handle(uint32_t multi, uint32_t easy) {
    std::lock_guard lock(g_curl_mutex);
    g_multi_handles[multi].push_back(easy);
    Easy& e = g_easy[easy];
    e.done = false;
    if (!e.ours) {
        e.done = true;
        e.result = kCurlCouldntResolveHost;
        g_multi_done[multi].push_back(easy);
    }
    return kCurlOk;
}
int32_t curl_multi_remove_handle(uint32_t multi, uint32_t easy) {
    std::lock_guard lock(g_curl_mutex);
    auto& handles = g_multi_handles[multi];
    handles.erase(std::remove(handles.begin(), handles.end(), easy), handles.end());
    auto& done = g_multi_done[multi];
    done.erase(std::remove(done.begin(), done.end(), easy), done.end());
    return kCurlOk;
}
// The in-app server's transfers are carried out here; the rest are over already.
int32_t curl_multi_perform(PPCContext& ctx, uint32_t multi, be<int32_t>* running) {
    std::vector<uint32_t> pending;
    {
        std::lock_guard lock(g_curl_mutex);
        for (uint32_t h : g_multi_handles[multi])
            if (!g_easy[h].done) pending.push_back(h);
    }
    for (uint32_t h : pending) {
        Easy e;
        {
            std::lock_guard lock(g_curl_mutex);
            e = g_easy[h];
        }
        carry_out(ctx, h, e); // (unlocked: the game's callbacks may call curl again)
        std::lock_guard lock(g_curl_mutex);
        g_easy[h] = e;
        g_multi_done[multi].push_back(h);
    }
    if (running) *running = 0;
    return kCurlOk;
}
int32_t curl_multi_fdset(uint32_t, uint32_t, uint32_t, uint32_t, be<int32_t>* max_fd) {
    if (max_fd) *max_fd = -1;
    return kCurlOk;
}
int32_t curl_multi_timeout(uint32_t, be<int32_t>* timeout_ms) {
    if (timeout_ms) *timeout_ms = 0;
    return kCurlOk;
}
// CURLMsg: msg, easy handle, result.
uint32_t curl_multi_info_read(uint32_t multi, be<int32_t>* remaining) {
    std::lock_guard lock(g_curl_mutex);
    auto& done = g_multi_done[multi];
    if (done.empty()) {
        if (remaining) *remaining = 0;
        return 0;
    }
    if (g_curl_message == 0) g_curl_message = system_alloc(12);
    const auto it = g_easy.find(done.front());
    *guest<be<int32_t>>(g_curl_message) = kCurlMsgDone;
    *guest<be<uint32_t>>(g_curl_message + 4) = done.front();
    *guest<be<int32_t>>(g_curl_message + 8) = it != g_easy.end() ? it->second.result : kCurlCouldntResolveHost;
    if (it != g_easy.end() && it->second.ours && g_curl_logged++ < 48)
        online::log("http: the game reads the transfer's end: result %d, status %d", it->second.result,
                    it->second.status);
    done.pop_front();
    if (remaining) *remaining = static_cast<int32_t>(done.size());
    return g_curl_message;
}

uint32_t curl_share_init() { return new_handle(); }
int32_t curl_share_setopt(uint32_t, int32_t, uint32_t) { return kCurlOk; }
int32_t curl_share_cleanup(uint32_t share) {
    if (share) system_free(share);
    return kCurlOk;
}

// curl_slist { char* data; curl_slist* next; } in guest memory.
uint32_t curl_slist_append(uint32_t list, uint32_t text) {
    const std::string_view s = guest_string(text);
    const uint32_t copy = system_alloc(static_cast<uint32_t>(s.size() + 1));
    std::memcpy(guest<char>(copy), s.data(), s.size());
    const uint32_t node = system_alloc(8);
    *guest<be<uint32_t>>(node) = copy;
    *guest<be<uint32_t>>(node + 4) = 0u;
    if (list == 0) return node;
    uint32_t last = list;
    while (const uint32_t next = *guest<be<uint32_t>>(last + 4)) last = next;
    *guest<be<uint32_t>>(last + 4) = node;
    return list;
}
void curl_slist_free_all(uint32_t list) {
    while (list != 0) {
        const uint32_t next = *guest<be<uint32_t>>(list + 4);
        system_free(*guest<be<uint32_t>>(list));
        system_free(list);
        list = next;
    }
}

} // namespace

CAFE_EXPORT(nsysnet, socket_lib_init, socket_lib_init);
CAFE_EXPORT(nsysnet, socket_lib_finish, socket_lib_finish);
CAFE_EXPORT(nsysnet, socketlasterr, socketlasterr);
CAFE_EXPORT(nsysnet, socket, socket_create);
CAFE_EXPORT(nsysnet, bind, socket_bind);
CAFE_EXPORT(nsysnet, connect, socket_connect);
CAFE_EXPORT(nsysnet, getsockname, socket_getsockname);
CAFE_EXPORT(nsysnet, send, socket_send);
CAFE_EXPORT(nsysnet, recv, socket_recv);
CAFE_EXPORT(nsysnet, setsockopt, socket_setsockopt);
CAFE_EXPORT(nsysnet, select, socket_select);
CAFE_EXPORT(nsysnet, sendto, socket_sendto);
CAFE_EXPORT(nsysnet, recvfrom, socket_recvfrom);
CAFE_EXPORT(nsysnet, shutdown, socket_shutdown);
CAFE_EXPORT(nsysnet, socketclose, socketclose);
CAFE_EXPORT(nsysnet, htonl, byte_order32);
CAFE_EXPORT(nsysnet, ntohl, byte_order32);
CAFE_EXPORT(nsysnet, htons, byte_order16);
CAFE_EXPORT(nsysnet, ntohs, byte_order16);
CAFE_EXPORT(nsysnet, inet_ntoa, inet_ntoa);
CAFE_EXPORT(nsysnet, inet_pton, inet_pton);
CAFE_EXPORT(nsysnet, gethostbyname, gethostbyname);
CAFE_EXPORT(nsysnet, NSSLInit, NSSLInit);
CAFE_EXPORT(nsysnet, NSSLFinish, NSSLFinish);
CAFE_EXPORT(nsysnet, NSSLCreateContext, NSSLCreateContext);
CAFE_EXPORT(nsysnet, NSSLDestroyContext, NSSLDestroyContext);
CAFE_EXPORT(nsysnet, NSSLAddServerPKIGroups, NSSLAddServerPKIGroups);

CAFE_EXPORT(nlibcurl, curl_global_init_mem, curl_global_init_mem);
CAFE_EXPORT(nlibcurl, curl_global_cleanup, curl_global_cleanup);
CAFE_EXPORT(nlibcurl, curl_easy_init, curl_easy_init);
CAFE_EXPORT(nlibcurl, curl_easy_cleanup, curl_easy_cleanup);
CAFE_EXPORT(nlibcurl, curl_easy_reset, curl_easy_reset);
CAFE_EXPORT(nlibcurl, curl_easy_pause, curl_easy_pause);
CAFE_EXPORT(nlibcurl, curl_easy_setopt, curl_easy_setopt);
CAFE_EXPORT(nlibcurl, curl_easy_getinfo, curl_easy_getinfo);
CAFE_EXPORT(nlibcurl, curl_easy_strerror, curl_easy_strerror);
CAFE_EXPORT(nlibcurl, curl_multi_init, curl_multi_init);
CAFE_EXPORT(nlibcurl, curl_multi_cleanup, curl_multi_cleanup);
CAFE_EXPORT(nlibcurl, curl_multi_add_handle, curl_multi_add_handle);
CAFE_EXPORT(nlibcurl, curl_multi_remove_handle, curl_multi_remove_handle);
CAFE_EXPORT(nlibcurl, curl_multi_perform, curl_multi_perform);
CAFE_EXPORT(nlibcurl, curl_multi_fdset, curl_multi_fdset);
CAFE_EXPORT(nlibcurl, curl_multi_timeout, curl_multi_timeout);
CAFE_EXPORT(nlibcurl, curl_multi_info_read, curl_multi_info_read);
CAFE_EXPORT(nlibcurl, curl_share_init, curl_share_init);
CAFE_EXPORT(nlibcurl, curl_share_setopt, curl_share_setopt);
CAFE_EXPORT(nlibcurl, curl_share_cleanup, curl_share_cleanup);
CAFE_EXPORT(nlibcurl, curl_slist_append, curl_slist_append);
CAFE_EXPORT(nlibcurl, curl_slist_free_all, curl_slist_free_all);

} // namespace cafe::os

namespace cafe::online {
void deliver(uint32_t from_address, uint16_t from_port, uint16_t port, std::vector<uint8_t> data) {
    cafe::os::deliver_here(from_address, from_port, port, std::move(data));
}
} // namespace cafe::online
