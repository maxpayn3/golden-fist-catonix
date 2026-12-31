#pragma once
// (CATONIX) CATONIX online: a phone to phone link beside the relay (the Tekken 6 port's direct.cpp, with this game's
// control port and marks; only for Linux and Android). The two phones tell each other their addresses through the
// relay, open their routers for one another (UDP hole punching, over IPv4, IPv6 or the same Wi-Fi) and then send the
// game's datagrams straight across. Every datagram is numbered; a packet also carries the few before it, so a lost one
// comes again with the next. The relay carries them whenever the link is not there or goes quiet, and a phone with an
// older version, which never answers the offer, is reached through the relay as before.
#include <cstddef>
#include <cstdint>
#include <functional>
#include <string>
#include <vector>

namespace cafe::online::direct {

// control frames travel over the relay to this port, which no game socket has (the game's are above 49151); older
// versions leave them unread
constexpr uint16_t kControlPort = 0x0CA7;

struct Host {
    // a frame for the relay: to a peer's control port
    std::function<void(uint32_t vip, const std::vector<uint8_t>& control)> relay;
    // a datagram of the game's from a peer, once each
    std::function<void(uint32_t vip, uint16_t src_port, uint16_t dst_port, const uint8_t* data, size_t len)> deliver;
    std::function<void(const std::string&)> log;
    // the answer to a probe: this phone hosts a session and its game runs
    std::function<bool()> hosting;
};

struct Config {
    bool direct = true;  // off: numbered datagrams over the relay alone
    std::vector<std::string> stun = {"stun.cloudflare.com:3478", "stun.l.google.com:19302"};
};

void Start(const Host& host, const Config& config);
void Stop();

// this phone joins a session of that one: the link is made before the first datagram
void Meet(uint32_t vip);
// the game's datagram to a peer; false when the caller sends it over the relay as it is (an older version there)
bool Send(uint32_t vip, uint16_t dst_port, uint16_t src_port, const uint8_t* data, size_t len);
// a frame that came to the control port
void OnControl(uint32_t vip, const uint8_t* data, size_t len);
// the network changed or the relay came back: addresses are asked for and offered again
void Refresh();

// asks each phone over the relay whether it hosts now; ms until its answer, -1 without one. Returns once all answered,
// or after wait_ms, or a little after the first answers
std::vector<int> Probe(const std::vector<uint32_t>& vips, int wait_ms);

struct Stats {
    bool modern = false;    // the peer has this version's link
    bool direct = false;    // the link carries the game now
    std::string path;       // its kind, for the log
    int rtt = -1;           // ms over the link
    int relay_rtt = -1;     // ms over the relay
    uint64_t sent = 0;
    uint64_t received = 0;
    uint64_t recovered = 0;  // came with a later packet
    uint64_t doubles = 0;    // dropped, had come already
    uint64_t missing = 0;    // numbers that never came
    int longest_gap = 0;     // ms between two datagrams since the last call
};
Stats Of(uint32_t vip);

}  // namespace cafe::online::direct
