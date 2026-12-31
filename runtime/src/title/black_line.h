#pragma once
// (CATONIX) The black line round the cat casts no shadow.
//
// His body has the black line of his logo: the same mesh a little larger (13 mm) with its triangles turned over, so that
// the culling of back faces leaves only its far side to be seen (tools/characters/ttt2char/own/body.py). A shadow map
// knows nothing of that: seen from the sun the shell lies over all of him, so in a fight his body stood in the line's
// shadow (grey in daylight, brown at sunset) where the title's own fighters, and Gon with the same material and no line,
// are lit; only what faces the sun squarely came through the shadow's bias. So the line's polygons are left out of the passes that make a shadow map
// (gpu/shadowless_draws.h); every other pass draws them as before.
//
// They are found in his model file, so a cat made before this needs no new pack: a polygon is a line when it has as many
// vertices as the one before it, each the same way out along that one's normal, by one distance of LEAST to MOST mm. Its
// place in the file is its place in the reduced model too (title/fighter_detail.h keeps every polygon in order).
#include "title/unblurred.h"

#include <bit>
#include <cmath>

namespace cafe::title::black_line {
constexpr float kLeast = 3, kMost = 40, kSlack = 0.05f; // mm (kSlack: a distance's share it may differ by)

namespace detail {
inline float float_at(const std::vector<uint8_t>& d, uint64_t offset) {
    uint32_t v = 0;
    unblurred::detail::get32(d, offset, v);
    return std::bit_cast<float>(v);
}

// A polygon's vertex-add records (NUD: 16 bytes position, 16 normal, ..; the skin after them), as the importer writes a
// fighter's: vertex types 0x11..0x13 alone.
struct Corners {
    uint64_t at = 0;
    uint32_t count = 0, stride = 0;
};
} // namespace detail

// The places (over all meshes, in the file's order) of a NUD's black lines.
inline std::vector<size_t> lines(const std::vector<uint8_t>& nud) {
    using unblurred::detail::get16, unblurred::detail::get32;
    std::vector<size_t> out;
    uint32_t magic = 0, meshes = 0, clumps[4] = {};
    if (!get32(nud, 0, magic) || magic != unblurred::kMagic || !get16(nud, 10, meshes)) return {};
    for (uint32_t i = 0; i < 4; ++i)
        if (!get32(nud, 16 + 4 * i, clumps[i])) return {};
    const uint64_t added = uint64_t{unblurred::kHeader} + clumps[0] + clumps[1] + clumps[2], end = added + clumps[3];
    if (end > nud.size()) return {};
    size_t place = 0;
    for (uint32_t k = 0; k < meshes; ++k) {
        const uint64_t record = unblurred::kHeader + uint64_t{unblurred::kRecord} * k;
        uint32_t polygons = 0, first = 0;
        if (!get16(nud, record + 42, polygons) || !get32(nud, record + 44, first)) return {};
        detail::Corners before;
        for (uint32_t j = 0; j < polygons; ++j, ++place) {
            const uint64_t polygon = first + uint64_t{unblurred::kRecord} * j;
            uint32_t offset = 0, count = 0, types = 0;
            if (!get32(nud, polygon + 8, offset) || !get16(nud, polygon + 12, count) || !get16(nud, polygon + 14, types)) return {};
            detail::Corners now;
            const uint32_t normals = types >> 8 & 0x0F, skin = types >> 8 & 0xF0;
            if (skin == 0x10 && normals >= 1 && normals <= 3) {
                now = {added + offset, count, (normals == 1 ? 32u : 64u) + 32u};
                if (now.at + uint64_t{now.count} * now.stride > end) return {};
            }
            bool line = now.count != 0 && now.count == before.count && now.stride == before.stride;
            float distance = 0;
            for (uint32_t v = 0; line && v < now.count; ++v) {
                float out_by = 0, off = 0;
                const uint64_t a = before.at + uint64_t{v} * before.stride, b = now.at + uint64_t{v} * now.stride;
                float gap[3], normal[3];
                for (int c = 0; c < 3; ++c) {
                    gap[c] = detail::float_at(nud, b + 4 * c) - detail::float_at(nud, a + 4 * c);
                    normal[c] = detail::float_at(nud, a + 16 + 4 * c);
                    out_by += gap[c] * normal[c];
                }
                for (int c = 0; c < 3; ++c) off = std::max(off, std::fabs(gap[c] - out_by * normal[c]));
                if (v == 0) distance = out_by;
                line = out_by >= kLeast && out_by <= kMost && std::fabs(out_by - distance) <= kSlack * distance && off <= kSlack * distance;
            }
            if (line) out.push_back(place);
            before = line ? detail::Corners{} : now;
        }
    }
    return out;
}

// The polygons (unblurred::polygons) of `drawn` at the places of the lines in `made`: `drawn` is `made` itself or its
// reduced model.
inline size_t add(unblurred::Polygons& to, const std::vector<uint8_t>& made, const std::vector<uint8_t>& drawn) {
    auto all = unblurred::polygons(drawn, {});
    if (all.size() != unblurred::polygons(made, {}).size()) return 0;
    for (const size_t place : lines(made))
        if (place < all.size()) all[place].first = true;
    return to.add(all);
}

} // namespace cafe::title::black_line
