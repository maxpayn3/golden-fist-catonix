// The launcher's outlined letters (launcher/ui/src/glyph_outline.h) with its own font: every letter's outline runs all
// the way round the letter. clang++ -std=c++20 -Ilauncher/ui/third_party -Ilauncher/ui/src tests/glyph_outline_test.cpp
// && ./a.out launcher/ui/fonts/Inter/InterDisplay-ExtraBoldItalic.otf [OUT.pgm]
#define STB_TRUETYPE_IMPLEMENTATION
#include "glyph_outline.h"

#include <cstdio>
#include <fstream>
#include <iterator>
#include <string>

int main(int argc, char** argv) {
    if (argc < 2) return 2;
    std::ifstream in(argv[1], std::ios::binary);
    const std::vector<unsigned char> data((std::istreambuf_iterator<char>(in)), {});
    stbtt_fontinfo font;
    if (data.empty() || !stbtt_InitFont(&font, data.data(), 0)) return 2;
    const float px = 60, s = stbtt_ScaleForMappingEmToPixels(&font, px), width = 2.4f;
    bool ok = true;
    for (char c = 'A'; c <= 'Z'; ++c) {
        const int g = stbtt_FindGlyphIndex(&font, c);
        const auto o = ttt2::ui::glyph_outline(font, g, s, width);
        // The filled letter's edge pixels: each must be near drawn outline.
        int w, h, x, y;
        unsigned char* fill = stbtt_GetGlyphBitmap(&font, s, s, g, &w, &h, &x, &y);
        int edge = 0, drawn = 0;
        const auto full = [&](int i, int j) { return i >= 0 && j >= 0 && i < w && j < h && fill[j * w + i] > 127; };
        for (int j = 0; j < h; ++j)
            for (int i = 0; i < w; ++i) {
                if (!full(i, j) || (full(i - 1, j) && full(i + 1, j) && full(i, j - 1) && full(i, j + 1))) continue;
                ++edge;
                const int ox = i + x - o.x, oy = j + y - o.y;
                drawn += ox >= 0 && oy >= 0 && ox < o.w && oy < o.h && o.coverage[oy * o.w + ox] > 100;
            }
        stbtt_FreeBitmap(fill, nullptr);
        if (drawn != edge || edge < 40) std::printf("%c: %d of %d edge pixels drawn FAILED\n", c, drawn, edge), ok = false;
    }
    if (argc > 2) { // a picture of a word
        const std::string word = "GUN JACK LUCKY CHLOE";
        const int W = 1100, H = 80;
        std::vector<unsigned char> page(W * H, 0);
        float pen = 10;
        for (const char c : word) {
            const int g = stbtt_FindGlyphIndex(&font, c);
            const auto o = ttt2::ui::glyph_outline(font, g, s, width);
            for (int j = 0; j < o.h; ++j)
                for (int i = 0; i < o.w; ++i) {
                    const int X = static_cast<int>(pen) + o.x + i, Y = 62 + o.y + j;
                    if (X >= 0 && X < W && Y >= 0 && Y < H) page[Y * W + X] = std::max(page[Y * W + X], o.coverage[j * o.w + i]);
                }
            int advance, bearing;
            stbtt_GetGlyphHMetrics(&font, g, &advance, &bearing);
            pen += static_cast<float>(advance) * s + 6;
        }
        std::ofstream out(argv[2], std::ios::binary);
        out << "P5 " << W << " " << H << " 255\n";
        out.write(reinterpret_cast<const char*>(page.data()), static_cast<std::streamsize>(page.size()));
    }
    std::printf(ok ? "outlined letters: ALL OK\n" : "outlined letters: FAILED\n");
    return ok ? 0 : 1;
}
