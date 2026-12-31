#pragma once

// (CATONIX) A glyph drawn as its outline: every pixel by its distance to the glyph's contours (tests/glyph_outline_test.cpp).
// stb_truetype's own distance fields (stbtt_GetGlyphSDF) know lines and TrueType's curves, not the cubic ones of an
// OpenType font (Inter's .otf): the curves were left out, "JACK" lost most of its J and C.

#include <stb_truetype.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

namespace ttt2::ui {

struct GlyphOutline {
    std::vector<std::uint8_t> coverage; // w x h
    int w = 0, h = 0, x = 0, y = 0;     // (x, y: from the pen position and the baseline, in pixels)
};

inline GlyphOutline glyph_outline(const stbtt_fontinfo& font, int glyph, float scale, float width) {
    GlyphOutline out;
    int x0, y0, x1, y1;
    stbtt_GetGlyphBitmapBox(&font, glyph, scale, scale, &x0, &y0, &x1, &y1);
    if (x0 == x1 || y0 == y1) return out;
    const int pad = static_cast<int>(std::ceil(width)) + 2;
    out.x = x0 - pad, out.y = y0 - pad;
    out.w = x1 - x0 + 2 * pad, out.h = y1 - y0 + 2 * pad;

    // The contours as short lines, in the picture's pixels (y down).
    struct Point {
        float x, y;
    };
    struct Line {
        Point a, b;
    };
    std::vector<Line> lines;
    stbtt_vertex* v = nullptr;
    const int n = stbtt_GetGlyphShape(&font, glyph, &v);
    const auto at = [&](float x, float y) {
        return Point{x * scale - static_cast<float>(out.x), -y * scale - static_cast<float>(out.y)};
    };
    Point start{}, pen{};
    const auto line_to = [&](Point p) {
        lines.push_back({pen, p});
        pen = p;
    };
    const auto close = [&] {
        if (pen.x != start.x || pen.y != start.y) line_to(start);
    };
    constexpr int kSteps = 12;
    for (int i = 0; i < n; ++i) {
        const Point to = at(v[i].x, v[i].y), c = at(v[i].cx, v[i].cy), c1 = at(v[i].cx1, v[i].cy1), from = pen;
        switch (v[i].type) {
        case STBTT_vmove:
            if (i) close();
            start = pen = to;
            break;
        case STBTT_vline: line_to(to); break;
        case STBTT_vcurve:
            for (int k = 1; k <= kSteps; ++k) {
                const float t = static_cast<float>(k) / kSteps, u = 1 - t;
                line_to({u * u * from.x + 2 * u * t * c.x + t * t * to.x, u * u * from.y + 2 * u * t * c.y + t * t * to.y});
            }
            break;
        case STBTT_vcubic:
            for (int k = 1; k <= kSteps; ++k) {
                const float t = static_cast<float>(k) / kSteps, u = 1 - t;
                const float a = u * u * u, b = 3 * u * u * t, d = 3 * u * t * t, e = t * t * t;
                line_to({a * from.x + b * c.x + d * c1.x + e * to.x, a * from.y + b * c.y + d * c1.y + e * to.y});
            }
            break;
        }
    }
    if (n) close();
    stbtt_FreeShape(&font, v);

    // (Only the pixels near each line are looked at.)
    const float reach = width / 2 + 1;
    std::vector<float> nearest(static_cast<std::size_t>(out.w) * out.h, reach * reach);
    for (const Line& l : lines) {
        const float dx = l.b.x - l.a.x, dy = l.b.y - l.a.y, length = dx * dx + dy * dy;
        const int left = std::max(0, static_cast<int>(std::floor(std::min(l.a.x, l.b.x) - reach)));
        const int right = std::min(out.w - 1, static_cast<int>(std::ceil(std::max(l.a.x, l.b.x) + reach)));
        const int top = std::max(0, static_cast<int>(std::floor(std::min(l.a.y, l.b.y) - reach)));
        const int bottom = std::min(out.h - 1, static_cast<int>(std::ceil(std::max(l.a.y, l.b.y) + reach)));
        for (int y = top; y <= bottom; ++y) {
            for (int x = left; x <= right; ++x) {
                const float px = static_cast<float>(x) + .5f - l.a.x, py = static_cast<float>(y) + .5f - l.a.y;
                const float t = length > 0 ? std::clamp((px * dx + py * dy) / length, 0.f, 1.f) : 0.f;
                const float ex = px - t * dx, ey = py - t * dy;
                float& d = nearest[static_cast<std::size_t>(y) * out.w + x];
                d = std::min(d, ex * ex + ey * ey);
            }
        }
    }
    out.coverage.resize(nearest.size());
    for (std::size_t i = 0; i < nearest.size(); ++i) {
        const float c = std::clamp(width / 2 + .5f - std::sqrt(nearest[i]), 0.f, 1.f);
        out.coverage[i] = static_cast<std::uint8_t>(std::lround(255 * c));
    }
    return out;
}

} // namespace ttt2::ui
