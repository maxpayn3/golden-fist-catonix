#pragma once

// (CATONIX) The scale the picture is drawn at, by what the GPU can do.
//
// The run's chosen scale (Settings' resolution) is the most a screen gets. A
// screen that costs the GPU more than a frame's time is drawn at a smaller
// one: the first of the steps below whose cost, worked out from the screen's
// own, fits. A log of a vivo I2403 (Mali-G615 MC2, 2560x1440 chosen) showed
// what one step alone did: 36 ms a frame at scale 2, 26 ms at 1.5, and there
// it stayed, the fight at 62% of its speed; and after every light menu the
// scale went back to 2, so each fight began with 43 to 57 ms a frame (6
// pictures a second as the fight came up).
//
// So the scale goes down as many steps as it takes, and once a screen has
// shown that a scale is far too much for this GPU, no screen of this run is
// drawn at it again: a menu gives nothing back that the fight after it has to
// pay for.
//
// (No Vulkan here: tests/picture_scale_test.cpp runs it against made-up GPUs.)

#include <algorithm>
#include <cstddef>
#include <optional>
#include <vector>

namespace cafe::gpu::vk {

class PictureScale {
public:
    // `full`: the run's chosen scale. `small`: whether 0.75 (960x540) may be used, for a GPU far from drawing
    // 1280x720 in a frame's time (what is nearer keeps its picture, and its speed by sparing frames: keep_speed.h).
    PictureScale(float full, bool small) {
        steps_.push_back(full);
        for (const float s : {3.0f, 2.0f, 1.5f, 1.0f}) {
            if (s < full) steps_.push_back(s);
        }
        if (small && full >= 1.0f) steps_.push_back(0.75f);
    }

    // `ms` of GPU time a drawn frame took, over `frames` of them ending at `now` (seconds). The scale to draw at from
    // now on, when it changes.
    std::optional<float> took(double now, double ms, unsigned frames) {
        busy_ += ms * frames;
        frames_ += frames;
        if (checked_ < 0) checked_ = now;
        if (frames_ < 30 && !(now - checked_ >= 0.5 && frames_ >= 8)) return std::nullopt;
        ms_ = busy_ / frames_;
        busy_ = 0;
        frames_ = 0;
        checked_ = now;
        if (changed_ >= 0 && now - changed_ < 0.75) return std::nullopt; // (the change's own copies, not the screen's cost)
        return down(now) ? std::optional(scale()) : up(now) ? std::optional(scale()) : std::nullopt;
    }

    float scale() const { return steps_[at_]; }
    float full() const { return steps_[0]; }
    float most() const { return steps_[most_]; } // the largest this run still uses
    double ms() const { return ms_; }            // a frame's, at the last check
    bool checked() const { return frames_ == 0 && ms_ > 0; }

private:
    static constexpr double kOver = 16.0;      // ms: more is over a frame's time
    static constexpr double kOverSmall = 24.0; // ... and for 0.75
    static constexpr double kFits = 14.0;
    static constexpr double kFarOver = 22.0;   // a scale that takes this long is not used again
    static constexpr double kFixed = 0.25;     // of a frame's cost: what does not go by its pixels (skinning, shadows)

    double cost_at(size_t step) const {
        const double r = static_cast<double>(steps_[step]) / steps_[at_];
        return ms_ * (kFixed + (1 - kFixed) * r * r);
    }
    bool is_small(size_t step) const { return steps_[step] < 1.0f; }

    bool down(double now) {
        const size_t next = at_ + 1;
        if (next >= steps_.size() || ms_ <= (is_small(next) ? kOverSmall : kOver)) {
            over_ = 0;
            return false;
        }
        ++over_;
        if (over_ < 2 && ms_ < 2 * kOver) return false;
        size_t to = next;
        while (to + 1 < steps_.size() && !is_small(to + 1) && cost_at(to) > kFits) ++to; // (0.75 only once 1 was tried)
        if (ms_ > kFarOver || ++drops_ >= 2) most_ = std::max(most_, to);
        move(now, to);
        return true;
    }

    bool up(double now) {
        size_t to = at_;
        while (to > most_ && cost_at(to - 1) < kFits) --to;
        if (to == at_) {
            under_ = 0;
            return false;
        }
        if (++under_ < 4 || now - changed_ < 4.0) return false;
        move(now, to);
        return true;
    }

    void move(double now, size_t to) {
        at_ = to;
        changed_ = now;
        over_ = under_ = 0;
    }

    std::vector<float> steps_; // the largest first
    size_t at_ = 0, most_ = 0;
    double busy_ = 0, ms_ = 0;
    unsigned frames_ = 0;
    double checked_ = -1, changed_ = -1;
    int over_ = 0, under_ = 0, drops_ = 0;
};

} // namespace cafe::gpu::vk
