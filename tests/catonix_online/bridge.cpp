#include "os/nex_server.h"
#include <algorithm>
#include <cstdio>
#include <cstring>
extern "C" int nex_handle(int port, unsigned addr, int from_port, const unsigned char* d, int n, unsigned char* out, int cap) {
    std::vector<cafe::online::Datagram> r;
    cafe::online::handle((uint16_t)port, addr, (uint16_t)from_port, {d, (size_t)n}, r);
    int at = 0;
    for (auto& x : r) {
        if (at + 4 + (int)x.data.size() > cap) break;
        unsigned len = x.data.size();
        std::memcpy(out + at, &len, 4); std::memcpy(out + at + 4, x.data.data(), len); at += 4 + len;
    }
    return at;
}
extern "C" unsigned nex_pid() { return cafe::online::principal_id(); }
extern "C" void nex_password(char* out) { std::strcpy(out, cafe::online::nex_password().c_str()); }
extern "C" int nex_http(const char* method, const char* url, const unsigned char* body, int n, unsigned char* out,
                        int cap, int* status) {
    std::vector<uint8_t> response;
    int code = 0;
    if (!cafe::online::http(method, url, {body, (size_t)n}, code, response)) return -1;
    *status = code;
    const int k = (int)std::min<size_t>(response.size(), (size_t)cap);
    std::memcpy(out, response.data(), k);
    return k;
}
// (CATONIX) One NAT check request: its answer's 16 bytes, from where it comes; -1 when not answered.
extern "C" int nex_nat(unsigned to, int to_port, unsigned from, int from_port, const unsigned char* d, int n,
                       unsigned char* out, unsigned* from_address, int* answer_port) {
    std::vector<cafe::online::Datagram> r;
    if (!cafe::online::nat_check(to, (uint16_t)to_port, from, (uint16_t)from_port, {d, (size_t)n}, r) || r.empty())
        return -1;
    std::memcpy(out, r[0].data.data(), r[0].data.size());
    *from_address = r[0].from_address;
    *answer_port = r[0].from_port;
    return (int)r[0].data.size();
}
extern "C" unsigned nex_address_of(const char* host) { return cafe::online::address_of(host); }

// (CATONIX) Other phones: the datagrams network.cpp would deliver (kept here for the test), and the cloud link.
#include <deque>
#include <string>
namespace {
struct Delivered { unsigned from; int from_port, port; std::vector<uint8_t> data; };
std::deque<Delivered> g_delivered;
}
namespace cafe::online {
void deliver(uint32_t from, uint16_t from_port, uint16_t port, std::vector<uint8_t> data) {
    g_delivered.push_back({from, from_port, port, std::move(data)});
}
}
// One delivered datagram: its length (-1: none), its source and the port it is for.
extern "C" int nex_take_delivered(unsigned char* out, int cap, unsigned* from, int* from_port, int* port) {
    if (g_delivered.empty()) return -1;
    auto d = std::move(g_delivered.front());
    g_delivered.pop_front();
    *from = d.from; *from_port = d.from_port; *port = d.port;
    const int n = (int)std::min<size_t>(d.data.size(), (size_t)cap);
    std::memcpy(out, d.data.data(), n);
    return n;
}
extern "C" void nex_cloud_connected(int on) { cafe::online::cloud::set_connected(on != 0); }
extern "C" int nex_cloud_wanted() { return cafe::online::cloud_wanted(); }
extern "C" void nex_in_online(int on) { cafe::online::set_in_online(on != 0); }
extern "C" void nex_cloud_line(const char* line) { cafe::online::cloud_line(line); }
extern "C" void nex_cloud_tick() { cafe::online::cloud_tick(); }
extern "C" int nex_cloud_take_line(char* out, int cap) {
    std::string l;
    if (!cafe::online::cloud::take_line(l)) return -1;
    const int n = (int)std::min<size_t>(l.size(), (size_t)cap - 1);
    std::memcpy(out, l.data(), n); out[n] = 0;
    return n;
}
extern "C" int nex_cloud_take_frames(unsigned char* out, int cap) {
    std::vector<uint8_t> f;
    if (!cafe::online::cloud::take_datagrams(f, 0)) return -1;
    const int n = (int)std::min<size_t>(f.size(), (size_t)cap);
    std::memcpy(out, f.data(), n);
    return n;
}
extern "C" void nex_cloud_incoming(const unsigned char* d, int n) { cafe::online::cloud::incoming({d, (size_t)n}); }
extern "C" unsigned nex_local_address() { return cafe::online::local_address(); }
// A datagram this phone's game sends another phone (what network.cpp's route does for 10.79.x.y).
extern "C" void nex_cloud_send(unsigned dst, int src_port, int dst_port, const unsigned char* d, int n) {
    cafe::online::cloud::send_datagram(dst, (uint16_t)src_port, (uint16_t)dst_port, {d, (size_t)n});
}
// (CATONIX) The fighters each phone tells the other, the link straight between two phones, and what the player is told.
extern "C" void nex_set_fighters(const char* text) { cafe::online::set_fighters(text); }
extern "C" unsigned nex_opponent(char* name, char* fighters, int cap) {
    const auto o = cafe::online::opponent();
    std::snprintf(name, 32, "%s", o.name.c_str());
    std::snprintf(fighters, (size_t)cap, "%s", o.fighters.c_str());
    return o.vip;
}
extern "C" void nex_start_direct() { cafe::online::cloud::start_direct(false); }
extern "C" int nex_link(unsigned vip, int* ms) {
    const auto l = cafe::online::cloud::link(vip);
    *ms = l.ms;
    return l.direct;
}
extern "C" void nex_set_name(const char* name) { cafe::online::set_player_name(name); }
