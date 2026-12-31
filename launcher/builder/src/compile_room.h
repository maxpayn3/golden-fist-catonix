#pragma once

// (CATONIX) How many of the game's files a phone may compile at a time, by the memory there is
// (main.cpp's compile; tests/compile_room_test.cpp).
//
// The files are compiled the largest first, and what one takes falls quickly: on a player's phone (build.log, 259
// files) 370 to 550 MB for the first thirty, then 240 to 310 MB. A number of compiles fixed at the start by 600 MB each
// leaves a phone with 2.4 GB free at 4 to the end, with half of its 8 cores idle. So each further one starts when the
// memory available holds it as well as what the running ones will still take, as measured on the last that ended.

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <vector>

class CompileRoom {
public:
    // `first`: what one takes until some have ended.
    explicit CompileRoom(uint64_t first) : first_(first) {}

    void ended(uint64_t peak) {
        peaks_.push_back(peak);
        if (peaks_.size() > kLast) peaks_.erase(peaks_.begin());
    }

    // What the next is expected to take: the most of the last that ended, and some more.
    uint64_t expected() const {
        if (peaks_.empty()) return first_;
        uint64_t most = kLeast;
        for (const uint64_t peak : peaks_) most = std::max(most, peak);
        return most + most / 8;
    }

    // Whether one more may start: `available` bytes now, and what each running one has taken so far.
    bool one_more(uint64_t available, const std::vector<uint64_t>& taken) const {
        if (taken.empty()) return true;
        uint64_t needed = expected() + kSpare;
        for (const uint64_t bytes : taken) needed += expected() - std::min(expected(), bytes);
        return available >= needed;
    }

private:
    static constexpr size_t kLast = 8;
    static constexpr uint64_t kLeast = 200'000'000, kSpare = 100'000'000;
    uint64_t first_;
    std::vector<uint64_t> peaks_;
};
