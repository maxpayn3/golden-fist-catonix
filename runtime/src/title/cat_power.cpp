// (CATONIX) The channel's own cat: his power in the fight.
//
// Only numbers the title keeps anyway are touched, at places other added fighters use already:
//   strength, armour   title/roster.cpp scales a hit's damage as the title has worked it out (sub_03AE1704), and a throw's
//                      points as its move sets them (properties 0x8058 / 0x8059), by damage_percent
//   heal               while he drinks (a move of his by its name, own/moves.py), his health (+96) and what he can get
//                      back of it (+100) go up a little each frame, never past the most he had since the round began
//   floor              title/roster.cpp draws him up where a ball of his body would be under the floor: the donor's clips
//                      are a man's, and lying down his round body would sink. The fight's own numbers stay as they are
//
// In a match between two phones the first three are off, on both: he fights with his moves' own numbers there, as fair as
// his donor. (Both phones run the same fight; a heal or a stronger hit would be the same on both, but no fun.)
//
// TTT2_TRACE_CAT=1 logs his heals and his scaled hits.

#include "title/cat_power.h"

#include "title/roster.h"

#include "cafe/ppc_ops.h"

#include <cstdio>
#include <cstdlib>
#include <map>

namespace cafe::title::cat_power {
namespace {

constexpr uint32_t kPlayers = 0x1087FB60; // the four players (their structs)
constexpr uint32_t kHealth = 96, kHealthCeiling = 100; // 16 bits
constexpr uint32_t kFrame = 212, kMove = 280;

std::map<int, Power> g_powers; // by slot

struct Follow {
    int most = 0; // the most health since the round began
    Drink drink;
};
std::map<uint32_t, Follow> g_follow; // by player

bool trace() {
    static const bool on = std::getenv("TTT2_TRACE_CAT") != nullptr;
    return on;
}

const Power* power_of(uint32_t player) {
    if (player == 0 || g_powers.empty()) return nullptr;
    const auto it = g_powers.find(added_slot(player));
    return it == g_powers.end() ? nullptr : &it->second;
}

} // namespace

void configure(int slot, const Power& power) {
    if (power.any()) g_powers[slot] = power;
}

bool anybody() { return !g_powers.empty(); }

uint32_t damage_percent(uint32_t attacker, uint32_t victim) {
    if (g_powers.empty() || online_mode()) return 100;
    const uint32_t p = percent(power_of(attacker), power_of(victim));
    if (trace() && p != 100)
        std::fprintf(stderr, "ttt2: cat: %08X hits %08X for %u%% of its damage\n", attacker, victim, p);
    return p;
}

void situation() { g_follow.clear(); }

void fighters_frame(uint8_t* base) {
    if (g_powers.empty() || online_mode()) return;
    for (uint32_t i = 0; i < 4; ++i) {
        const uint32_t player = ppc::ld32(base, kPlayers + 4 * i);
        const Power* power = power_of(player);
        if (!power || power->heal.health <= 0) continue;
        Follow& f = g_follow[player];
        const int health = static_cast<int16_t>(ppc::ld16(base, player + kHealth));
        f.most = std::max(f.most, health);
        const uint32_t move = ppc::ld32(base, player + kMove), name = move ? ppc::ld32(base, move) : 0;
        const bool drinking = name != 0 && power->heal.move == reinterpret_cast<const char*>(base + name);
        const int gain = f.drink.step(power->heal, drinking, static_cast<int>(ppc::ld32(base, player + kFrame)));
        if (gain <= 0 || health <= 0) continue; // (no milk brings back a fighter who is out)
        const int now = std::min(health + gain, f.most);
        if (now <= health) continue;
        ppc::st16(base, player + kHealth, static_cast<uint16_t>(now));
        if (static_cast<int16_t>(ppc::ld16(base, player + kHealthCeiling)) < now)
            ppc::st16(base, player + kHealthCeiling, static_cast<uint16_t>(now));
        if (trace()) std::fprintf(stderr, "ttt2: cat: %08X drinks: health %d > %d\n", player, health, now);
    }
}

const std::vector<Ball>* floor_of_player(uint32_t player) {
    const Power* p = power_of(player);
    return p && !p->floor.empty() ? &p->floor : nullptr;
}

} // namespace cafe::title::cat_power
