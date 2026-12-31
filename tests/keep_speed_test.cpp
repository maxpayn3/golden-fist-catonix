// (CATONIX) gpu/vulkan/keep_speed.h against made-up titles and GPUs: the title's rate and the pictures shown.
#include "gpu/vulkan/keep_speed.h"

#include <cstdio>
#include <deque>
#include <random>

using cafe::gpu::vk::KeepSpeed;

namespace {
int failures = 0;
struct Result { double rate, shown; };

// `gpu`, `spared`: ms of a drawn and a spared frame; `cpu`: ms of the title's own work a frame; `serial`: it waits for
// the GPU before it goes on (GX2DrawDone); `lag`: frames until a frame's GPU time is known.
Result run(double gpu, double spared, double cpu, bool serial, double seconds = 60, bool on = true, double noise = 0.08,
           bool together = false) {
    KeepSpeed k;
    k.together(together);
    std::mt19937 random(7);
    std::normal_distribution<double> n(1.0, noise);
    double now = 0, gpu_free = 0, title = 0, flip = 0;
    bool spare = false;
    std::deque<std::pair<double, bool>> known;
    std::deque<double> pending; // when each frame is done
    uint64_t frames = 0, shown = 0, counted = 0, counted_shown = 0;
    while (now < seconds) {
        title += cpu * 1e-3 * std::max(0.3, n(random));
        const double cost = (spare ? spared : gpu) * 1e-3 * std::max(0.3, n(random));
        const double begin = std::max(title, gpu_free);
        gpu_free = begin + cost;
        flip = std::max(flip + KeepSpeed::kPeriod, gpu_free); // one flip a blank, once drawn
        pending.push_back(flip);
        if (serial) title = gpu_free;
        while (pending.size() > 2) title = std::max(title, pending.front()), pending.pop_front(); // it waits for flips
        now = title;
        known.push_back({cost, spare});
        if (known.size() > 6) k.took(known.front().first, known.front().second), known.pop_front();
        ++frames;
        shown += !spare;
        if (now > seconds / 2) ++counted, counted_shown += !spare;
        spare = on && k.frame(now, spare, true);
    }
    return {counted / (seconds / 2), counted_shown / (seconds / 2)};
}

void check(const char* what, Result with, Result without, double least_rate, double least_shown) {
    const bool ok = with.rate >= least_rate && with.shown >= least_shown;
    std::printf("%-58s %5.1f -> %5.1f fps of the title, %5.1f -> %5.1f shown %s\n", what, without.rate, with.rate,
                without.shown, with.shown, ok ? "" : " WRONG");
    failures += !ok;
}
} // namespace

int main() {
    const auto both = [](const char* what, double g, double s, double c, bool serial, double rate, double shown) {
        check(what, run(g, s, c, serial), run(g, s, c, serial, 60, false), rate, shown);
    };
    both("a GPU with time to spare (9 ms): nothing spared", 9, 2, 8, false, 59.0, 59.0);
    both("just fits (15 ms)", 15, 2, 8, false, 59.0, 57.0);
    both("22 ms, the title apart", 22, 3, 8, false, 58.5, 37.0);
    both("28 ms", 28, 4, 8, false, 57.0, 25.0);
    both("45 ms (two in a row; the title only two frames ahead)", 45, 4, 8, false, 30.0, 14.0);
    both("the title waits for the GPU: 6 + 15 ms", 15, 2, 6, true, 56.0, 30.0);
    both("the title itself slow (22 ms), GPU 10 ms: pictures kept", 10, 2, 22, false, 42.0, 41.0);
    both("the title itself slow (22 ms), GPU 18 ms", 18, 2, 22, false, 42.0, 34.0);
    // (both slow, the title a little less than the GPU: most of what sparing gives is kept)
    both("both slow (a vivo I2403): the title 17.5 ms, GPU 23 and 9 ms", 23, 9, 17.5, false, 52.0, 25.0);
    both("... 18.5 and 21 ms", 21, 9, 18.5, false, 51.0, 25.0);
    // Online: the other phone waits for this one. (A vivo I2403 in an online fight: 28 ms a drawn frame; a spared one
    // 15 ms with most of its scene drawn, steady.h, 10 without.)
    const auto online = [](const char* what, double g, double s, double c, double rate, double shown) {
        check(what, run(g, s, c, false, 60, true, 0.08, true), run(g, s, c, false), rate, shown);
    };
    std::printf("online, against the same offline:\n");
    online("a vivo I2403: 28 and 15 ms, the title 17.5 ms", 28, 15, 17.5, 48.0, 15.0);
    online("... 28 and 10 ms", 28, 10, 17.5, 54.0, 17.0);
    online("... 28 and 10 ms, the title 14 ms", 28, 10, 14, 58.0, 18.0);
    online("... 25 and 8 ms, the title 20 ms", 25, 8, 20, 48.0, 16.0);
    online("a Nothing: 15 and 5 ms, the title 12 ms", 15, 5, 12, 59.0, 50.0);
    online("the title itself slow (22 ms), GPU 10 ms: pictures kept", 10, 2, 22, 42.0, 41.0);
    std::printf(failures ? "keep speed: %d WRONG\n" : "keep speed: ALL OK\n", failures);
    return failures != 0;
}
