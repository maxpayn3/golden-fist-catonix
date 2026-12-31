// (CATONIX) The native side of the app's connection to CATONIX Online (the Java part: CloudNet.java).
//
// The game's datagrams to other phones are queued here as relay frames ([u16 length][to address][from port]
// [to port][payload], big-endian, length = 8 + payload) and taken by CloudNet's sending thread; what the relay
// brings ([u16 length][from address][to port][from port][payload]) goes to this phone's sockets (deliver). Lines
// to the server are queued the same way; the server's lines go to the in-app NEX server (cloud_line).
//
// Between two phones with this version the datagrams go straight across, by UDP (direct.h); the relay carries them
// until that link is there, and whenever it goes quiet. (Through the relay alone a log of two phones in India showed
// 344 to 371 ms to the server and back: each press took as long to reach the other phone.)

#include "os/nex_server.h"

#include "os/direct.h"

#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <map>
#include <mutex>

#if defined(__ANDROID__)
#include <jni.h>
#endif

namespace cafe::online::cloud {
namespace {
constexpr size_t kMaxPayload = 1400;
constexpr size_t kMaxQueued = 256 << 10;
std::mutex g_lock;
std::condition_variable g_wake;
bool g_connected = false;
unsigned g_generation = 0;
std::vector<uint8_t> g_frames;
std::deque<std::string> g_lines;
unsigned g_dropped = 0, g_too_big = 0;

// What went between the phones, for the log (with g_lock held): the first datagrams each way with their beginnings,
// then a line every five seconds there was any. A fight that does not start, or stops, is read by it.
using Clock = std::chrono::steady_clock;
struct Way {
    const char* name;
    unsigned told = 0, count = 0;
    size_t bytes = 0;
    Clock::time_point last{};
    int gap_ms = 0; // the longest between two of them
};
Way g_sent{"to"}, g_got{"from"};
Clock::time_point g_told_at{};
std::deque<std::string> g_notices;

// How the datagrams to and from this phone went, for the log.
std::string link_text(uint32_t other) {
#if defined(__linux__)
    static std::map<uint32_t, direct::Stats> before;
    const direct::Stats s = direct::Of(other);
    direct::Stats& b = before[other];
    if (!s.modern) return "through the server";
    char text[240];
    std::snprintf(text, sizeof text,
                  "%s, link %d ms, server %d ms, longest gap %d ms, %llu lost, %llu came with a later one",
                  s.direct ? ("DIRECT " + s.path).c_str() : "through the server", s.rtt, s.relay_rtt, s.longest_gap,
                  static_cast<unsigned long long>(s.missing - std::min(s.missing, b.missing)),
                  static_cast<unsigned long long>(s.recovered - std::min(s.recovered, b.recovered)));
    b = s;
    return text;
#else
    (void)other;
    return "through the server";
#endif
}

void traffic(Way& way, uint32_t other, uint16_t here, uint16_t there, std::span<const uint8_t> data) {
    const auto now = Clock::now();
    if (way.told < 40) {
        ++way.told;
        std::string start;
        char two[4];
        for (size_t i = 0; i < std::min<size_t>(data.size(), 40); ++i) {
            std::snprintf(two, sizeof two, "%02x", data[i]);
            start += two;
        }
        log("cloud: datagram %u %s %u.%u.%u.%u:%u (port %u here), %zu bytes: %s", way.told, way.name, other >> 24,
            other >> 16 & 0xFF, other >> 8 & 0xFF, other & 0xFF, there, here, data.size(), start.c_str());
    }
    if (way.count != 0)
        way.gap_ms = std::max(way.gap_ms,
                              static_cast<int>(std::chrono::duration_cast<std::chrono::milliseconds>(now - way.last).count()));
    way.last = now;
    ++way.count;
    way.bytes += data.size();
    if (g_told_at == Clock::time_point{}) g_told_at = now;
    const double seconds = std::chrono::duration<double>(now - g_told_at).count();
    if (seconds < 5) return;
    log("cloud: in %.1f s: %u datagrams to the other phone (%zu bytes, longest gap %d ms), %u from it (%zu bytes, longest "
        "gap %d ms); %s", seconds, g_sent.count, g_sent.bytes, g_sent.gap_ms, g_got.count, g_got.bytes, g_got.gap_ms,
        link_text(other).c_str());
    g_told_at = now;
    for (Way* w : {&g_sent, &g_got}) w->count = 0, w->bytes = 0, w->gap_ms = 0;
}
} // namespace

bool connected() {
    std::lock_guard lock(g_lock);
    return g_connected;
}
unsigned generation() {
    std::lock_guard lock(g_lock);
    return g_generation;
}
void set_connected(bool on) {
    {
        std::lock_guard lock(g_lock);
        if (g_connected == on) return;
        g_connected = on;
        if (on) ++g_generation;
        g_frames.clear();
        g_lines.clear();
    }
    log("cloud: %s", on             ? "connected to CATONIX Online"
                         : cloud_open() ? "CATONIX Online connection lost (the app reconnects)"
                                        : "not connected to CATONIX Online any more");
#if defined(__linux__)
    if (on) direct::Refresh();
#endif
}
void send_text(std::string line) {
    std::lock_guard lock(g_lock);
    if (!g_connected || g_lines.size() >= 256) return;
    g_lines.push_back(std::move(line));
    g_wake.notify_all();
}
namespace {
// A frame for the relay.
void queue_frame(uint32_t dst, uint16_t src_port, uint16_t dst_port, std::span<const uint8_t> data) {
    std::lock_guard lock(g_lock);
    if (data.size() > kMaxPayload) {
        if (g_too_big++ < 20) log("cloud: a datagram of %zu bytes to another phone is over the relay's 1400: dropped", data.size());
        return;
    }
    if (!g_connected || g_frames.size() + data.size() + 10 > kMaxQueued) {
        if (g_dropped++ < 20)
            log("cloud: a datagram to another phone dropped (%s)", g_connected ? "queue full" : "not connected yet");
        return;
    }
    const size_t len = 8 + data.size();
    const uint8_t head[10] = {static_cast<uint8_t>(len >> 8), static_cast<uint8_t>(len),
                              static_cast<uint8_t>(dst >> 24), static_cast<uint8_t>(dst >> 16),
                              static_cast<uint8_t>(dst >> 8), static_cast<uint8_t>(dst),
                              static_cast<uint8_t>(src_port >> 8), static_cast<uint8_t>(src_port),
                              static_cast<uint8_t>(dst_port >> 8), static_cast<uint8_t>(dst_port)};
    g_frames.insert(g_frames.end(), head, head + 10);
    g_frames.insert(g_frames.end(), data.begin(), data.end());
    g_wake.notify_all();
}
} // namespace

void start_direct([[maybe_unused]] bool ask_addresses) {
#if defined(__linux__)
    direct::Host host;
    host.relay = [](uint32_t vip, const std::vector<uint8_t>& control) {
        queue_frame(vip, direct::kControlPort, direct::kControlPort, control);
    };
    host.deliver = [](uint32_t vip, uint16_t src_port, uint16_t dst_port, const uint8_t* data, size_t len) {
        {
            std::lock_guard lock(g_lock);
            traffic(g_got, vip, dst_port, src_port, {data, len});
        }
        deliver(vip, src_port, dst_port, std::vector<uint8_t>(data, data + len));
    };
    host.log = [](const std::string& text) { log("direct: %s", text.c_str()); };
    host.hosting = [] { return false; }; // (a phone that joins is met before its offer comes: nex_server.cpp)
    direct::Config config;
    const char* off = std::getenv("TTT2_ONLINE_DIRECT");
    config.direct = !(off && off[0] == '0');
    if (!ask_addresses) config.stun.clear();
    direct::Start(host, config);
#endif
}
void meet([[maybe_unused]] uint32_t vip) {
#if defined(__linux__)
    direct::Meet(vip);
#endif
}
Link link([[maybe_unused]] uint32_t vip) {
#if defined(__linux__)
    // (not direct::Of, whose longest gap is the log's)
    const direct::Stats s = direct::Of(vip);
    return {s.direct, s.direct ? s.rtt : s.relay_rtt};
#else
    return {};
#endif
}
void notice(std::string text) {
    std::lock_guard lock(g_lock);
    if (g_notices.size() < 8) g_notices.push_back(std::move(text));
}
bool take_notice(std::string& text) {
    std::lock_guard lock(g_lock);
    if (g_notices.empty()) return false;
    text = std::move(g_notices.front());
    g_notices.pop_front();
    return true;
}

void send_datagram(uint32_t dst, uint16_t src_port, uint16_t dst_port, std::span<const uint8_t> data) {
    {
        std::lock_guard lock(g_lock);
        traffic(g_sent, dst, src_port, dst_port, data);
    }
#if defined(__linux__)
    if (direct::Send(dst, dst_port, src_port, data.data(), data.size())) return;
#endif
    queue_frame(dst, src_port, dst_port, data);
}
void incoming(std::span<const uint8_t> f) {
    for (size_t at = 0; at + 10 <= f.size();) {
        const size_t len = static_cast<size_t>(f[at]) << 8 | f[at + 1];
        if (len < 8 || at + 2 + len > f.size()) break;
        const uint32_t from = static_cast<uint32_t>(f[at + 2]) << 24 | static_cast<uint32_t>(f[at + 3]) << 16 |
                              static_cast<uint32_t>(f[at + 4]) << 8 | f[at + 5];
        const uint16_t to_port = static_cast<uint16_t>(f[at + 6] << 8 | f[at + 7]);
        const uint16_t from_port = static_cast<uint16_t>(f[at + 8] << 8 | f[at + 9]);
#if defined(__linux__)
        if (to_port == direct::kControlPort) {
            direct::OnControl(from, f.data() + at + 10, len - 8);
            at += 2 + len;
            continue;
        }
#endif
        {
            std::lock_guard lock(g_lock);
            traffic(g_got, from, to_port, from_port, f.subspan(at + 10, len - 8));
        }
        deliver(from, from_port, to_port, std::vector<uint8_t>(f.begin() + static_cast<std::ptrdiff_t>(at + 10),
                                                               f.begin() + static_cast<std::ptrdiff_t>(at + 2 + len)));
        at += 2 + len;
    }
}
bool take_line(std::string& line) {
    std::lock_guard lock(g_lock);
    if (g_lines.empty()) return false;
    line = std::move(g_lines.front());
    g_lines.pop_front();
    return true;
}
bool take_datagrams(std::vector<uint8_t>& frames, int wait_ms) {
    std::unique_lock lock(g_lock);
    if (g_frames.empty() && g_lines.empty() && wait_ms > 0)
        g_wake.wait_for(lock, std::chrono::milliseconds(wait_ms));
    if (g_frames.empty()) return false;
    frames.swap(g_frames);
    g_frames.clear();
    return true;
}

} // namespace cafe::online::cloud

#if defined(__ANDROID__)
namespace {
std::string text_of(JNIEnv* env, jstring s) {
    if (!s) return {};
    const char* c = env->GetStringUTFChars(s, nullptr);
    std::string out = c ? c : "";
    if (c) env->ReleaseStringUTFChars(s, c);
    return out;
}
} // namespace

// io.github.petexy.goldenfist.CloudNet
extern "C" JNIEXPORT jstring JNICALL Java_io_github_petexy_goldenfist_CloudNet_nativeInit(JNIEnv* env, jclass) {
    using namespace cafe::online;
    if (!enabled()) return nullptr;
    char vip[16];
    std::snprintf(vip, sizeof vip, "%08x", local_address());
    log("cloud: this phone is %u.%u.%u.%u on the game's network", local_address() >> 24, local_address() >> 16 & 0xFF,
        local_address() >> 8 & 0xFF, local_address() & 0xFF);
    return env->NewStringUTF(vip);
}
// Whether the server is wanted now (nex_server.h, cloud_wanted). The first time, the straight link is made ready too: it
// asks where this phone can be reached.
extern "C" JNIEXPORT jboolean JNICALL Java_io_github_petexy_goldenfist_CloudNet_nativeWanted(JNIEnv*, jclass) {
    const bool wanted = cafe::online::cloud_wanted();
    static bool ready = false;
    if (wanted && !ready) {
        ready = true;
        cafe::online::cloud::start_direct(true);
    }
    return wanted;
}
extern "C" JNIEXPORT jstring JNICALL Java_io_github_petexy_goldenfist_CloudNet_nativeName(JNIEnv* env, jclass) {
    return env->NewStringUTF(cafe::online::player_name().c_str());
}
extern "C" JNIEXPORT void JNICALL Java_io_github_petexy_goldenfist_CloudNet_nativeLog(JNIEnv* env, jclass, jstring s) {
    cafe::online::log("cloud: %s", text_of(env, s).c_str());
}
extern "C" JNIEXPORT void JNICALL Java_io_github_petexy_goldenfist_CloudNet_nativeConnected(JNIEnv*, jclass, jboolean on) {
    cafe::online::cloud::set_connected(on);
}
extern "C" JNIEXPORT void JNICALL Java_io_github_petexy_goldenfist_CloudNet_nativeIncoming(JNIEnv* env, jclass,
                                                                                            jbyteArray data) {
    if (!data) return;
    const jsize n = env->GetArrayLength(data);
    std::vector<uint8_t> b(static_cast<size_t>(n));
    env->GetByteArrayRegion(data, 0, n, reinterpret_cast<jbyte*>(b.data()));
    cafe::online::cloud::incoming(b);
}
extern "C" JNIEXPORT void JNICALL Java_io_github_petexy_goldenfist_CloudNet_nativeText(JNIEnv* env, jclass, jstring s) {
    cafe::online::cloud_line(text_of(env, s));
}
// The next line for the server, or null.
extern "C" JNIEXPORT jstring JNICALL Java_io_github_petexy_goldenfist_CloudNet_nativeOutgoingText(JNIEnv* env, jclass) {
    std::string line;
    if (!cafe::online::cloud::take_line(line)) return nullptr;
    return env->NewStringUTF(line.c_str());
}
// What to tell the player next, or null.
extern "C" JNIEXPORT jstring JNICALL Java_io_github_petexy_goldenfist_CloudNet_nativeNotice(JNIEnv* env, jclass) {
    std::string text;
    if (!cafe::online::cloud::take_notice(text)) return nullptr;
    return env->NewStringUTF(text.c_str());
}
// The datagrams queued for the relay (waits up to timeoutMs), or null; runs the server's tick.
extern "C" JNIEXPORT jbyteArray JNICALL Java_io_github_petexy_goldenfist_CloudNet_nativeOutgoing(JNIEnv* env, jclass,
                                                                                                 jint timeout_ms) {
    cafe::online::cloud_tick();
    std::vector<uint8_t> frames;
    if (!cafe::online::cloud::take_datagrams(frames, timeout_ms)) return nullptr;
    jbyteArray out = env->NewByteArray(static_cast<jsize>(frames.size()));
    if (out) env->SetByteArrayRegion(out, 0, static_cast<jsize>(frames.size()), reinterpret_cast<const jbyte*>(frames.data()));
    return out;
}
#endif
