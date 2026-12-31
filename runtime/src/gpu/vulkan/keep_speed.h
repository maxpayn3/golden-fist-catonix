#pragma once

// (CATONIX) The title's speed kept on a GPU that cannot draw 60 frames a second.
//
// Tekken Tag Tournament 2 moves its fight on by one step for each frame it
// has shown, as on the console, where a frame always took a 60th of a second:
// a GPU that needs 22 ms for each showed the fight at three quarters of its
// speed. So some frames are not drawn: the title makes them like any other,
// their skinning and whatever later frames depend on is done, but the scene is
// left (Renderer::spare) and the picture before stays on the screen. At 22 ms
// about three frames in ten are, and the fight runs at its full speed with some
// 42 pictures a second, as many as were shown before.
//
// This decides which frames those are, from what frames cost the GPU: each
// frame earns a budget (a frame's time, less a little) and spends what it
// costs; one is spared when the account is overdrawn, never more than one in a
// row (two on a GPU that needs more than 30 ms a frame). When the title is
// slow for another reason (its own threads), sparing frames only takes
// pictures away: a second at a time it compares the title's rate, asks for
// more only while that helps, and stops when it does not. It then has the rate
// without: where that is lower, both are slow, the title and the GPU (a vivo
// I2403: 82% of the speed with frames spared, 73% in the ten seconds after each
// time it stopped), and what helped is kept for a minute before it is looked at
// again.
//
// Online the two phones take each step together, so a phone that is slow is slow for both players (together(true)).
// There speed comes before pictures: two in a row are spared as soon as one in two is not enough, and there is no
// rest from sparing while a drawn frame costs the GPU more than its budget (logs of a match: 23 steps a second in the
// ten seconds a vivo I2403 drew every frame).
//
// (No Vulkan here: tests/keep_speed_test.cpp runs it against made-up GPUs.)

#include <algorithm>
#include <cstdint>

namespace cafe::gpu::vk {

class KeepSpeed {
public:
    static constexpr double kPeriod = 1001.0 / 60000.0; // the title's frame
    static constexpr double kBudget = 0.0155;           // of GPU time each may take
    static constexpr double kLeast = 0.0085;            // the least the budget is brought down to

    // Whether another phone waits for this one's frames (an online match).
    void together(bool on) { together_ = on; }

    // GPU time measured of the commands of a drawn or a spared frame.
    void took(double seconds, bool spared) { seconds_[spared] += seconds; }

    // A frame ended at `now` (seconds), spared or not. `may`: whether the next one could be spared at all (a steady
    // screen, nothing recording it). `periods`: the refreshes each of the title's frames stays up. Whether to spare it.
    bool frame(double now, bool spared, bool may, uint32_t periods = 1) {
        const double interval = last_ < 0 ? 0 : now - last_;
        last_ = now;
        ++frames_[spared];
        ++rate_frames_;
        if (interval > 0.1) { // (a load, the app in the background: nothing measured over it means anything)
            rate_from_ = now;
            rate_frames_ = 0;
            account_ = 0;
        }
        if (frames_[0] + frames_[1] >= 32) measure();
        periods = std::clamp<uint32_t>(periods, 1, 4);
        if (now - rate_from_ >= 1.0) judge(now, periods);
        row_ = spared ? row_ + 1 : 0;
        const double budget = budget_ + (periods - 1) * kPeriod;
        account_ = std::clamp(account_ + budget - (spared ? cost_[1] : cost_[0]), -2 * kPeriod, kPeriod / 2);
        const bool one_in_two = (cost_[0] + cost_[1]) / 2 <= budget;
        const uint32_t most = cost_[0] > 0.030 || (together_ && !one_in_two) ? 2 : 1;
        const bool spare = may && known_ >= 2 && now >= not_before_ && account_ < 0 && row_ < most;
        if (spare) ++spares_;
        return spare;
    }

    double drawn_cost() const { return cost_[0]; }
    double spared_cost() const { return cost_[1]; }
    double budget() const { return budget_; }
    double rate() const { return rate_; }

private:
    void measure() {
        for (int k = 0; k < 2; ++k) {
            if (frames_[k] >= 4) {
                const double cost = seconds_[k] / frames_[k];
                cost_[k] = cost_[k] == 0 ? cost : cost_[k] + (cost - cost_[k]) * 0.5;
            }
            seconds_[k] = 0;
            frames_[k] = 0;
        }
        if (cost_[1] == 0) cost_[1] = std::min(0.004, cost_[0]); // (none spared yet)
        ++known_;
    }

    // Each second: the title's rate, and whether the budget did what it was brought down for.
    void judge(double now, uint32_t periods) {
        rate_ = rate_frames_ / (now - rate_from_);
        rate_from_ = now;
        rate_frames_ = 0;
        const double full = 1.0 / (kPeriod * periods);
        const uint32_t spares = spares_;
        spares_ = 0;
        if (rate_ >= full * 0.98) {
            budget_ = std::min(kBudget, budget_ + 0.0001);
            tries_ = 0;
            slow_ = 0;
            return;
        }
        const bool needed = together_ && cost_[0] > kBudget; // (drawing every frame cannot be in time)
        if (needed) not_before_ = std::min(not_before_, now);
        if (now < not_before_) {
            without_ += rate_;
            ++without_seconds_;
            return;
        }
        if (without_seconds_ > 0) { // (it has rested: was that slower?)
            if (with_ > without_ / without_seconds_ + full * 0.05) {
                budget_ = helped_;
                helps_until_ = now + 60.0;
            }
            without_ = without_seconds_ = 0;
        }
        // Slow, and frames are spared (or the GPU has little to do): is it any better for it?
        if (tries_ > 0) {
            if (rate_ < before_ + full * 0.01) {
                if (++slow_ >= 3) { // the title is slow by itself
                    if (needed || now < helps_until_) { // ... and slower still without
                        slow_ = 0;
                        return;
                    }
                    with_ = before_;
                    helped_ = budget_;
                    budget_ = kBudget;
                    not_before_ = spares != 0 ? now + 10.0 : now;
                    tries_ = 0;
                    slow_ = 0;
                    return;
                }
            } else {
                slow_ = 0;
            }
        }
        before_ = tries_ == 0 ? rate_ : std::max(before_, rate_);
        ++tries_;
        if (cost_[0] > kLeast && now >= helps_until_) budget_ = std::max(kLeast, budget_ - 0.0012);
    }

    double seconds_[2] = {}, cost_[2] = {};
    uint32_t frames_[2] = {};
    uint32_t known_ = 0; // measurements made
    bool together_ = false;
    double account_ = 0;
    uint32_t row_ = 0, spares_ = 0;
    double last_ = -1, rate_from_ = 0, rate_ = 0, before_ = 0, budget_ = kBudget, not_before_ = 0;
    uint32_t rate_frames_ = 0, tries_ = 0, slow_ = 0;
    // The rate with frames spared and the budget it had then; the seconds without; until when sparing is known to help.
    double with_ = 0, helped_ = kBudget, without_ = 0, without_seconds_ = 0, helps_until_ = -1;
};

} // namespace cafe::gpu::vk
