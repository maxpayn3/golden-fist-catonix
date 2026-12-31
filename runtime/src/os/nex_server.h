// (CATONIX) The game's online server, inside the app.
//
// The game's own online code (Nintendo's NEX 3.0.1, linked into the title: game server ID 0x10100600, access key
// 0f037f64) talks PRUDP over UDP to an authentication server and a secure server. With TTT2_ONLINE=1 the runtime's
// sockets (network.cpp) are a virtual network, and the datagrams it sends to kServerAddress reach this server
// directly, in the calling thread: nothing leaves the phone for them.
//
// Stage 1 (docs/CATONIX_ONLINE.md): login (ticket granting), the secure connection and its registration, NAT
// traversal answered as done; every other call is logged with its protocol, method and body and answered
// Core::NotImplemented, so that a test's log shows what the game asks for next.
//
// Ported from kinnay's NintendoClients (MIT License, Copyright (c) 2017 Yannik Marchand): PRUDP v1, its payload
// encryption, Kerberos and the RMC message format. Not from Pretendo's or Protarium's servers (AGPL-3), which were
// only read for which protocols this title uses.

#pragma once

#include <cstdint>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace cafe::online {

// The server's place on the virtual network: 10.79.0.1, the authentication server on kAuthPort, the secure server
// on kSecurePort (host byte order).
constexpr uint32_t kServerAddress = 0x0A4F0001;
constexpr uint16_t kAuthPort = 60000;
constexpr uint16_t kSecurePort = 60001;

// (CATONIX) Nintendo's NAT check servers, as the game looks them up: nncs1.app.nintendowifi.net (kServerAddress)
// and nncs2.app.nintendowifi.net (kNatAddress2), each on kNatPort and kNatPort2 (UDP).
constexpr uint32_t kNatAddress2 = 0x0A4F0002;
constexpr uint16_t kNatPort = 10025, kNatPort2 = 10125;
// The virtual network's address of a host name the game looks up (gethostbyname), or 0 when it has none.
uint32_t address_of(std::string_view host);

// TTT2_ONLINE=1: the launcher's Online switch.
bool enabled();
// This phone's player: a stable principal ID (kept in the game's data folder), its NEX password (what
// nn::act::AcquireNexServiceToken gives the game) and its address on the virtual network (10.79.x.y).
uint32_t principal_id();
std::string nex_password();
uint32_t local_address();
// The name other players see (game.ini's player_name).
std::string player_name();
void set_player_name(const std::string& name);

// "online: ..." in the game's log.
void log(const char* format, ...)
#if defined(__GNUC__)
    __attribute__((format(printf, 1, 2)))
#endif
    ;

struct Datagram {
    std::vector<uint8_t> data;
    uint32_t from_address = 0; // (CATONIX) where it comes from, when not where the game sent its datagram
    uint16_t from_port = 0;
};

// (CATONIX) A NAT check request (16 bytes: type, external port, external address, the server's address; big-endian)
// sent to to_address:to_port; its answer, from the address and port the type asks for, appended to `replies`. The
// virtual network has no NAT: the game's own address and port are its external ones.
bool nat_check(uint32_t to_address, uint16_t to_port, uint32_t from_address, uint16_t from_port,
               std::span<const uint8_t> data, std::vector<Datagram>& replies);

// One datagram from the game (from from_address:from_port to kServerAddress:port); the server's answers, each a
// datagram from kServerAddress:port back to the game, are appended to `replies`.
void handle(uint16_t port, uint32_t from_address, uint16_t from_port, std::span<const uint8_t> data,
            std::vector<Datagram>& replies);

// The in-app DataStore's objects over HTTP, as the game's nlibcurl transfers reach them (network.cpp): a URL of the
// server's own (http://10.79.0.1:kObjectPort/datastore/ID) is answered here; false for any other URL. An upload
// (POST or PUT, `body` its bytes) stores the object's data, a GET gives it back in `response`.
constexpr uint16_t kObjectPort = 60002;
bool http(const std::string& method, const std::string& url, std::span<const uint8_t> body, int& status,
          std::vector<uint8_t>& response);


// ---------------------------------------------------------------- (CATONIX) other phones: CATONIX Online
// The app's CloudNet (Java) keeps one WebSocket to the CATONIX Online server (the ttt2-online Worker, /wiiu/net) while
// the player is in the game's Online (cloud_wanted):
// the rooms other phones host are found there, and the game's datagrams to other phones (10.79.x.y) travel through
// it. cloud.cpp is the native side of that connection.
namespace cloud {
bool connected();
// A connection count: it grows each time the server is reached again (rooms are published again then).
unsigned generation();
void set_connected(bool on);
// A line to the server (words split by spaces).
void send_text(std::string line);
// A datagram from this phone's src_port to another phone's dst:dst_port, sent through the server's relay.
void send_datagram(uint32_t dst, uint16_t src_port, uint16_t dst_port, std::span<const uint8_t> data);
// The server's relayed datagrams for this phone (each [u16 length][from address][to port][from port][payload]).
void incoming(std::span<const uint8_t> frames);
// What goes to the server next: a line (true), or the datagrams queued (true; waits up to wait_ms for some).
bool take_line(std::string& line);
bool take_datagrams(std::vector<uint8_t>& frames, int wait_ms);
// The link straight to another phone, beside the relay (direct.h): ready to be made; made with this phone, whose room
// was joined or who joined this one's; and how it is (ms: there and back; -1: not known). ask_addresses: false in
// tests on one computer.
void start_direct(bool ask_addresses);
void meet(uint32_t vip);
struct Link {
    bool direct = false;
    int ms = -1;
};
Link link(uint32_t vip);
// A line the player sees for a few seconds (the app's toast).
void notice(std::string text);
bool take_notice(std::string& text);
} // namespace cloud

// Another phone's address on the virtual network (10.79.x.y, not the server's, not this phone's).
bool is_remote(uint32_t address);
// network.cpp: a datagram from another phone (from_address:from_port) for this phone's socket on `port`.
void deliver(uint32_t from_address, uint16_t from_port, uint16_t port, std::vector<uint8_t> data);
// nex_server.cpp: a line from the server ("found ...", "from ...") and the regular tick (a search that waited too
// long ends in a room of the game's own).
void cloud_line(const std::string& line);
void cloud_tick();
// Whether the app's connection to the server is wanted: from the title's first online mode on (set_in_online, from
// title/roster.cpp: its fighter select comes half a minute before the first search), while there is a search or a room,
// and a minute after. The app asks several times a second (CloudNet.java), which is a tick too; until it has asked, a
// search without a connection does not wait for one. cloud_open: the last answer.
void set_in_online(bool on);
bool cloud_wanted();
bool cloud_open();

// The other phones in this phone's room, and what each says of its fighters (title/online_match.h makes and reads the
// text: words of [a-z0-9:,-]). set_fighters: this phone's own, told to them now, whenever it changes and as they come.
void set_fighters(const std::string& text);
struct Opponent {
    uint32_t vip = 0;       // 0: nobody, or more than one
    std::string name;
    std::string fighters;   // empty: not told yet, or a version that does not
    unsigned meeting = 0;   // grows with each phone met
};
Opponent opponent();

} // namespace cafe::online
