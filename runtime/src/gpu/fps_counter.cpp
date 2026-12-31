#include "gpu/fps_counter.h"

#include <algorithm>
#include <cmath>
#include <string>

namespace cafe::gpu::fps_counter {
namespace {

// Strokes in a box 1 high and about 0.6 wide (x right, y down).
struct P {
    float x, y;
};
using Stroke = std::vector<P>;
struct Glyph {
    char c;
    std::vector<Stroke> strokes;
};

// clang-format off
const std::vector<Glyph>& glyphs() {
    static const std::vector<Glyph> g = {
        {'0', {{{0.30f, 0.05f}, {0.48f, 0.10f}, {0.58f, 0.30f}, {0.58f, 0.70f}, {0.48f, 0.90f}, {0.30f, 0.95f},
                {0.12f, 0.90f}, {0.02f, 0.70f}, {0.02f, 0.30f}, {0.12f, 0.10f}, {0.30f, 0.05f}}}},
        {'1', {{{0.12f, 0.22f}, {0.36f, 0.05f}, {0.36f, 0.95f}}}},
        {'2', {{{0.04f, 0.24f}, {0.14f, 0.09f}, {0.32f, 0.04f}, {0.50f, 0.09f}, {0.58f, 0.24f}, {0.54f, 0.42f},
                {0.04f, 0.95f}, {0.60f, 0.95f}}}},
        {'3', {{{0.06f, 0.06f}, {0.56f, 0.06f}, {0.28f, 0.42f}, {0.46f, 0.45f}, {0.58f, 0.58f}, {0.58f, 0.78f},
                {0.46f, 0.93f}, {0.28f, 0.96f}, {0.04f, 0.88f}}}},
        {'4', {{{0.46f, 0.95f}, {0.46f, 0.05f}, {0.02f, 0.68f}, {0.62f, 0.68f}}}},
        {'5', {{{0.56f, 0.05f}, {0.10f, 0.05f}, {0.06f, 0.45f}, {0.24f, 0.38f}, {0.42f, 0.40f}, {0.56f, 0.52f},
                {0.58f, 0.72f}, {0.48f, 0.90f}, {0.28f, 0.96f}, {0.04f, 0.88f}}}},
        {'6', {{{0.52f, 0.08f}, {0.34f, 0.04f}, {0.16f, 0.12f}, {0.05f, 0.35f}, {0.04f, 0.65f}, {0.12f, 0.88f},
                {0.30f, 0.96f}, {0.48f, 0.90f}, {0.58f, 0.72f}, {0.52f, 0.54f}, {0.34f, 0.46f}, {0.14f, 0.52f},
                {0.05f, 0.62f}}}},
        {'7', {{{0.02f, 0.05f}, {0.60f, 0.05f}, {0.22f, 0.95f}}}},
        {'8', {{{0.30f, 0.05f}, {0.48f, 0.10f}, {0.54f, 0.25f}, {0.46f, 0.40f}, {0.30f, 0.46f}, {0.14f, 0.40f},
                {0.06f, 0.25f}, {0.12f, 0.10f}, {0.30f, 0.05f}},
               {{0.30f, 0.46f}, {0.50f, 0.52f}, {0.58f, 0.70f}, {0.50f, 0.90f}, {0.30f, 0.96f}, {0.10f, 0.90f},
                {0.02f, 0.70f}, {0.10f, 0.52f}, {0.30f, 0.46f}}}},
        {'9', {{{0.55f, 0.38f}, {0.46f, 0.48f}, {0.28f, 0.54f}, {0.10f, 0.46f}, {0.04f, 0.28f}, {0.12f, 0.10f},
                {0.30f, 0.04f}, {0.48f, 0.10f}, {0.57f, 0.32f}, {0.56f, 0.62f}, {0.46f, 0.86f}, {0.26f, 0.96f},
                {0.08f, 0.92f}}}},
        {'F', {{{0.58f, 0.05f}, {0.10f, 0.05f}, {0.10f, 0.95f}}, {{0.10f, 0.48f}, {0.48f, 0.48f}}}},
        {'P', {{{0.10f, 0.95f}, {0.10f, 0.05f}, {0.40f, 0.05f}, {0.56f, 0.12f}, {0.62f, 0.27f}, {0.56f, 0.42f},
                {0.40f, 0.50f}, {0.10f, 0.50f}}}},
        {'S', {{{0.58f, 0.16f}, {0.46f, 0.06f}, {0.30f, 0.04f}, {0.13f, 0.10f}, {0.07f, 0.25f}, {0.15f, 0.40f},
                {0.32f, 0.48f}, {0.49f, 0.56f}, {0.59f, 0.70f}, {0.54f, 0.88f}, {0.37f, 0.96f}, {0.18f, 0.94f},
                {0.05f, 0.84f}}}},
    };
    return g;
}
// clang-format on

constexpr int kCellW = 72, kCellH = 100, kGlyphH = 76, kTop = 12, kLeft = 10;
constexpr float kLean = 0.14f;     // italic: the top leans right by this share of the height
constexpr float kStroke = 0.15f;   // the stroke's width, in heights
constexpr float kEdge = 5.0f;      // the dark edge round it, in atlas pixels

float segment_distance(float px, float py, P a, P b) {
    const float dx = b.x - a.x, dy = b.y - a.y, len = dx * dx + dy * dy;
    const float t = len > 0 ? std::clamp(((px - a.x) * dx + (py - a.y) * dy) / len, 0.0f, 1.0f) : 0.0f;
    return std::hypot(px - (a.x + t * dx), py - (a.y + t * dy));
}

int cell_of(char c) {
    const auto& g = glyphs();
    for (size_t i = 0; i < g.size(); ++i)
        if (g[i].c == c) return static_cast<int>(i);
    return -1;
}

} // namespace

std::shared_ptr<const overlay::Atlas> atlas() {
    static const std::shared_ptr<const overlay::Atlas> made = [] {
        auto a = std::make_shared<overlay::Atlas>();
        const auto& g = glyphs();
        const int cells = static_cast<int>(g.size()) + 1; // (the last: a white block)
        a->width = static_cast<uint32_t>(cells * kCellW);
        a->height = kCellH;
        a->pixels.assign(static_cast<size_t>(a->width) * a->height * 4, 0);
        for (int i = 0; i < static_cast<int>(g.size()); ++i) {
            for (int y = 0; y < kCellH; ++y) {
                for (int x = 0; x < kCellW; ++x) {
                    const float gy = (static_cast<float>(y) + 0.5f - kTop) / kGlyphH;
                    const float gx = (static_cast<float>(x) + 0.5f - kLeft) / kGlyphH - (1.0f - gy) * kLean;
                    float d = 1e9f;
                    for (const Stroke& s : g[static_cast<size_t>(i)].strokes)
                        for (size_t k = 0; k + 1 < s.size(); ++k) d = std::min(d, segment_distance(gx, gy, s[k], s[k + 1]));
                    const float px = d * kGlyphH - kStroke * kGlyphH / 2; // signed, in pixels: < 0 inside
                    const float fill = std::clamp(0.5f - px, 0.0f, 1.0f);
                    const float edge = std::clamp(0.5f - (px - kEdge), 0.0f, 1.0f);
                    // White over a dark edge (straight alpha).
                    const float alpha = std::max(fill, edge * 0.85f);
                    const float white = alpha > 0 ? fill / alpha : 0;
                    uint8_t* p = &a->pixels[(static_cast<size_t>(y) * a->width + static_cast<size_t>(i * kCellW + x)) * 4];
                    const uint8_t v = static_cast<uint8_t>(std::lround(white * 255));
                    p[0] = p[1] = p[2] = v;
                    p[3] = static_cast<uint8_t>(std::lround(std::min(alpha, 1.0f) * 255));
                }
            }
        }
        for (int y = 0; y < kCellH; ++y)
            for (int x = 0; x < kCellW; ++x) {
                uint8_t* p = &a->pixels[(static_cast<size_t>(y) * a->width + static_cast<size_t>((cells - 1) * kCellW + x)) * 4];
                p[0] = p[1] = p[2] = p[3] = 255;
            }
        return std::shared_ptr<const overlay::Atlas>(std::move(a));
    }();
    return made;
}

std::vector<overlay::Quad> quads(int fps, float aspect) {
    fps = std::clamp(fps, 0, 999);
    const auto& g = glyphs();
    const float cells = static_cast<float>(g.size()) + 1;
    // The overlay's x is stretched by aspect / (16/9) on a wider picture: letters narrower by as much.
    const float squeeze = aspect > 0 ? (16.0f / 9.0f) / aspect : 1.0f;
    constexpr float kH = 36;                                          // a cell's height, in the overlay's pixels
    const float cw = kH * kCellW / kCellH * squeeze;                  // a cell's width
    const float advance = kH * 0.62f * squeeze;                       // a character's step
    const std::string number = std::to_string(fps);
    const std::string label = "FPS";
    const float x0 = 10 * squeeze, y0 = 8;
    std::vector<overlay::Quad> out(2); // (the plate's two quads first: under the letters)
    const float bu0 = (cells - 1 + 0.25f) / cells, bu1 = (cells - 0.25f) / cells;
    float x = x0 + 12 * squeeze;
    const auto put = [&](char c, uint32_t colour, float step) {
        const int i = cell_of(c);
        if (i >= 0) {
            const float u0 = static_cast<float>(i) / cells, u1 = static_cast<float>(i + 1) / cells;
            out.push_back({x - 4 * squeeze, y0 - 2, x - 4 * squeeze + cw, y0 - 2 + kH, u0, 0, u1, 1, colour, colour, 0});
        }
        x += step;
    };
    for (char c : number) put(c, 0xFFFFFFFFu, advance);
    x += advance * 0.45f;
    for (char c : label) put(c, 0xFF5A68FFu, advance * 0.86f);
    // The plate: dark, a red edge on its left, round what was put.
    const float pw = x - x0 + 10 * squeeze, ph = kH * 0.86f;
    out[0] = {x0, y0, x0 + pw, y0 + ph, bu0, 0.25f, bu1, 0.75f, 0x0A0B0FB4u, 0x0A0B0FB4u, 0};
    out[1] = {x0, y0, x0 + 4 * squeeze, y0 + ph, bu0, 0.25f, bu1, 0.75f, 0xFF2A3DFFu, 0xFF2A3DFFu, 0};
    return out;
}

bool Meter::shown(double seconds) {
    if (start_ < 0) {
        start_ = seconds;
        frames_ = 0;
        return false;
    }
    ++frames_;
    const double span = seconds - start_;
    if (span < 0.5) return false;
    const int fps = static_cast<int>(std::lround(frames_ / span));
    start_ = seconds;
    frames_ = 0;
    const bool changed = fps != fps_;
    fps_ = fps;
    return changed;
}

} // namespace cafe::gpu::fps_counter
