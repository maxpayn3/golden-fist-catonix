#pragma once

// (CATONIX) Which member of a team a big portrait of the select screen is for (title/roster.cpp, sub_06F046D4).
//
// The screen's cursors ask for both members' UI positions first and set their pictures after. Every added fighter has
// Paul's position, 0, so when both members are added fighters the question alone does not say whose portrait is set:
// both showed the one asked about last. Seen where the screen opens with the opponents' team already there (arcade
// after a lost fight): Geese and Julia both with Julia's face, their names right.
//
// What says it: the place on the screen the portrait goes to, which is one member's always. It is learnt whenever the
// two positions differ (any TTT2 fighter in the team). Until it is known: the first member's portrait is set first, and
// a member's only when its position changed.

#include <array>
#include <cstdint>

class SelectPortraits {
public:
    // A player's turn in the cursors' function, when both positions are known: `changed`: whether the position kept
    // for the member is another (its pictures will be set).
    void turn(uint32_t player, std::array<uint32_t, 2> positions, std::array<bool, 2> changed) {
        open_ = player < 2;
        player_ = player;
        positions_ = positions;
        changed_ = changed;
        first_ = kNone;
        calls_ = 0;
    }
    void close() { open_ = false; }

    // The member (0, 1) the portrait set at `place` with `position` is for, or -1 when that cannot be told here.
    int member(uint32_t player, uint32_t place, uint32_t position) {
        if (!open_ || player != player_ || place >= kPlaces) return -1;
        const bool is[2] = {positions_[0] == position, positions_[1] == position};
        if (!is[0] && !is[1]) return -1;
        uint8_t& known = places_[player][place];
        const uint32_t call = calls_++;
        if (first_ == kNone) first_ = place;
        if (is[0] != is[1]) {
            const int m = is[0] ? 0 : 1;
            const uint8_t bit = static_cast<uint8_t>(1 << m);
            known |= bit; // (both bits: a place that is not one member's alone, which says nothing)
            return m;
        }
        if (known == 1) return 0;
        if (known == 2) return 1;
        if (changed_[0] != changed_[1]) return changed_[0] ? 0 : 1;
        if (known == 3) return call == 0 ? 0 : 1;
        return place == first_ ? 0 : 1;
    }

private:
    static constexpr uint32_t kPlaces = 16, kNone = ~0u;
    bool open_ = false;
    uint32_t player_ = 0, first_ = kNone, calls_ = 0;
    std::array<uint32_t, 2> positions_{};
    std::array<bool, 2> changed_{};
    uint8_t places_[2][kPlaces]{};
};
