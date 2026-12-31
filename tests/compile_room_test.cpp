// (CATONIX) launcher/builder/src/compile_room.h: how many of the game's files compile at a time by the memory there is,
// played through with the times and sizes a phone's build.log had (the largest first; seconds, MB).
#include "compile_room.h"

#include <cstdio>
#include <queue>

namespace {
int failures = 0;
void check(const char* what, bool ok) {
    std::printf("%-78s %s\n", what, ok ? "ok" : "WRONG");
    failures += !ok;
}
struct File { double seconds; uint64_t mb; };
std::vector<File> files() {
    std::vector<File> out{{634, 708}};
    for (int i = 0; i < 6; ++i) out.push_back({200 - i * 8.0, 549u - i * 20});
    for (int i = 0; i < 44; ++i) out.push_back({120 - i * 1.4, 420u - i * 3});
    for (int i = 0; i < 208; ++i) out.push_back({46, 210u + (i * 37) % 95});
    return out;
}
struct Run { double end; File file; bool operator<(const Run& o) const { return end > o.end; } };
struct Played { double minutes; uint64_t most; size_t at_once; };
// A compile's memory grows evenly over its time. fixed: as before (a number from the start).
Played play(uint64_t free_mb, unsigned cores, bool fixed) {
    const std::vector<File> all = files();
    CompileRoom room(600'000'000);
    std::vector<Run> running;
    double now = 0;
    Played out{};
    size_t next = 0;
    const size_t cap = fixed ? std::max<size_t>(1, std::min<size_t>(cores, free_mb / 600)) : cores;
    const auto taken = [&](const Run& r) { return static_cast<uint64_t>(r.file.mb * 1e6 * (1 - (r.end - now) / r.file.seconds)); };
    while (next < all.size() || !running.empty()) {
        for (; next < all.size() && running.size() < cap; ++next) {
            std::vector<uint64_t> has;
            uint64_t used = 0;
            for (const Run& r : running) has.push_back(taken(r)), used += has.back();
            if (!fixed && !room.one_more(free_mb * 1'000'000 - std::min(free_mb * 1'000'000, used), has)) break;
            running.push_back({now + all[next].seconds, all[next]});
        }
        out.at_once = std::max(out.at_once, running.size());
        const auto first = std::min_element(running.begin(), running.end(), [](const Run& a, const Run& b) { return a.end < b.end; });
        // (Looked at again every half second while one waits for room, as main.cpp does.)
        const double until = next < all.size() && running.size() < cap ? std::min(first->end, now + 0.5) : first->end;
        now = until;
        uint64_t used = 0;
        for (const Run& r : running) used += taken(r);
        out.most = std::max(out.most, used / 1'000'000);
        for (size_t i = 0; i < running.size();) {
            if (running[i].end > now) { ++i; continue; }
            room.ended(running[i].file.mb * 1'000'000);
            running.erase(running.begin() + static_cast<long>(i));
        }
    }
    out.minutes = now / 60;
    return out;
}
} // namespace

int main() {
    CompileRoom room(600'000'000);
    check("the first always starts", room.one_more(0, {}));
    check("a second waits until there is room for both", !room.one_more(1'299'000'000, {0}) && room.one_more(1'300'000'000, {0}));
    check("what a running one has taken is not counted twice", room.one_more(800'000'000, {600'000'000}));
    for (int i = 0; i < 8; ++i) room.ended(250'000'000);
    check("small files: less is asked for each", room.expected() == 281'250'000);
    room.ended(700'000'000);
    check("a large one ended: more is asked again", room.expected() == 787'500'000);
    for (const uint64_t mb : {1200u, 1800u, 2400u, 3000u, 4000u, 6900u}) {
        const Played before = play(mb, 8, true), now = play(mb, 8, false);
        std::printf("  %llu MB free, 8 cores: before %.0f min (%zu at once, %llu MB), now %.0f min (%zu at once, %llu MB)\n",
                    static_cast<unsigned long long>(mb), before.minutes, before.at_once, static_cast<unsigned long long>(before.most),
                    now.minutes, now.at_once, static_cast<unsigned long long>(now.most));
        check("  never more than there is, and not slower than before", now.most <= mb && now.minutes <= before.minutes * 1.03);
    }
    std::printf(failures ? "compile room: %d WRONG\n" : "compile room: ALL OK\n", failures);
    return failures != 0;
}
