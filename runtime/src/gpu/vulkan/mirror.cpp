#include "gpu/vulkan/mirror.h"

#include <algorithm>
#include <cstring>

namespace cafe::gpu::vk {

namespace {
constexpr uint32_t kPageMask = GuestMirror::kPage - 1;
constexpr uint8_t kRestless = 60; // checks in a row a restless page must stay the same to be calm again
} // namespace

uint64_t GuestMirror::page_hash(const uint8_t* page) {
    constexpr uint64_t kA = 0x9E3779B185EBCA87ull, kB = 0xC2B2AE3D27D4EB4Full;
    uint64_t h[4] = {kA, kB, kA ^ kB, kA + kB};
    for (uint32_t i = 0; i < kPage; i += 32) {
        uint64_t w[4];
        std::memcpy(w, page + i, sizeof w);
        for (int k = 0; k < 4; ++k) {
            h[k] = (h[k] ^ w[k]) * kA;
            h[k] ^= h[k] >> 29;
        }
    }
    uint64_t out = 0;
    for (uint64_t v : h) {
        out = (out ^ v) * kB;
        out ^= out >> 31;
    }
    return out;
}

uint64_t GuestMirror::bytes() const {
    uint64_t sum = 0;
    for (const auto& r : regions_) sum += r->end - r->begin;
    return sum;
}

GuestMirror::Region* GuestMirror::by_id(uint32_t id) {
    for (const auto& r : regions_) {
        if (r->id == id) return r.get();
    }
    return nullptr;
}

// The first GPU-owned range that overlaps [begin, end), or the map's end.
std::map<uint32_t, GuestMirror::Owned>::iterator GuestMirror::first_owned(uint32_t begin, uint64_t end) {
    auto it = owned_.upper_bound(begin);
    if (it != owned_.begin()) {
        const auto before = std::prev(it);
        if (before->second.end > begin) return before;
    }
    return it != owned_.end() && it->first < end ? it : owned_.end();
}

// [begin, end) is no longer the GPU's.
void GuestMirror::cut(uint32_t begin, uint64_t end) {
    for (auto it = first_owned(begin, end); it != owned_.end() && it->first < end;) {
        const uint32_t from = it->first;
        const Owned o = it->second;
        it = owned_.erase(it);
        if (from < begin) owned_.emplace(from, Owned{begin, o.region, o.value});
        if (o.end > end) {
            owned_.emplace(static_cast<uint32_t>(end), Owned{o.end, o.region, o.value});
            break;
        }
    }
}

// A region that holds [begin, end) whole: one the GPU writes in first, so
// that what it wrote needs no second copy.
GuestMirror::Region* GuestMirror::find(uint32_t begin, uint64_t end) {
    Region* found = nullptr;
    for (const auto& r : regions_) {
        if (r->begin > begin) break; // (by begin)
        if (r->end < end) continue;
        if (r->written) return r.get();
        if (found == nullptr) found = r.get();
    }
    return found;
}

GuestMirror::Region* GuestMirror::make(uint32_t begin, uint64_t end) {
    if (end - begin > kLargest) return nullptr;
    auto r = std::make_unique<Region>();
    r->begin = begin / kGrain * kGrain;
    const uint64_t least = (end + kGrain - 1) / kGrain * kGrain;
    r->end = std::min<uint64_t>(std::max<uint64_t>(uint64_t{r->begin} + kUsual, least), uint64_t{1} << 32);
    // (Up to the next region, if that leaves room for the range.)
    for (const auto& other : regions_) {
        if (other->begin > r->begin) {
            if (other->begin >= least) r->end = std::min<uint64_t>(r->end, other->begin);
            break;
        }
    }
    if (!host_.allocate(r->end - r->begin, r->backing)) {
        // No memory: what is not in use at the moment makes way.
        host_.finish();
        take_back();
        for (size_t i = regions_.size(); i-- > 0;) {
            if (regions_[i]->used < submission_) forget(i);
        }
        if (!host_.allocate(r->end - r->begin, r->backing)) {
            r->end = least;
            if (!host_.allocate(r->end - r->begin, r->backing)) return nullptr;
        }
    }
    r->pages.resize((r->end - r->begin) / kPage);
    r->id = next_id_++;
    const auto at = std::upper_bound(regions_.begin(), regions_.end(), r->begin,
                                     [](uint32_t b, const std::unique_ptr<Region>& x) { return b < x->begin; });
    return regions_.insert(at, std::move(r))->get();
}

void GuestMirror::forget(size_t index) {
    host_.release(regions_[index]->backing);
    regions_.erase(regions_.begin() + static_cast<std::ptrdiff_t>(index));
}

void GuestMirror::trim(uint32_t frames) {
    take_back();
    for (size_t i = regions_.size(); i-- > 0;) {
        const Region& r = *regions_[i];
        if (r.used_frame + frames >= frame_ || !host_.finished(r.used)) continue;
        bool owned = false;
        for (const auto& [begin, o] : owned_) owned = owned || o.region == r.id;
        if (!owned) forget(i);
    }
}

// The page of the title's memory at `at` into the copy, if it differs.
void GuestMirror::copy_page(Region& r, Region::Page& p, uint32_t at) {
    const uint8_t* from = host_.guest(at);
    ++statistics.compared;
    const bool was_marked = p.marked || !p.valid;
    p.marked = false; // (before the page is read: a mark after this counts again)
    if (p.valid && page_hash(from) == p.hash) {
        p.wait = static_cast<uint8_t>(std::min<uint32_t>(p.wait * 2u, kLongestWait));
        if (p.restless != 0) --p.restless;
        return;
    }
    // (By way of a page of our own: the title may be writing it, and what
    // the hash is of must be what the copy has.)
    alignas(64) uint8_t page[kPage];
    std::memcpy(page, from, kPage);
    p.hash = page_hash(page);
    std::memcpy(r.backing.mapped + (at - r.begin), page, kPage);
    ++statistics.copied;
    if (!was_marked) {
        ++statistics.unannounced;
        p.restless = kRestless;
    }
    p.valid = true;
    p.wait = 1;
}

// The copy's [begin, end) made the title's, but for what the GPU writes.
void GuestMirror::refresh(Region& r, uint32_t begin, uint64_t end) {
    const auto first = first_owned(begin & ~kPageMask, (end + kPageMask) & ~uint64_t{kPageMask});
    const bool any_owned = first != owned_.end();
    for (uint64_t at64 = begin & ~kPageMask; at64 < end; at64 += kPage) {
        const auto at = static_cast<uint32_t>(at64);
        Region::Page& p = r.pages[(at - r.begin) / kPage];
        if (p.seen == submission_ && !p.marked) continue;
        if (!host_.committed(at)) continue; // (nothing there: as the copy was made)
        if (any_owned) {
            auto it = first_owned(at, at64 + kPage);
            if (it != owned_.end()) {
                // Around the GPU's bytes; compared whole again once they are back.
                uint64_t from = at64;
                for (; it != owned_.end() && it->first < at64 + kPage; ++it) {
                    if (it->first > from) {
                        std::memcpy(r.backing.mapped + (from - r.begin), host_.guest(static_cast<uint32_t>(from)), it->first - from);
                    }
                    from = std::max(from, it->second.end);
                }
                if (from < at64 + kPage) {
                    std::memcpy(r.backing.mapped + (from - r.begin), host_.guest(static_cast<uint32_t>(from)), at64 + kPage - from);
                }
                p.valid = p.marked = false;
                p.seen = submission_;
                p.read = frame_;
                continue;
            }
        }
        const bool due = !p.valid || p.marked || p.restless != 0 || p.read + 1 < frame_ || frame_ - p.checked >= p.wait ||
                         (p.flush != flush_ && p.wait < kLongestWait);
        if (due) {
            copy_page(r, p, at);
            p.checked = frame_;
            p.flush = flush_;
        }
        p.seen = submission_;
        p.read = frame_;
    }
}

GuestMirror::Region* GuestMirror::reading(uint32_t begin, uint64_t end) {
    if (end <= begin || end > uint64_t{1} << 32) return nullptr;
    take_back();
    Region* r = nullptr;
    if (auto it = first_owned(begin, end); it != owned_.end()) {
        // What the GPU wrote and is not back yet is in its region alone.
        r = by_id(it->second.region);
        bool one = r != nullptr && r->begin <= begin && r->end >= end;
        for (; one && it != owned_.end() && it->first < end; ++it) one = it->second.region == r->id;
        if (!one) {
            ++statistics.waits;
            host_.finish();
            take_back();
            r = nullptr;
        }
    }
    if (r == nullptr) r = find(begin, end);
    if (r == nullptr) r = make(begin, end);
    if (r == nullptr) return nullptr;
    refresh(*r, begin, end);
    r->used = submission_;
    r->used_frame = frame_;
    return r;
}

GuestMirror::Region* GuestMirror::writing(uint32_t begin, uint64_t end, uint32_t buffer_begin, uint64_t buffer_end, bool whole) {
    if (end <= begin || end > uint64_t{1} << 32) return nullptr;
    take_back();
    buffer_end = std::min(buffer_end, uint64_t{1} << 32);
    if (buffer_begin > begin || buffer_end < end || buffer_end - buffer_begin > (64u << 20)) buffer_begin = begin, buffer_end = end;
    Region* r = find(buffer_begin, buffer_end);
    if (r == nullptr) r = make(buffer_begin, buffer_end);
    if (r == nullptr && (r = find(begin, end)) == nullptr && (r = make(begin, end)) == nullptr) return nullptr;
    r->written = true;
    r->used = submission_;
    r->used_frame = frame_;
    if (!whole) {
        for (auto it = first_owned(begin, end); it != owned_.end() && it->first < end; ++it) {
            if (it->second.region == r->id) continue;
            ++statistics.waits;
            host_.finish();
            take_back();
            break;
        }
        refresh(*r, begin, end);
    }
    return r;
}

void GuestMirror::written(const Region& region, uint32_t begin, uint64_t end) {
    if (end <= begin) return;
    cut(begin, end);
    // (Next to what the same submission wrote just before: one range.)
    auto it = owned_.upper_bound(begin);
    if (it != owned_.begin()) {
        const auto before = std::prev(it);
        if (before->second.end == begin && before->second.region == region.id && before->second.value == 0) {
            before->second.end = end;
            begin = before->first;
        } else {
            owned_.emplace(begin, Owned{end, region.id, 0});
        }
    } else {
        owned_.emplace(begin, Owned{end, region.id, 0});
    }
    Region* r = by_id(region.id);
    for (uint64_t at = begin & ~kPageMask; at < end; at += kPage) {
        Region::Page& p = r->pages[(at - r->begin) / kPage];
        p.valid = false;
    }
}

void GuestMirror::wrote(uint32_t begin, uint64_t end) {
    if (end - begin >= kLargest) { // ("everything": the pages that are known to change are compared)
        ++flush_;
        return;
    }
    for (const auto& r : regions_) {
        if (r->begin >= end) break;
        const uint64_t from = std::max<uint64_t>(begin & ~kPageMask, r->begin), to = std::min(end, r->end);
        for (uint64_t at = from; at < to; at += kPage) r->pages[(at - r->begin) / kPage].marked = true;
    }
}

void GuestMirror::take_written(uint64_t value, std::vector<Written>& out) {
    for (auto& [begin, o] : owned_) {
        if (o.value != 0) continue;
        o.value = value;
        const Region* r = by_id(o.region);
        out.push_back({o.region, r->backing.id, begin, static_cast<uint32_t>(o.end), begin - r->begin});
    }
}

void GuestMirror::brought_back(uint32_t region, uint64_t value, uint32_t begin, uint32_t end, const uint8_t* data) {
    Back b{region, value, begin, end, {}};
    const uint64_t first = (uint64_t{begin} + kPageMask) & ~uint64_t{kPageMask}, last = end & ~kPageMask;
    for (uint64_t at = first; at < last; at += kPage) b.hashes.push_back(page_hash(data + (at - begin)));
    std::lock_guard lock(back_mutex_);
    back_.push_back(std::move(b));
    any_back_.store(true, std::memory_order_release);
}

// What came back: no longer the GPU's, unless it has written it again since.
void GuestMirror::take_back() {
    if (!any_back_.load(std::memory_order_acquire)) return;
    std::vector<Back> back;
    {
        std::lock_guard lock(back_mutex_);
        back.swap(back_);
        any_back_.store(false, std::memory_order_relaxed);
    }
    for (const Back& b : back) {
        // Other regions' copies of it are old, whoever owns it now.
        for (const auto& r : regions_) {
            if (r->id == b.region || r->begin >= b.end || r->end <= b.begin) continue;
            const uint64_t from = std::max<uint64_t>(b.begin & ~kPageMask, r->begin), to = std::min<uint64_t>(b.end, r->end);
            for (uint64_t at = from; at < to; at += kPage) r->pages[(at - r->begin) / kPage].marked = true;
        }
        Region* r = by_id(b.region);
        const uint64_t first = (uint64_t{b.begin} + kPageMask) & ~uint64_t{kPageMask};
        for (auto it = first_owned(b.begin, b.end); it != owned_.end() && it->first < b.end;) {
            if (it->second.region != b.region || it->second.value != b.value) {
                ++it;
                continue;
            }
            const uint32_t from = std::max(it->first, b.begin);
            const uint64_t to = std::min<uint64_t>(it->second.end, b.end);
            cut(from, to);
            for (uint64_t at = from & ~kPageMask; r != nullptr && at < to; at += kPage) {
                Region::Page& p = r->pages[(at - r->begin) / kPage];
                p.seen = 0;
                p.valid = at >= from && at + kPage <= to; // (a page partly the GPU's: compared whole)
                if (!p.valid) continue;
                p.hash = b.hashes[(at - first) / kPage];
                p.marked = false;
                p.wait = 1;
                p.checked = 0; // (compared at its next use: the title may have written it since)
            }
            it = owned_.lower_bound(static_cast<uint32_t>(std::min<uint64_t>(to, UINT32_MAX)));
        }
    }
}

} // namespace cafe::gpu::vk
