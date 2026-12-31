// (CATONIX) gpu/vulkan/picture_scale.h against made-up GPUs: a session of menus and fights, each screen with a cost
// that goes by its pixels and one that does not.
#include "gpu/vulkan/picture_scale.h"

#include <algorithm>
#include <cstdio>
#include <deque>
#include <vector>

using cafe::gpu::vk::PictureScale;

namespace {
int failures = 0;
struct Screen {
    const char* name;
    double pixels, fixed; // ms at scale 1, and what goes by nothing
    double seconds;
};
struct Seen {
    float last;
    double slow;     // seconds a frame took over 20 ms
    double last_ms;
    int changes;
};
std::vector<Seen> play(PictureScale& p, const std::vector<Screen>& screens) {
    std::vector<Seen> out;
    double now = 0;
    std::deque<double> known;
    for (const Screen& s : screens) {
        Seen seen{p.scale(), 0, 0, 0};
        for (const double end = now + s.seconds; now < end;) {
            const double ms = s.fixed + s.pixels * p.scale() * p.scale();
            now += std::max(16.7, ms) / 1000;
            if (ms > 20) seen.slow += ms / 1000;
            seen.last_ms = ms;
            known.push_back(ms); // measured three frames later
            if (known.size() <= 3) continue;
            if (p.took(now, known.front(), 1)) ++seen.changes;
            known.pop_front();
        }
        seen.last = p.scale();
        out.push_back(seen);
    }
    return out;
}
void check(const char* what, bool ok) {
    std::printf("%-86s %s\n", what, ok ? "ok" : "WRONG");
    failures += !ok;
}
} // namespace

int main() {
    // The vivo I2403's log: 36 ms at scale 2 and 26 at 1.5 in practice, 57 ms as the fight came up, 9 ms in menus.
    const Screen menu{"menu", 1.8, 2, 20}, practice{"practice", 6.6, 9, 30}, fight{"fight", 7.4, 8, 60};
    {
        PictureScale p(2.0f, true);
        const auto s = play(p, {menu, practice, menu, fight, menu, fight});
        for (const Seen& x : s) std::printf("   scale %g, %.1f ms, %.2f s over 20 ms, %d changes\n", x.last, x.last_ms, x.slow, x.changes);
        check("a weak GPU: the menu before the first heavy screen at the chosen scale", s[0].last == 2.0f);
        check("practice goes down as far as it takes, within a second", s[1].last == 1.0f && s[1].slow < 1.0);
        check("a menu after it does not go back to what the GPU cannot do", s[2].last < 2.0f && s[2].changes <= 1);
        check("so the fights begin at their own scale: never over 20 ms", s[3].slow == 0 && s[5].slow == 0);
        check("and nothing changes any more", s[4].changes == 0 && s[5].changes == 0);
    }
    {
        PictureScale p(1.5f, true);
        const auto s = play(p, {{"menu", 2, 2, 20}, {"heavy menu", 6.2, 3, 20}, {"menu", 2, 2, 20}, {"fight", 4, 3, 60}});
        check("just over (17 ms): one step down there", s[1].last == 1.0f);
        check("and back up on a light screen", s[2].last == 1.5f && s[3].last == 1.5f);
    }
    {
        PictureScale p(2.0f, true);
        const auto s = play(p, {menu, {"fight", 2.5, 3, 120}, menu});
        check("a fast GPU keeps the chosen scale", s[0].changes + s[1].changes + s[2].changes == 0);
    }
    {
        PictureScale p(1.0f, true);
        const auto s = play(p, {menu, {"fight", 16, 4, 30}});
        check("1280x720 with 20 ms keeps its picture (frames are spared for it)", s[1].last == 1.0f);
        PictureScale q(1.0f, true);
        check("with 34 ms it goes to 960x540", play(q, {menu, {"fight", 28, 6, 30}})[1].last == 0.75f);
        PictureScale r(1.0f, false);
        check("on a computer it stays", play(r, {menu, {"fight", 28, 6, 30}})[1].last == 1.0f);
    }
    {
        PictureScale p(4.0f, true);
        const auto s = play(p, {{"fight", 9, 10, 30}});
        check("from 4 to 1 in one go", s[0].last == 1.0f && s[0].changes == 1 && s[0].slow < 1.8);
    }
    std::printf(failures ? "picture scale: %d WRONG\n" : "picture scale: ALL OK\n", failures);
    return failures != 0;
}
