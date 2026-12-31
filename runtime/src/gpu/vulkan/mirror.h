#pragma once

// (CATONIX) Guest memory the GPU cannot share: copies of what it reads.
//
// The renderer's shaders read the title's buffers in place. Some drivers
// offer no way to share that memory: they import none, and refuse to have
// their own mapping moved (Mali's kernel driver: mremap answers EINVAL), or
// have only memory the processor does not cache, in which the title's
// atomic accesses fault on ARM64 (and everything else crawls). There the
// title keeps ordinary memory, and the GPU gets copies of the ranges its
// draws read, made as each draw is recorded.
//
// This part decides what to copy and when; it knows nothing of Vulkan
// (mirrored.cpp gives it buffers and the GPU's side; tests/mirror_test.cpp
// checks it against memory that is shared).
//
// Regions. A copy is a buffer over a run of guest memory of 4 MiB or more,
// made when a draw first reads there; a range a draw reads is always whole
// in one region (regions may overlap).
//
// When a page is copied again. The title announces what it writes for the
// GPU (GX2Invalidate, DCFlushRange), as the console needs it to: a page so
// marked is compared at its next use. Not all is announced, so every page
// in use is compared now and then anyway: at its first use after a pause,
// then after 1, 2, 4 and 8 frames while it stays the same; one found
// changed without a word is compared at every submission from then on.
// Comparing is hashing the 4 KiB page; only pages that differ are copied.
//
// Stream-out. What the GPU writes (skinned vertices) it writes in the
// copy; it is brought back to the title's memory once its submission
// finished, before the title learns of it. Until then those bytes belong to
// the GPU: nothing is copied over them, and draws reading them use the
// region that has them.

#include <atomic>
#include <cstdint>
#include <map>
#include <memory>
#include <mutex>
#include <vector>

namespace cafe::gpu::vk {

class GuestMirror {
public:
    // A buffer both sides see, as large as asked for.
    struct Backing {
        uint8_t* mapped = nullptr;
        uint64_t address = 0; // the GPU's
        uint32_t id = 0;      // the owner's
    };
    // What the mirror asks of its owner.
    class Host {
    public:
        virtual ~Host() = default;
        virtual const uint8_t* guest(uint32_t address) const = 0;
        virtual bool committed(uint32_t page) const = 0; // the 4 KiB page at `page`
        virtual bool allocate(uint64_t size, Backing& out) = 0;
        virtual void release(Backing& backing) = 0;
        // Everything asked of the GPU so far finished, and what it wrote
        // brought back (brought_back called for it).
        virtual void finish() = 0;
        // Whether the GPU has finished submission `value`.
        virtual bool finished(uint64_t value) const = 0;
    };

    struct Region {
        uint32_t begin = 0;
        uint64_t end = 0;
        Backing backing;
        // The GPU's address of guest byte `address` (which may lie before
        // the region: a vertex buffer's base, when only later vertices are read).
        uint64_t device(uint32_t address) const {
            return backing.address + static_cast<uint64_t>(static_cast<int64_t>(address) - static_cast<int64_t>(begin));
        }

    private:
        friend class GuestMirror;
        struct Page {
            uint64_t hash = 0;
            uint64_t seen = 0;    // submission it was last known to be right for
            uint32_t read = 0;    // frame it was last read in
            uint32_t checked = 0; // frame it was last compared in
            uint32_t flush = 0;   // the full flush it was last compared after
            uint8_t wait = 1;     // frames until it is compared again
            bool valid = false;   // `hash` is the copy's
            bool marked = false;  // announced as written since
            uint8_t restless = 0; // found changed unannounced: compared at every submission (counts down)
        };
        std::vector<Page> pages;
        uint32_t id = 0;
        uint64_t used = 0;       // the submission that last used it
        uint32_t used_frame = 0;
        bool written = false;    // the GPU has written into it
    };

    // A range the GPU wrote, to bring back: copied from the region's buffer.
    struct Written {
        uint32_t region;
        uint32_t backing;
        uint32_t begin, end;       // guest bytes
        uint64_t offset;           // in the region's buffer
    };

    explicit GuestMirror(Host& host) : host_(host) {}

    // The submission being recorded, and the frame: what "since" means above.
    void at(uint64_t submission, uint32_t frame) {
        submission_ = submission;
        frame_ = frame;
    }

    // A region holding guest bytes [begin, end) as they are now, for a draw
    // of the submission being recorded; null if there is no memory for it.
    Region* reading(uint32_t begin, uint64_t end);
    // A region for a draw of the submission being recorded to write
    // [begin, end) in, of a buffer [buffer_begin, buffer_end) (whole in one region
    // where that is not too large). `whole`: every byte will be written;
    // else what it leaves out is there first.
    Region* writing(uint32_t begin, uint64_t end, uint32_t buffer_begin, uint64_t buffer_end, bool whole);
    // Once the draw is recorded: [begin, end) belongs to the GPU.
    void written(const Region& region, uint32_t begin, uint64_t end);

    // The title announced a write of [begin, end).
    void wrote(uint32_t begin, uint64_t end);

    // Whether any of [begin, end) is the GPU's, written and not back yet.
    bool gpu_owns(uint32_t begin, uint64_t end) {
        take_back();
        return !owned_.empty() && first_owned(begin, end) != owned_.end();
    }

    // At the end of submission `value`: the ranges written in it.
    void take_written(uint64_t value, std::vector<Written>& out);
    // (Any thread.) [begin, end), written in submission `value` in region
    // `region`, is in the title's memory: `data` its bytes as the GPU wrote them.
    void brought_back(uint32_t region, uint64_t value, uint32_t begin, uint32_t end, const uint8_t* data);

    // Now and then (once a frame): regions not used for `frames` given back.
    void trim(uint32_t frames);

    // The region the GPU's bytes [device, device + size) are in: its buffer,
    // where in it, and the guest address; false if none.
    bool locate(uint64_t device, uint64_t size, uint32_t& backing, uint64_t& offset, uint32_t& address) const {
        for (const auto& r : regions_) {
            if (device < r->backing.address || device - r->backing.address + size > r->end - r->begin) continue;
            backing = r->backing.id;
            offset = device - r->backing.address;
            address = r->begin + static_cast<uint32_t>(offset);
            return true;
        }
        return false;
    }

    struct Statistics {
        uint64_t compared = 0, copied = 0, waits = 0; // pages, pages, waits for the GPU's output
        uint64_t unannounced = 0;                     // pages found changed without a mark
    };
    Statistics statistics;
    size_t regions() const { return regions_.size(); }
    uint64_t bytes() const;

    static constexpr uint32_t kPage = 4096;
    static uint64_t page_hash(const uint8_t* page);

private:
    static constexpr uint32_t kGrain = 4u << 20;       // regions begin and end at multiples of it
    static constexpr uint32_t kUsual = 16u << 20;      // and are this large where nothing speaks against it
    static constexpr uint64_t kLargest = 256ull << 20; // a range larger than this is a mistake
    static constexpr uint32_t kLongestWait = 8;

    struct Owned {
        uint64_t end;
        uint32_t region;
        uint64_t value; // the submission writing it (0: the one being recorded)
    };
    struct Back {
        uint32_t region;
        uint64_t value;
        uint32_t begin, end;
        std::vector<uint64_t> hashes; // of the pages whole in it
    };

    Region* find(uint32_t begin, uint64_t end);
    Region* make(uint32_t begin, uint64_t end);
    Region* by_id(uint32_t id);
    void refresh(Region& r, uint32_t begin, uint64_t end);
    void copy_page(Region& r, Region::Page& p, uint32_t at);
    void take_back();
    void cut(uint32_t begin, uint64_t end);
    std::map<uint32_t, Owned>::iterator first_owned(uint32_t begin, uint64_t end);
    void forget(size_t index);

    Host& host_;
    std::vector<std::unique_ptr<Region>> regions_; // by begin
    std::map<uint32_t, Owned> owned_;              // disjoint, by begin
    uint64_t submission_ = 1;
    uint32_t frame_ = 1;
    uint32_t flush_ = 1;
    uint32_t next_id_ = 1;
    std::mutex back_mutex_;
    std::vector<Back> back_;
    std::atomic<bool> any_back_{false};
};

} // namespace cafe::gpu::vk
