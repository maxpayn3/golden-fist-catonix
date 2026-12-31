#pragma once

// (CATONIX) The channel's own cat in the fight: stronger than everybody (his hits harder, hits on him softer, milk that
// heals), and drawn on the floor, not in it (title/cat_power.cpp).

#include "title/cat_power_rules.h"

#include <cstdint>
#include <string_view>

namespace cafe::title::cat_power {

// The added fighter `slot` has this power and floor (character.ini `strength`, `armour`, `heal`, `floor`).
void configure(int slot, const Power& power);

// Whether any fighter has a power or a floor.
bool anybody();

// The percent of its damage a hit of `attacker`'s on `victim` does (100: as the title counts it; always so in a match
// between two phones).
uint32_t damage_percent(uint32_t attacker, uint32_t victim);

// The title's situation set-up (a round's start, Practice's position reset).
void situation();

// After the fighters' frame: the milk.
void fighters_frame(uint8_t* base);

// `player`'s balls that stay above the floor as he is drawn (cat_power_rules.h lift), or null.
const std::vector<Ball>* floor_of_player(uint32_t player);

} // namespace cafe::title::cat_power
