// (CATONIX) gpu/vulkan/mirror.h against memory the GPU shares: random writes by the title, draws that read,
// stream-out that writes, submissions that finish later on a thread of their own. What each draw reads from the
// copies must be what it would have read from the title's memory in place.
//
// The rules the title keeps on the console are kept here: it writes over what a submission reads or writes only
// once it has seen that submission finish, and announces its writes before the next submission (or, for "silent"
// buffers, rewrites them every frame without a word, which the mirror must find by itself).

#include "gpu/vulkan/mirror.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <functional>
#include <random>
#include <thread>

using cafe::gpu::vk::GuestMirror;

namespace {

constexpr uint32_t kBase = 0x10000000, kSize = 88u << 20;
constexpr uint32_t kPage = GuestMirror::kPage;
int failures = 0;

#define CHECK(x)                                                                       \
    do {                                                                               \
        if (!(x)) {                                                                    \
            if (++failures < 20) std::printf("FAILED %s:%d %s\n", __FILE__, __LINE__, #x); \
        }                                                                              \
    } while (0)

// The GPU: jobs run in order when a submission is let finish.
struct Gpu final : GuestMirror::Host {
    std::vector<uint8_t> memory = std::vector<uint8_t>(kSize); // the title's
    std::vector<bool> there = std::vector<bool>(kSize / kPage, true);
    std::vector<std::unique_ptr<std::vector<uint8_t>>> buffers;
    uint64_t limit = UINT64_MAX, allocated = 0;
    GuestMirror mirror{*this};

    struct Submission {
        uint64_t value;
        std::vector<std::function<void()>> jobs;
        std::vector<GuestMirror::Written> written;
        bool ran = false;
    };
    Submission recording{1, {}, {}, false};
    std::deque<Submission> flying;
    uint64_t done = 0;

    const uint8_t* guest(uint32_t a) const override { return memory.data() + (a - kBase); }
    bool committed(uint32_t page) const override {
        return page >= kBase && page - kBase < kSize && there[(page - kBase) / kPage];
    }
    bool allocate(uint64_t size, GuestMirror::Backing& out) override {
        if (allocated + size > limit) return false;
        allocated += size;
        buffers.push_back(std::make_unique<std::vector<uint8_t>>(size, 0xCD));
        out = {buffers.back()->data(), reinterpret_cast<uint64_t>(buffers.back()->data()), static_cast<uint32_t>(buffers.size() - 1)};
        return true;
    }
    void release(GuestMirror::Backing& b) override {
        allocated -= buffers[b.id]->size();
        std::memset(buffers[b.id]->data(), 0xEE, buffers[b.id]->size());
        buffers[b.id].reset();
    }
    bool finished(uint64_t v) const override { return v <= done; }
    void submit() {
        mirror.take_written(recording.value, recording.written);
        flying.push_back(std::move(recording));
        recording = {flying.back().value + 1, {}, {}, false};
    }
    // The oldest submission that has not run runs (what it wrote is not back yet).
    void run_one() {
        for (Submission& s : flying) {
            if (s.ran) continue;
            for (auto& job : s.jobs) job();
            s.ran = true;
            return;
        }
    }
    // The oldest submission runs, if it has not, and its stream-out comes back.
    void finish_one() {
        if (!flying.front().ran) run_one();
        Submission s = std::move(flying.front());
        flying.pop_front();
        for (const auto& w : s.written) {
            const std::vector<uint8_t> staging(buffers[w.backing]->begin() + static_cast<long>(w.offset),
                                               buffers[w.backing]->begin() + static_cast<long>(w.offset + (w.end - w.begin)));
            std::memcpy(memory.data() + (w.begin - kBase), staging.data(), staging.size());
            mirror.brought_back(w.region, s.value, w.begin, w.end, staging.data());
        }
        done = s.value;
    }
    void finish() override {
        submit();
        while (!flying.empty()) finish_one();
    }
};

struct Range {
    uint32_t begin, end;
    uint64_t busy = 0; // the last submission using it
};

void run(uint32_t seed, uint64_t limit) {
    std::mt19937 rng(seed);
    const auto pick = [&](uint32_t n) { return static_cast<uint32_t>(rng() % n); };
    Gpu gpu;
    gpu.limit = limit;
    for (auto& b : gpu.memory) b = static_cast<uint8_t>(rng());
    // What each byte is to be when the GPU's work recorded so far is done (the shared memory of the model).
    std::vector<uint8_t> model = gpu.memory;
    // Buffers, not overlapping, not on page boundaries: static, announced, silent, stream-out.
    std::vector<Range> buffers[4];
    uint32_t at = kBase + 100;
    for (int i = 0; i < 260; ++i) {
        const uint32_t size = 64 + pick(i % 12 == 0 ? 3u << 20 : 90000);
        if (at + size + 64 > kBase + kSize) break;
        buffers[pick(4)].push_back({at, at + size});
        at += size + (pick(3) == 0 ? pick(200000) : pick(64));
        at = (at + 3) & ~3u;
    }
    uint32_t frame = 1;
    uint64_t silent_wrong = 0, reads = 0;
    const auto title_writes = [&](Range& r, bool announce) {
        while (r.busy > gpu.done) { // (it waits until the GPU is done with it)
            if (gpu.flying.empty()) gpu.submit();
            gpu.finish_one();
        }
        const uint32_t from = r.begin + pick(r.end - r.begin), to = from + 1 + pick(r.end - from);
        const uint8_t with = static_cast<uint8_t>(rng());
        for (uint32_t a = from; a < to; ++a) gpu.memory[a - kBase] = model[a - kBase] = static_cast<uint8_t>(with + a * 7);
        if (announce) gpu.mirror.wrote(from, to);
    };
    for (int step = 0; step < 3000; ++step) {
        gpu.mirror.at(gpu.recording.value, frame);
        const uint32_t what = pick(100);
        if (what < 55) { // a draw reads up to four ranges
            for (uint32_t n = 0, count = 1 + pick(4); n < count; ++n) {
                const int kind = static_cast<int>(pick(4));
                if (buffers[kind].empty()) continue;
                Range& r = buffers[kind][pick(static_cast<uint32_t>(buffers[kind].size()))];
                const uint32_t from = r.begin + pick(r.end - r.begin), to = from + 1 + pick(r.end - from);
                const GuestMirror::Region* region = gpu.mirror.reading(from, to);
                if (region == nullptr) {
                    CHECK(limit != UINT64_MAX);
                    continue;
                }
                CHECK(region->begin <= from && region->end >= to);
                const uint8_t* where = reinterpret_cast<const uint8_t*>(region->device(from));
                const std::vector<uint8_t> expected(model.begin() + (from - kBase), model.begin() + (to - kBase));
                gpu.recording.jobs.push_back([&, where, expected, kind] {
                    ++reads;
                    if (std::memcmp(where, expected.data(), expected.size()) == 0) return;
                    if (kind == 2) ++silent_wrong; // (allowed once in a while: see below)
                    else CHECK(!"a draw read something else");
                });
                r.busy = gpu.recording.value;
            }
        } else if (what < 60) { // a draw reads across many buffers at once (none silently rewritten in it: compared)
            // (Often over the edges regions have, so that the GPU's output is asked for in another region than its own.)
            const uint32_t from = pick(2) == 0 ? kBase + pick(kSize - (9u << 20)) : kBase + ((1 + pick(20)) << 22) - pick(200000) - 1;
            const uint32_t to = from + 1 + pick(pick(4) == 0 ? 6u << 20 : 400000);
            const GuestMirror::Region* region = gpu.mirror.reading(from, to);
            if (region == nullptr) {
                CHECK(limit != UINT64_MAX);
                continue;
            }
            bool silent = false;
            for (int kind = 0; kind < 4; ++kind) {
                for (Range& r : buffers[kind]) {
                    if (r.begin >= to || r.end <= from) continue;
                    r.busy = gpu.recording.value;
                    silent = silent || kind == 2;
                }
            }
            const uint8_t* where = reinterpret_cast<const uint8_t*>(region->device(from));
            const std::vector<uint8_t> expected(model.begin() + (from - kBase), model.begin() + (to - kBase));
            gpu.recording.jobs.push_back([=] {
                if (!silent) CHECK(std::memcmp(where, expected.data(), expected.size()) == 0);
            });
        } else if (what < 70 && !buffers[3].empty()) { // stream-out writes part of a buffer
            Range& r = buffers[3][pick(static_cast<uint32_t>(buffers[3].size()))];
            const uint32_t from = r.begin + pick(r.end - r.begin), to = from + 1 + pick(r.end - from);
            const bool whole = pick(3) != 0;
            const GuestMirror::Region* region = gpu.mirror.writing(from, to, r.begin, r.end, whole);
            if (region == nullptr) {
                CHECK(limit != UINT64_MAX);
                continue;
            }
            uint8_t* where = reinterpret_cast<uint8_t*>(region->device(from));
            const uint8_t with = static_cast<uint8_t>(rng());
            const uint32_t skip = whole ? 0 : 3; // (every third byte left as it is)
            for (uint32_t i = 0; i < to - from; ++i) {
                if (skip == 0 || i % skip != 0) model[from - kBase + i] = static_cast<uint8_t>(with + i * 3);
            }
            gpu.recording.jobs.push_back([=] {
                for (uint32_t i = 0; i < to - from; ++i) {
                    if (skip == 0 || i % skip != 0) where[i] = static_cast<uint8_t>(with + i * 3);
                }
            });
            gpu.mirror.written(*region, from, to);
            r.busy = gpu.recording.value;
        } else if (what < 80 && !buffers[1].empty()) {
            title_writes(buffers[1][pick(static_cast<uint32_t>(buffers[1].size()))], true);
        } else if (what < 82 && !buffers[3].empty()) { // (a stream-out buffer used by the title in between)
            title_writes(buffers[3][pick(static_cast<uint32_t>(buffers[3].size()))], true);
        } else if (what < 84) {
            gpu.mirror.wrote(0, 0xFFFFFFFFull);
        } else if (what < 94) {
            gpu.submit();
            while (gpu.flying.size() > 3 || (!gpu.flying.empty() && pick(3) == 0)) gpu.finish_one();
            for (uint32_t n = pick(4); n > 0; --n) gpu.run_one();
        } else { // the frame's end: every silent buffer written anew
            gpu.submit();
            ++frame;
            gpu.mirror.trim(20);
            for (Range& r : buffers[2]) title_writes(r, false);
        }
    }
    gpu.finish();
    CHECK(std::memcmp(gpu.memory.data(), model.data(), kSize) == 0);
    // Silent buffers: a page's first silent change may be seen late, not again and again.
    CHECK(silent_wrong * 50 < reads + 50);
    std::printf("seed %u: %llu reads, %llu of silently rewritten buffers a little old; %zu regions, %llu MiB; pages: %llu "
                "compared, %llu copied, %llu unannounced; %llu waits\n",
                seed, static_cast<unsigned long long>(reads), static_cast<unsigned long long>(silent_wrong),
                gpu.mirror.regions(), static_cast<unsigned long long>(gpu.mirror.bytes() >> 20),
                static_cast<unsigned long long>(gpu.mirror.statistics.compared),
                static_cast<unsigned long long>(gpu.mirror.statistics.copied),
                static_cast<unsigned long long>(gpu.mirror.statistics.unannounced),
                static_cast<unsigned long long>(gpu.mirror.statistics.waits));
}

void hashes() {
    std::vector<uint8_t> page(kPage);
    const uint64_t zero = GuestMirror::page_hash(page.data());
    for (uint32_t i = 0; i < kPage * 8; ++i) { // (any one bit changes it)
        page[i / 8] ^= static_cast<uint8_t>(1u << (i % 8));
        CHECK(GuestMirror::page_hash(page.data()) != zero);
        page[i / 8] ^= static_cast<uint8_t>(1u << (i % 8));
    }
    for (uint32_t i = 0; i + 8 < kPage; i += 4) { // (two words swapped)
        uint32_t a = 1, b = 2;
        std::memcpy(page.data() + i, &a, 4), std::memcpy(page.data() + i + 4, &b, 4);
        const uint64_t one = GuestMirror::page_hash(page.data());
        std::memcpy(page.data() + i, &b, 4), std::memcpy(page.data() + i + 4, &a, 4);
        CHECK(GuestMirror::page_hash(page.data()) != one);
        std::memset(page.data() + i, 0, 8);
    }
}

// What the GPU wrote in one region, read from another: while it is not back (a wait), and after.
void across_regions() {
    for (const bool in_flight : {true, false}) {
        Gpu gpu;
        constexpr uint32_t kM = 1u << 20;
        const uint32_t x = kBase + 15 * kM + kM / 2 + 8, bytes = 100000;
        uint32_t frame = 1;
        gpu.mirror.at(gpu.recording.value, frame);
        const GuestMirror::Region* a = gpu.mirror.reading(kBase, kBase + 16 * kM);
        const GuestMirror::Region* b = nullptr;
        for (; frame < 12; ++frame) { // (long enough that its pages are compared seldom)
            gpu.mirror.at(gpu.recording.value, frame);
            b = gpu.mirror.reading(kBase + 15 * kM, kBase + 17 * kM);
            gpu.submit();
            gpu.finish_one();
        }
        CHECK(a != nullptr && b != nullptr && a != b);
        gpu.mirror.at(gpu.recording.value, frame);
        const GuestMirror::Region* w = gpu.mirror.writing(x, x + bytes, x, x + bytes, true);
        CHECK(w == a);
        uint8_t* where = reinterpret_cast<uint8_t*>(w->device(x));
        gpu.recording.jobs.push_back([=] { std::memset(where, 0x77, bytes); });
        gpu.mirror.written(*w, x, x + bytes);
        gpu.submit();
        gpu.run_one();
        if (!in_flight) gpu.finish_one();
        gpu.mirror.at(gpu.recording.value, frame);
        const GuestMirror::Region* r = gpu.mirror.reading(kBase + 15 * kM, kBase + 17 * kM);
        const uint8_t* seen = reinterpret_cast<const uint8_t*>(r->device(x));
        CHECK(seen[-1] == 0 && seen[0] == 0x77 && seen[bytes - 1] == 0x77 && seen[bytes] == 0);
        CHECK(gpu.mirror.statistics.waits == (in_flight ? 1u : 0u));
        CHECK(gpu.memory[x - kBase] == 0x77);
    }
}

} // namespace

int main(int argc, char** argv) {
    hashes();
    across_regions();
    const uint32_t first = argc > 1 ? static_cast<uint32_t>(std::atoi(argv[1])) : 1;
    const uint32_t last = argc > 2 ? static_cast<uint32_t>(std::atoi(argv[2])) : first + 5;
    for (uint32_t seed = first; seed <= last; ++seed) run(seed, seed % 3 == 0 ? 48u << 20 : UINT64_MAX); // (every third: little memory for copies)
    if (failures == 0) std::printf("mirror: ALL OK\n");
    else std::printf("mirror: %d failures\n", failures);
    return failures != 0;
}
