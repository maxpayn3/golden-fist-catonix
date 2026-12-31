// (CATONIX) Guest memory copied for the GPU (Context::copied_memory): the
// renderer's side of mirror.h, which says when it is taken and how it works.
//
// draw() builds a draw's constants with addresses that only name guest
// bytes (GuestMemory::kCopied in the upper half). Before they go to the GPU
// resolve_copies() replaces each with the address of a copy: uniform blocks
// and buffer resources of up to 64 KiB (bone palettes, matrices: written
// anew for most draws) copied into the upload ring, once a submission;
// vertex buffers and larger ones, only the bytes the draw can read, in the
// mirror's regions. Stream-out is written there too and brought back by
// copy_written_back() at the end of its submission and
// bring_back() on the retirement thread, before the title is let know
// that the submission finished.

#include "gpu/vulkan/renderer.h"

#include "gpu/gpu.h"
#include "gpu/latte.h"

#include "cafe/runtime.h"

#include <algorithm>
#include <cstdio>
#include <cstring>

namespace cafe::gpu::vk {
namespace {

using namespace latte;

constexpr uint32_t kRingCopy = 64u << 10;
constexpr uint32_t kUnusedRegionFrames = 1200; // 20 s

bool names_guest(const abi::Buffer& b) { return b.size != 0 && b.address_hi == GuestMemory::kCopied; }
void set_address(abi::Buffer& b, uint64_t a) {
    b.address_lo = static_cast<uint32_t>(a);
    b.address_hi = static_cast<uint32_t>(a >> 32);
}

} // namespace

// What the mirror asks for: buffers, and the GPU's progress.
struct Renderer::MirrorHost final : GuestMirror::Host {
    explicit MirrorHost(Renderer& renderer) : r(renderer) {}
    Renderer& r;
    std::vector<Buffer> buffers; // by Backing::id

    const uint8_t* guest(uint32_t address) const override { return guest_pointer(address); }
    bool committed(uint32_t page) const override { return guest_memory_committed(page, 1); }
    bool allocate(uint64_t size, GuestMirror::Backing& out) override {
        Buffer b = r.ctx_.try_create_buffer(size,
                                            VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT |
                                                VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT,
                                            VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT);
        // (Its addresses keep guest memory's low bits, which shaders use.)
        if (b.mapped == nullptr || (b.address & 255) != 0) {
            if (b.buffer != VK_NULL_HANDLE) {
                std::fprintf(stderr, "ttt2: GPU: a copy's buffer at address 0x%llX (mapped %p) is of no use\n",
                             static_cast<unsigned long long>(b.address), static_cast<void*>(b.mapped));
            }
            r.ctx_.destroy_buffer(b);
            return false;
        }
        auto free = std::find_if(buffers.begin(), buffers.end(), [](const Buffer& x) { return x.buffer == VK_NULL_HANDLE; });
        if (free == buffers.end()) free = buffers.insert(buffers.end(), Buffer{});
        *free = b;
        out = {b.mapped, b.address, static_cast<uint32_t>(free - buffers.begin())};
        return true;
    }
    void release(GuestMirror::Backing& b) override { r.ctx_.destroy_buffer(buffers[b.id]); }
    void finish() override {
        // (In the middle of a draw: what it has in the upload ring already
        // is read by the next command buffer.)
        const uint32_t touched = r.chunks_touched_;
        r.submit(true);
        r.chunks_touched_ |= touched;
        r.bring_back(r.submitted_);
    }
    bool finished(uint64_t value) const override {
        uint64_t done = 0;
        VK_CHECK(vkGetSemaphoreCounterValue(r.ctx_.device, r.timeline_, &done));
        return done >= value;
    }
};

void Renderer::MirrorHostDeleter::operator()(MirrorHost* host) const { delete host; }

void Renderer::init_mirror() {
    if (!ctx_.copied_memory) return;
    mirror_host_.reset(new MirrorHost(*this));
    mirror_ = std::make_unique<GuestMirror>(*mirror_host_);
    note_cpu_flushes(true);
    std::fprintf(stderr, "ttt2: GPU: draws read copies of the title's memory\n");
}

// A block or buffer the title writes for the draw, in the upload ring: once
// for all the draws of a submission that read it.
bool Renderer::ring_copy(uint32_t address, uint32_t bytes, uint64_t& device) {
    const uint64_t key = (uint64_t{address} << 32) | bytes;
    if (ring_copies_value_ != submitted_ + 1) {
        ring_copies_.clear();
        ring_copies_value_ = submitted_ + 1;
    }
    if (const auto it = ring_copies_.find(key); it != ring_copies_.end()) {
        const uint32_t chunk = static_cast<uint32_t>(it->second.offset / ring_.chunk_size());
        if (it->second.turn == ring_turns_[chunk]) {
            chunks_touched_ |= 1u << chunk;
            device = ring_.address() + it->second.offset;
            return true;
        }
    }
    if (!guest_memory_committed(address, bytes)) return false;
    // At an address with the same low bits: shaders round addresses down.
    const uint32_t shift = address & 255;
    VkDeviceSize offset = 0;
    uint8_t* out = upload(VkDeviceSize{bytes} + shift, 256, offset);
    std::memcpy(out + shift, guest_pointer(address), bytes);
    offset += shift;
    if (ring_copies_value_ == submitted_ + 1) { // (else the upload submitted: the next draw's)
        ring_copies_[key] = {offset, ring_turns_[offset / ring_.chunk_size()]};
    }
    mirror_ring_bytes_ += bytes;
    device = ring_.address() + offset;
    return true;
}

// The addresses in a draw's constants that name guest bytes, replaced with
// those of copies the GPU reads and writes. `first`..`last` are its vertex
// indices (none if first > last).
void Renderer::resolve_copies(const ShaderModule* vs, const ShaderModule* ps, abi::DrawConstants& dc, uint32_t first,
                              uint32_t last, const MirrorStreamOut (&so)[4], MirrorWrites& writes) {
    mirror_->at(submitted_ + 1, static_cast<uint32_t>(frame_number_) + 1);
    const auto lost = [&](abi::Buffer& b, const char* what, uint32_t address) {
        static uint32_t said = 0;
        if (said < 16) {
            ++said;
            std::fprintf(stderr, "ttt2: gpu: no copy for %s at 0x%08X (%u bytes)\n", what, address, b.size);
        }
        b.size = 0;
    };
    // Uniform blocks and buffer resources: what the shader reads of them.
    const auto constants = [&](abi::Buffer& b, bool used, uint32_t extent) {
        if (!names_guest(b)) return;
        const uint32_t address = b.address_lo;
        const uint32_t bytes = std::min(b.size, extent);
        if (!used || bytes == 0) {
            b.size = 0; // (not read)
            return;
        }
        uint64_t device = 0;
        if (bytes <= kRingCopy && !mirror_->gpu_owns(address, uint64_t{address} + bytes) && ring_copy(address, bytes, device)) {
            set_address(b, device);
            return;
        }
        if (const GuestMirror::Region* r = mirror_->reading(address, uint64_t{address} + bytes)) set_address(b, r->device(address));
        else lost(b, "a block", address);
    };
    for (uint32_t i = 0; i < 16; ++i) {
        constants(dc.vs_cb[i], (vs->info.constant_bank_mask >> i) & 1, vs->info.constant_bank_extent[i]);
        constants(dc.ps_cb[i], (ps->info.constant_bank_mask >> i) & 1, ps->info.constant_bank_extent[i]);
        constants(dc.vs_buf[i], (vs->info.buffer_mask >> i) & 1, UINT32_MAX);
        constants(dc.ps_buf[i], (ps->info.buffer_mask >> i) & 1, UINT32_MAX);
    }
    // Vertex buffers: the bytes the draw's vertices can fetch (as
    // redirect_vertex_buffers works them out).
    for (uint32_t n = 0; n < 16; ++n) {
        abi::Buffer& b = dc.vb[n];
        if (!names_guest(b)) continue;
        const uint32_t extent = vs->info.vb_extent[n], a = b.address_lo;
        if (extent == 0 || first > last) {
            b.size = 0;
            continue;
        }
        uint64_t lo = a, hi = uint64_t{a} + b.size;
        if (extent != UINT32_MAX) {
            const uint64_t v0 = uint64_t{first} + dc.base_vertex, v1 = uint64_t{last} + dc.base_vertex;
            const uint64_t top = v1 * b.stride + extent;
            if (v1 <= UINT32_MAX && top <= UINT32_MAX) {
                lo = (a + v0 * b.stride) & ~uint64_t{3};
                hi = std::min(hi, a + top + (((a | b.stride) & 3) != 0 ? 4 : 0));
            }
        }
        if (lo >= hi) continue; // (nothing in bounds: no reads, but an address all the same)
        if (const GuestMirror::Region* r = mirror_->reading(static_cast<uint32_t>(lo), hi)) set_address(b, r->device(a));
        else lost(b, "a vertex buffer", a);
    }
    for (uint32_t n = 0; n < 16; ++n) { // (the `continue` above)
        if (names_guest(dc.vb[n])) dc.vb[n].size = 0;
    }
    // Stream-out: vertex v is written at v times the stride.
    for (uint32_t i = 0; i < 4; ++i) {
        abi::Buffer& b = dc.so[i];
        if (!names_guest(b)) continue;
        const MirrorStreamOut& o = so[i];
        const uint32_t a = b.address_lo;
        if (!o.used || first > last) {
            b.size = 0;
            continue;
        }
        const uint64_t top = std::min<uint64_t>(o.stride != 0 ? (uint64_t{last} + 1) * o.stride : 512, b.size);
        const uint64_t from = std::min(uint64_t{first} * o.stride, top) & ~uint64_t{3};
        if (from >= top) {
            b.size = 0;
            continue;
        }
        const uint32_t lo = a + static_cast<uint32_t>(from);
        const uint64_t hi = uint64_t{a} + top;
        const GuestMirror::Region* r = mirror_->writing(lo, hi, o.buffer_begin, o.buffer_end, o.complete);
        if (r == nullptr) {
            lost(b, "stream-out", a);
            continue;
        }
        set_address(b, r->device(a));
        b.size = static_cast<uint32_t>(top); // (nothing past it)
        writes.write[writes.count++] = {r, lo, hi};
    }
}

bool Renderer::locate_copy(VkDeviceAddress address, VkDeviceSize size, DeviceBytes& out) const {
    uint32_t backing = 0, guest = 0;
    uint64_t offset = 0;
    if (mirror_ == nullptr || !mirror_->locate(address, size, backing, offset, guest)) return false;
    out = {mirror_host_->buffers[backing].buffer, offset, guest_pointer(guest)};
    return true;
}

void Renderer::cpu_flushed(uint32_t address, uint32_t size) {
    if (mirror_ != nullptr && size != 0) mirror_->wrote(address, std::min(uint64_t{address} + size, uint64_t{1} << 32));
}

// After the draw is recorded.
void Renderer::note_mirror_writes(const MirrorWrites& writes) {
    for (uint32_t i = 0; i < writes.count; ++i) mirror_->written(*writes.write[i].region, writes.write[i].begin, writes.write[i].end);
}

// At the end of a submission: its stream-out copied to memory the
// processor reads fast.
void Renderer::copy_written_back() {
    if (mirror_ == nullptr) return;
    std::vector<GuestMirror::Written> written;
    mirror_->take_written(submitted_ + 1, written);
    if (written.empty()) return;
    end_rendering();
    barrier();
    uint64_t total = 0;
    MirrorBack back;
    back.value = submitted_ + 1;
    for (const GuestMirror::Written& w : written) {
        back.ranges.push_back({w.region, w.begin, w.end, total});
        total += (w.end - w.begin + 63) & ~63u;
    }
    {
        std::lock_guard lock(mirror_back_mutex_);
        size_t best = SIZE_MAX;
        for (size_t i = 0; i < mirror_staging_free_.size(); ++i) {
            const uint64_t size = mirror_staging_[mirror_staging_free_[i]].size;
            if (size >= total && (best == SIZE_MAX || size < mirror_staging_[mirror_staging_free_[best]].size)) best = i;
        }
        if (best == SIZE_MAX) {
            const uint64_t size = std::max<uint64_t>(1u << 20, (total + total / 2 + 0xFFFF) & ~uint64_t{0xFFFF});
            // Cached and coherent; or cached and told to look again before
            // it is read (Mali); or, if need be, not cached.
            constexpr VkMemoryPropertyFlags kSeen = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT, kCached = VK_MEMORY_PROPERTY_HOST_CACHED_BIT,
                                            kCoherent = VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
            Buffer b;
            for (const VkMemoryPropertyFlags flags : {kSeen | kCached | kCoherent, kSeen | kCached, kSeen | kCoherent}) {
                b = ctx_.try_create_buffer(size, VK_BUFFER_USAGE_TRANSFER_DST_BIT, flags);
                if (b.buffer != VK_NULL_HANDLE) break;
            }
            if (b.mapped == nullptr) fatal("Vulkan: no memory to bring %llu bytes back from the GPU", static_cast<unsigned long long>(size));
            mirror_staging_free_.push_back(static_cast<uint32_t>(mirror_staging_.size()));
            mirror_staging_.push_back(b);
            best = mirror_staging_free_.size() - 1;
        }
        back.staging = mirror_staging_free_[best];
        mirror_staging_free_.erase(mirror_staging_free_.begin() + static_cast<std::ptrdiff_t>(best));
        const VkBuffer staging = mirror_staging_[back.staging].buffer;
        for (size_t i = 0; i < written.size(); ++i) {
            const VkBufferCopy copy{written[i].offset, back.ranges[i].offset, written[i].end - written[i].begin};
            vkCmdCopyBuffer(cmd(), mirror_host_->buffers[written[i].backing].buffer, staging, 1, &copy);
            mirror_back_bytes_ += copy.size;
        }
        mirror_backs_.push_back(std::move(back));
    }
    VkMemoryBarrier2 mb{VK_STRUCTURE_TYPE_MEMORY_BARRIER_2};
    mb.srcStageMask = VK_PIPELINE_STAGE_2_COPY_BIT;
    mb.srcAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
    mb.dstStageMask = VK_PIPELINE_STAGE_2_HOST_BIT | VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    mb.dstAccessMask = VK_ACCESS_2_HOST_READ_BIT | VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT;
    VkDependencyInfo di{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    di.memoryBarrierCount = 1;
    di.pMemoryBarriers = &mb;
    vkCmdPipelineBarrier2(cmd(), &di);
}

// (The retirement thread, or the command processor waiting for the GPU.)
// The stream-out of the submissions up to `value`, all finished, into the
// title's memory. The mutex is held throughout: whoever comes second finds
// it done.
void Renderer::bring_back(uint64_t value) {
    if (mirror_ == nullptr) return;
    std::lock_guard lock(mirror_back_mutex_);
    while (!mirror_backs_.empty() && mirror_backs_.front().value <= value) {
        const MirrorBack& back = mirror_backs_.front();
        const Buffer& staging = mirror_staging_[back.staging];
        VkMappedMemoryRange seen{VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE};
        seen.memory = staging.memory;
        seen.size = VK_WHOLE_SIZE;
        VK_CHECK(vkInvalidateMappedMemoryRanges(ctx_.device, 1, &seen)); // (no more than a call on coherent memory)
        for (const MirrorBack::Range& r : back.ranges) {
            const uint8_t* data = staging.mapped + r.offset;
            if (guest_memory_committed(r.begin, r.end - r.begin)) std::memcpy(guest_pointer(r.begin), data, r.end - r.begin);
            mirror_->brought_back(r.region, back.value, r.begin, r.end, data);
        }
        mirror_staging_free_.push_back(back.staging);
        mirror_backs_.pop_front();
    }
}

// Once a frame.
void Renderer::update_mirror() {
    if (mirror_ == nullptr) return;
    mirror_->at(submitted_ + 1, static_cast<uint32_t>(frame_number_) + 1);
    mirror_->trim(kUnusedRegionFrames);
}

void Renderer::print_mirror_statistics(uint64_t frames) {
    const double f = static_cast<double>(std::max<uint64_t>(frames, 1));
    GuestMirror::Statistics& s = mirror_->statistics;
    std::fprintf(stderr,
                 "ttt2: gpu: copies of the title's memory: %zu regions, %llu MiB; per frame %.0f KiB compared, %.0f KiB copied "
                 "(%.0f KiB changed unannounced), %.0f KiB of blocks, %.0f KiB of stream-out brought back; %.2f waits\n",
                 mirror_->regions(), static_cast<unsigned long long>(mirror_->bytes() >> 20), s.compared * 4 / f,
                 s.copied * 4 / f, s.unannounced * 4 / f, mirror_ring_bytes_ / f / 1024, mirror_back_bytes_ / f / 1024,
                 s.waits / f);
    s = {};
    mirror_ring_bytes_ = mirror_back_bytes_ = 0;
}

} // namespace cafe::gpu::vk
