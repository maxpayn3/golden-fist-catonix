#pragma once

// (CATONIX) How fast a fight really runs, for the log of an online match: its steps a second, against the title's
// frames.
//
// The fight moves on by one step in a frame of the title, and the two phones take each step together. So a phone
// whose steps are as many as its frames waits for nobody: it is the slower one (or both run at full speed). One with
// more frames than steps stood still in the others, for the other phone's buttons: that one is slower, or the way
// between them is too long for the title's own delay (its frames of input delay, and what it buffers).
//
// (tests/step_rate_test.cpp)

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <string>

namespace cafe::title {

class StepRate {
public:
    static constexpr double kFull = 60000.0 / 1001.0;
    static constexpr double kEvery = 5.0;

    // The fight took a step (the battle's frame, with the fighters in it).
    void step() { ++steps_; }

    // The title showed a frame at `now` (seconds). The line for the log, every five seconds of a fight; else empty.
    std::string frame(double now, uint32_t delay, int link_ms) {
        if (steps_ == counted_) { // stood still
            if (last_ >= 0 && still_from_ < 0) still_from_ = last_;
            if (still_from_ >= 0) still_ = std::max(still_, now - still_from_);
            waited_ += from_ >= 0;
        } else {
            still_from_ = -1;
        }
        last_ = now;
        if (from_ < 0) { // (it begins with the fight's first step)
            if (steps_ == counted_) return {};
            start(now);
            return {};
        }
        counted_ = steps_;
        ++frames_;
        const double seconds = now - from_;
        if (seconds < kEvery) return {};
        const uint32_t steps = steps_ - begun_;
        std::string line;
        if (steps != 0) {
            char text[256], link[24] = "";
            if (link_ms >= 0) std::snprintf(link, sizeof link, ", link %d ms", link_ms);
            std::snprintf(text, sizeof text,
                          "fight: %.1f steps/s, %.0f%% of its speed; %.1f title frames/s, %.1f of them without a step "
                          "(longest %.0f ms); the buttons wait %u frames%s",
                          steps / seconds, 100 * steps / seconds / kFull, frames_ / seconds, waited_ / seconds,
                          still_ * 1000, delay, link);
            line = text;
            start(now);
        } else {
            from_ = -1; // the fight is over, or not begun
        }
        return line;
    }

private:
    void start(double now) {
        from_ = now;
        begun_ = counted_ = steps_;
        frames_ = waited_ = 0;
        still_ = 0;
        still_from_ = -1;
    }
    uint32_t steps_ = 0, counted_ = 0, begun_ = 0, frames_ = 0, waited_ = 0;
    double from_ = -1, last_ = -1, still_from_ = -1, still_ = 0;
};

} // namespace cafe::title
