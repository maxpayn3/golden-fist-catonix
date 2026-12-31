#pragma once
// (CATONIX) The FPS counter (display.ini's show_fps, TTT2_SHOW_FPS): the
// frames shown each second, as "60 FPS" in the picture's top left corner,
// drawn by the renderer over every image it shows (gpu/vulkan/overlay.cpp),
// so a screen recording has it too. Its pure parts: the atlas of its
// characters and the quads of a count (tests/fps_counter_test.cpp).
#include "gpu/overlay.h"

#include <memory>
#include <vector>

namespace cafe::gpu::fps_counter {
// The atlas: the digits, F, P, S (white, with a dark edge) and a white block.
std::shared_ptr<const overlay::Atlas> atlas();
// The quads of `fps` (0 to 999) on a dark plate at the top left, in the
// overlay's 1280 x 720 stretched over a picture `aspect` wide (its width
// over its height): the letters keep their shape on any screen.
std::vector<overlay::Quad> quads(int fps, float aspect);

// Counts the images shown; the rate over the last half second or so.
class Meter {
public:
    // One image shown at `seconds` (a steady clock); true when the rate changed.
    bool shown(double seconds);
    int fps() const { return fps_; }

private:
    double start_ = -1;
    int frames_ = 0, fps_ = 0;
};
} // namespace cafe::gpu::fps_counter
