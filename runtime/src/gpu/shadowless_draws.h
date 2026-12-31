#pragma once

// Draws a title wants to cast no shadow: polygons left out of the passes that make a shadow map. (CATONIX the cat's black
// line, title/black_line.h: a shell round his body that would lay the whole of him in its shadow.) The title registers
// them at start-up (null: none). The renderer tests, for each indexed draw, the index count first (a bit in `counts`),
// then the pass's colour targets, and only then asks `shadowless`. (Read on the renderer's thread; never changed once
// registered.)

#include <atomic>
#include <cstdint>
#include <vector>

namespace cafe::gpu {

struct ShadowlessDraws {
    std::vector<uint64_t> counts; // bit n: some such polygon has n indices
    // An indexed draw's indices (guest address) and their count: true when it draws such a polygon.
    bool (*shadowless)(uint32_t index_address, uint32_t count) = nullptr;

    bool counted(uint32_t count) const { return count / 64 < counts.size() && (counts[count / 64] >> (count % 64)) & 1; }
};

inline std::atomic<const ShadowlessDraws*> g_shadowless_draws{nullptr};
inline void set_shadowless_draws(const ShadowlessDraws* draws) { g_shadowless_draws.store(draws, std::memory_order_release); }
inline const ShadowlessDraws* shadowless_draws() { return g_shadowless_draws.load(std::memory_order_acquire); }

// Whether a pass writing so many colour targets makes a shadow map: TTT2 draws depth alone for nothing else. (A fight's
// frame in a player's game.log, `profile:`: each skinned polygon skinned, then all of them again without a colour target,
// then one quad of 1024 x 1024 that filters what they left, then the scene, which has its colours from its first draw.)
constexpr bool shadow_pass(uint32_t colours) { return colours == 0; }

} // namespace cafe::gpu
