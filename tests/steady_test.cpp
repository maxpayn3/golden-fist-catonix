// (CATONIX) gpu/vulkan/steady.h on made-up frames: how much of the scene the spared frames still draw.
#include "gpu/vulkan/steady.h"

#include <cstdio>
#include <functional>
#include <memory>
#include <vector>

using namespace cafe::gpu::vk;

namespace {
int failures = 0;
struct Target {
    uint32_t address, pitch, height, format;
    bool depth;
    uint64_t touched_frame = UINT64_MAX - 1;
    uint32_t steady = 0;
    uint64_t drawn = 0; // the last frame that drew it, not spared
};
struct Result { double kept; uint64_t oldest; };

// Every other frame spared; the scene's width by `width(frame)`. Of the spared frames, how many drew the scene; and the
// oldest the scene's content was when the frame after read it.
Result run(const std::function<uint32_t(uint64_t)>& width, bool old_way) {
    std::vector<std::unique_ptr<Target>> targets;
    const auto find = [&](uint32_t pitch) -> Target& {
        for (auto& t : targets) if (t->pitch == pitch) return *t;
        targets.push_back(std::make_unique<Target>(Target{0xF4E3F800, pitch, 720, 0x1A, false}));
        return *targets.back();
    };
    uint64_t spared = 0, kept = 0, oldest = 0;
    for (uint64_t f = 100; f < 6100; ++f) {
        Target& t = find(width(f));
        bool switched = false;
        if (old_way) {
            t.steady = t.touched_frame + 1 == f ? t.steady + 1 : 0;
            t.touched_frame = f;
        } else {
            switched = follow_target(t, targets, f);
        }
        const bool spare = f % 2 == 0;
        const bool draws = !spare || switched || t.steady < kSteady;
        if (draws) t.drawn = f;
        if (f > 200) {
            spared += spare;
            kept += spare && draws;
            oldest = std::max(oldest, f - t.drawn);
        }
    }
    return {double(kept) / spared, oldest};
}

void check(const char* what, const std::function<uint32_t(uint64_t)>& width, double most, uint64_t oldest) {
    const Result was = run(width, true), is = run(width, false);
    const bool ok = is.kept <= most && is.oldest <= oldest;
    std::printf("%-46s spared frames that draw the scene %3.0f%% -> %3.0f%%, at most %llu frames old %s\n", what,
                100 * was.kept, 100 * is.kept, static_cast<unsigned long long>(is.oldest), ok ? "" : "WRONG");
    failures += !ok;
}
} // namespace

int main() {
    check("one width", [](uint64_t) { return 1280u; }, 0, 1);
    check("a change a second", [](uint64_t f) { return f / 60 % 2 ? 960u : 1280u; }, 0.04, 1);
    check("a change every 15 frames", [](uint64_t f) { return f / 15 % 2 ? 960u : 1280u; }, 0.08, 1);
    check("a change every 7 frames, three widths", [](uint64_t f) { return 800u + 160u * (f / 7 % 3); }, 0.16, 1);
    check("another width each frame: drawn, never stale", [](uint64_t f) { return f % 2 ? 960u : 1280u; }, 1, 0);

    // What is not the same picture at another width stays apart: a picture made once is never spared.
    {
        std::vector<std::unique_ptr<Target>> targets;
        targets.push_back(std::make_unique<Target>(Target{0x1000, 1280, 720, 0x1A, false, 99, 500}));
        for (Target other : {Target{0x2000, 960, 720, 0x1A, false}, Target{0x1000, 960, 360, 0x1A, false},
                             Target{0x1000, 960, 720, 0x11, false}, Target{0x1000, 960, 720, 0x1A, true}}) {
            targets.push_back(std::make_unique<Target>(other));
            if (follow_target(*targets.back(), targets, 100) || targets.back()->steady != 0) {
                std::printf("another place, height, format or a depth buffer taken for the scene WRONG\n");
                ++failures;
            }
        }
        targets[0]->touched_frame = 90; // (not written the frame before)
        targets.push_back(std::make_unique<Target>(Target{0x1000, 960, 720, 0x1A, false}));
        if (follow_target(*targets.back(), targets, 100)) std::printf("a scene long gone followed WRONG\n"), ++failures;
    }
    std::printf(failures ? "steady targets: %d WRONG\n" : "steady targets: ALL OK\n", failures);
    return failures != 0;
}
