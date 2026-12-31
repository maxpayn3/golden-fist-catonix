#pragma once

// (CATONIX) The rules of the channel's own cat, without the game (tests/cat_power_test.cpp): what his character.ini
// says of his power and his floor, and the sums made with it. title/cat_power.cpp does them in the fight.

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <sstream>
#include <string>
#include <string_view>
#include <vector>

namespace cafe::title::cat_power {

// `heal = <move>:<first frame>:<last>:<health>`: that much health over those frames of that move.
struct Heal {
    std::string move;
    int first = 0, last = 0, health = 0;
};

// `floor = <bone>:<x>,<y>,<z>:<radius> ...`: balls on his bones (a skeleton index; the place in the bone's own axes, mm)
// that must not be drawn below the floor.
struct Ball {
    uint32_t bone = 0;
    float at[3] = {};
    float radius = 0;
};

struct Power {
    float strength = 1; // `strength`: his hits do so many times their damage
    float armour = 1;   // `armour`: what hits him does so much of its own
    Heal heal;
    std::vector<Ball> floor;
    bool any() const { return strength != 1 || armour != 1 || heal.health > 0 || !floor.empty(); }
};

inline float factor(std::string_view text) { // 0.05 .. 20, else 1
    const float v = std::strtof(std::string(text).c_str(), nullptr);
    return std::isfinite(v) && v >= 0.05f && v <= 20 ? v : 1;
}

inline Heal heal_of(const std::string& text) {
    std::istringstream in(text);
    std::string move, first, last, health;
    std::getline(in, move, ':') && std::getline(in, first, ':') && std::getline(in, last, ':') && std::getline(in, health, ':');
    const Heal h{move, std::atoi(first.c_str()), std::atoi(last.c_str()), std::atoi(health.c_str())};
    return h.move.empty() || h.first < 1 || h.last < h.first || h.last > 10000 || h.health < 1 || h.health > 1000 ? Heal{} : h;
}

inline std::vector<Ball> floor_of(const std::string& text) {
    std::vector<Ball> out;
    std::istringstream in(text);
    for (std::string item; in >> item && out.size() < 64;) {
        Ball b;
        unsigned bone = 0;
        char c1 = 0, c2 = 0, c3 = 0, c4 = 0;
        std::istringstream one(item);
        if (!(one >> bone >> c1 >> b.at[0] >> c2 >> b.at[1] >> c3 >> b.at[2] >> c4 >> b.radius)) continue;
        if (c1 != ':' || c2 != ',' || c3 != ',' || c4 != ':' || bone > 1023 || !(b.radius > 0 && b.radius < 2000)) continue;
        b.bone = bone;
        out.push_back(b);
    }
    return out;
}

// The percent of a hit's damage left: the attacker's strength times the victim's armour.
inline uint32_t percent(const Power* attacker, const Power* victim) {
    const float k = (attacker ? attacker->strength : 1) * (victim ? victim->armour : 1);
    return static_cast<uint32_t>(std::lround(std::clamp(k, 0.01f, 100.f) * 100));
}

// The health a drink has given up to `frame` of its move.
inline int healed(const Heal& h, int frame) {
    if (h.health <= 0 || frame < h.first) return 0;
    return h.health * (std::min(frame, h.last) - h.first + 1) / (h.last - h.first + 1);
}

// Follows one fighter's drink: the health to give on this frame, each frame's share once (a frame held by hit stop or
// a pause gives nothing more), a new drink from the start.
struct Drink {
    int frame = 0; // the drink's last frame seen (0: not drinking)
    int step(const Heal& h, bool drinking, int now) {
        if (!drinking) {
            frame = 0;
            return 0;
        }
        if (now < frame) frame = 0;
        const int gain = healed(h, now) - healed(h, frame);
        frame = now;
        return gain;
    }
};

constexpr float kMostLift = 700; // mm

// How far up a fighter is drawn: the deepest of his balls' bottoms under the floor. height(bone, at): the height of a
// place in a bone's axes.
template <typename Height>
float lift(const std::vector<Ball>& balls, Height&& height) {
    float deepest = 0;
    for (const Ball& b : balls) {
        const float h = height(b.bone, b.at);
        if (std::isfinite(h)) deepest = std::max(deepest, b.radius - h);
    }
    return std::min(deepest, kMostLift);
}

} // namespace cafe::title::cat_power
