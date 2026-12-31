#pragma once

// (CATONIX) Which render targets each frame draws anew by itself, so that a spared frame (keep_speed.h) may leave them:
// those that each of the last dozen frames wrote.
//
// The title's scene has more than one width in the same memory (logs show 1280, 1024, 960 and 800 columns, with
// changes within a match), and each width is a target of its own here. Counted each by itself, every change left a
// dozen frames in which nothing of the scene could be spared: in online fights spared frames made 40 to 330 of their
// 370 draws after all, against 7 where the width stayed, and a vivo I2403 ran the fight, for both players, at two
// thirds of its speed. So a target follows the one of the same place that the frame before wrote: it is as steady as
// that was. Only the frame of the change itself draws it whatever happens: what it holds is of the last time it had
// this width, and the next frame may read it.
//
// (No Vulkan here: tests/steady_test.cpp runs it on made-up frames.)

#include <algorithm>
#include <cstdint>

namespace cafe::gpu::vk {

inline constexpr uint32_t kSteady = 12;

// `t` is written in frame `frame`, for the first time in it. Whether it just took over from one of another width.
template <class Target, class Targets>
bool follow_target(Target& t, const Targets& all, uint64_t frame) {
    const bool each = t.touched_frame + 1 == frame;
    t.touched_frame = frame;
    if (each) {
        t.steady = std::min(t.steady + 1, 1000u);
        return false;
    }
    t.steady = 0;
    bool took_over = false;
    for (const auto& other : all) {
        if (&*other == &t || other->address != t.address || other->depth != t.depth || other->format != t.format ||
            other->height != t.height || other->pitch == t.pitch || other->touched_frame + 1 != frame)
            continue;
        t.steady = std::max(t.steady, std::min(other->steady + 1, 1000u));
        took_over = true;
    }
    return took_over;
}

} // namespace cafe::gpu::vk
