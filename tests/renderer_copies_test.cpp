// (CATONIX) The renderer itself, on any Vulkan device (Mesa's lavapipe will do), drawing the same made-up frames with
// guest memory shared (TTT2_GPU_MEMORY=import) and with copies of it (=copy, vulkan/mirrored.cpp): the pictures and
// the stream-out it leaves in guest memory must be the same, byte for byte. Prints a hash per frame;
// tests/renderer_copies_test.sh runs it both ways and compares.
//
// A frame: skinning-like stream-out draws into one of three buffers in turn, which read the buffer written the frame
// before; then point draws, each vertex one pixel, that read what was just written, static buffers and buffers the
// title rewrites each frame, with uniform blocks written anew for each draw. The shaders are a few words of Latte
// microcode written here.
//
// TEST_SPARED: for frames left undrawn to keep the title's speed (vulkan/keep_speed.h): the draws go into a larger
// target, cleared first and shown at the end, whose top is then copied into the one read here. With TTT2_KEEP_SPEED=3
// every third frame is spared: its picture must be the frame before's, every other frame's and all stream-out as if
// none were (tests/renderer_spared_test.sh). TEST_WIDTHS=n: that larger target is the title's scene, whose width in the
// same memory changes every n frames, and the one shown another, always of one width.

#include "gpu/backend.h"
#include "gpu/latte.h"
#include "host/display_settings.h"
#include "latte/isa.h"
#include "latte/shader_abi.h"

#include "cafe/layout.h"
#include "cafe/runtime.h"

#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <deque>
#include <mutex>
#include <random>
#include <thread>
#include <vector>

using namespace cafe;
using namespace cafe::gpu;
using namespace cafe::latte;

namespace {

uint32_t f2u(float f) {
    uint32_t u;
    std::memcpy(&u, &f, 4);
    return u;
}

// --------------------------------------------------------------- microcode
struct Code {
    std::vector<uint32_t> cf, clauses; // (the clauses after the control flow)
    uint32_t cf_words = 0;
};
void normal(std::vector<uint32_t>& cf, uint32_t inst, uint32_t addr = 0, uint32_t count = 1, bool end = false) {
    cf.push_back(addr);
    cf.push_back(((count - 1) & 7) << 10 | (end ? 1u << 21 : 0) | inst << 23 | 1u << 31);
}
void export_to(std::vector<uint32_t>& cf, uint32_t inst, uint32_t type, uint32_t base, uint32_t gpr, bool end) {
    cf.push_back(base | type << 13 | gpr << 15);
    cf.push_back(0 | 1 << 3 | 2 << 6 | 3 << 9 | (end ? 1u << 21 : 0) | inst << 23 | isa::cf::kExport << 28 | 1u << 31);
}
void stream_out(std::vector<uint32_t>& cf, uint32_t dword, uint32_t gpr, uint32_t mask) {
    cf.push_back(dword | gpr << 15);
    cf.push_back(mask << 12 | isa::cf::kMemStream0 << 23 | isa::cf::kExport << 28 | 1u << 31);
}
// R[dst] = R[a] + constant `c` of the uniform block kcache bank 0 locks (four slots).
void add_constant(std::vector<uint32_t>& out, uint32_t dst, uint32_t a, uint32_t c) {
    for (uint32_t i = 0; i < 4; ++i) {
        out.push_back(a | i << 10 | (isa::alu::kKcacheBank0 + c) << 13 | i << 23 | (i == 3 ? 1u << 31 : 0));
        out.push_back(1u << 4 | isa::alu::op2_code::kAdd << 7 | dst << 21 | i << 29);
    }
}
void alu_clause(std::vector<uint32_t>& cf, uint32_t addr, uint32_t slots, uint32_t bank) {
    cf.push_back(addr | bank << 22 | 1u << 30); // (one line of 16 constants locked)
    cf.push_back((slots - 1) << 18 | isa::cf::kAluClause << 26 | 1u << 31);
}
// R[gpr] = the float4 at `offset` of vertex R0.x in vertex buffer `buffer`.
void vertex_fetch(std::vector<uint32_t>& out, uint32_t buffer, uint32_t gpr, uint32_t offset) {
    out.push_back((160 + buffer) << 8 | 15u << 26);
    out.push_back(gpr | 0 << 9 | 1 << 12 | 2 << 15 | 3 << 18 | 0x23u << 22);
    out.push_back(offset | 1u << 19);
    out.push_back(0);
}
// (Clauses begin after the control flow at `cf_count` instructions, two words each; fetches at a multiple of 4 words.)
std::vector<uint32_t> join(std::vector<uint32_t> cf, const std::vector<uint32_t>& clauses, uint32_t at) {
    cf.resize(at * 2);
    cf.insert(cf.end(), clauses.begin(), clauses.end());
    return cf;
}

struct Rig {
    std::unique_ptr<Backend> backend;
    Registers regs{};
    std::mt19937 rng{7};
    uint32_t next = layout::kMem2Base + (200u << 20); // (guest memory handed out from here)

    // The retirement thread, as the command processor's.
    std::mutex mutex;
    std::condition_variable cv;
    std::deque<uint64_t> queue;
    uint64_t done = 0;
    bool stop = false;
    std::thread thread;

    uint32_t pick(uint32_t n) { return static_cast<uint32_t>(rng() % n); }
    uint32_t alloc(uint32_t size, uint32_t align = 256) {
        next = (next + align - 1) / align * align;
        const uint32_t at = next;
        next += size;
        return at;
    }
    // Extra frames (display.ini's 120 frames a second): each frame's draws again, as the command processor's log has them.
    bool extra = false, logging = false;
    std::vector<std::pair<std::unique_ptr<Registers>, Draw>> log;
    std::vector<std::vector<uint8_t>> log_indices;
    void draw(const Draw& d) {
        backend->draw(regs, d);
        if (!logging) return;
        log.emplace_back(std::make_unique<Registers>(regs), d);
        if (d.source == Draw::kIndexBuffer) { // (the test writes over its indices)
            const auto* p = static_cast<const uint8_t*>(guest_pointer(d.index_address));
            log_indices.emplace_back(p, p + d.count * 2);
            log.back().second.host_indices = log_indices.back().data();
        }
    }
    void swap() {
        backend->swap();
        if (logging && log.size() != 0 && backend->want_replays()) {
            for (uint32_t n = 1; n < backend->frames_per_frame(); ++n) {
                backend->begin_replay(n);
                for (const auto& [r, d] : log) backend->draw(*r, d);
                backend->end_replay();
                ++replays;
            }
        }
        if (logging) backend->frame_shown();
        logging = extra && backend->logs_frames();
        log.clear();
        log_indices.clear();
        log_indices.reserve(1000);
    }
    uint32_t replays = 0;
    void set(uint32_t reg, uint32_t v) { regs.value[reg >> 2] = v; }
    void write(uint32_t at, const std::vector<uint32_t>& words) {
        std::memcpy(guest_pointer(at), words.data(), words.size() * 4);
        backend->cpu_wrote(at, static_cast<uint32_t>(words.size() * 4));
    }
    uint32_t program(const std::vector<uint32_t>& words) {
        const uint32_t at = alloc(static_cast<uint32_t>(words.size() * 4));
        write(at, words);
        return at;
    }
    void buffer(uint32_t slot, uint32_t at, uint32_t size, uint32_t stride) {
        const uint32_t base = kResourceBase + slot * resource::kWords * 4;
        set(base, at);
        set(base + 4, size - 1);
        set(base + 8, stride << 8);
        set(base + 24, resource::kTypeValidBuffer);
    }
    void no_buffer(uint32_t slot) { set(kResourceBase + slot * resource::kWords * 4 + 24, 0); }
    uint64_t submit() {
        const uint64_t value = backend->flush();
        std::lock_guard lock(mutex);
        queue.push_back(value);
        cv.notify_all();
        return value;
    }
    void wait(uint64_t value) {
        std::unique_lock lock(mutex);
        cv.wait(lock, [&] { return done >= value; });
    }
    void retirement() {
        for (;;) {
            uint64_t value;
            {
                std::unique_lock lock(mutex);
                cv.wait(lock, [&] { return stop || !queue.empty(); });
                if (queue.empty()) return;
                value = queue.front();
                queue.pop_front();
            }
            backend->wait_for(value);
            backend->retired(value);
            std::lock_guard lock(mutex);
            done = std::max(done, value);
            cv.notify_all();
        }
    }
};

uint64_t hash(const uint8_t* p, size_t n) {
    uint64_t h = 0xCBF29CE484222325ull;
    for (size_t i = 0; i < n; ++i) h = (h ^ p[i]) * 0x100000001B3ull;
    return h;
}

constexpr uint32_t kWidth = 64, kHeight = 32, kPixels = kWidth * kHeight;
constexpr uint32_t kVertices = 9000; // (of the skinned buffers: across many pages)

} // namespace

int main(int argc, char** argv) {
    const int frames = argc > 1 ? std::atoi(argv[1]) : 40;
    const char* save = argc > 2 ? argv[2] : nullptr;
    setenv("TTT2_GPU", "offscreen", 1);
    reserve_guest_memory();
    prepare_guest_memory();
    commit_guest_memory(layout::kMem2Base, layout::kMem2End - layout::kMem2Base);
    commit_guest_memory(layout::kMem1Base, layout::kMem1Size);
    Rig rig;
    rig.extra = std::getenv("TEST_EXTRA_FRAMES") != nullptr;
    if (rig.extra) {
        host::display::Active a = host::display::active();
        a.fps = 120;
        host::display::set_active(a);
    }
    if (std::getenv("TEST_ASYNC_SHADERS") != nullptr) { // (shaders in the background, as phones have them)
        host::display::Active a = host::display::active();
        a.async_shaders = true;
        host::display::set_active(a);
    }
    rig.backend = make_vulkan_backend();
    rig.thread = std::thread([&] { rig.retirement(); });
    using namespace isa;

    // The fetch shaders: R1, R2 from buffers 0 and 1.
    std::vector<uint32_t> cf, clause;
    normal(cf, cf::kVtx, 2, 2);
    normal(cf, cf::kReturn);
    vertex_fetch(clause, 0, 1, 0);
    vertex_fetch(clause, 1, 2, 0);
    const std::vector<uint32_t> fetch = join(cf, clause, 2);
    const uint32_t fs = rig.program(fetch);
    // Skinning: R1 += c0, R2 += c1; both written out (32 bytes a vertex).
    cf.clear(), clause.clear();
    normal(cf, cf::kCallFs);
    alu_clause(cf, 6, 8, 0);
    stream_out(cf, 0, 1, 0xF);
    stream_out(cf, 4, 2, 0xF);
    export_to(cf, cf::kExpDone, cf::kPosition, 60, 1, true);
    add_constant(clause, 1, 1, 0);
    add_constant(clause, 2, 2, 1);
    const std::vector<uint32_t> skin = join(cf, clause, 6);
    const uint32_t vs_skin = rig.program(skin);
    // The same leaving a hole: the last word of each vertex is not written.
    cf[2 * 3 + 1] = (cf[2 * 3 + 1] & ~(0xFu << 12)) | 0x7u << 12;
    const std::vector<uint32_t> skin_hole = join(cf, clause, 6);
    const uint32_t vs_hole = rig.program(skin_hole);
    // Drawing: position R1 from buffer 0, colour R2 from buffer 1 + c0.
    cf.clear(), clause.clear();
    normal(cf, cf::kCallFs);
    alu_clause(cf, 4, 4, 0);
    export_to(cf, cf::kExp, cf::kPosition, 60, 1, false);
    export_to(cf, cf::kExpDone, cf::kParameter, 0, 2, true);
    add_constant(clause, 2, 2, 0);
    const std::vector<uint32_t> draw_code = join(cf, clause, 4);
    const uint32_t vs_draw = rig.program(draw_code);
    // The pixel shader: R0 (the colour) + c0 of its block 1.
    cf.clear(), clause.clear();
    alu_clause(cf, 2, 4, 1);
    export_to(cf, cf::kExpDone, cf::kPixel, 0, 0, true);
    add_constant(clause, 0, 0, 0);
    const std::vector<uint32_t> pixel = join(cf, clause, 2);
    const uint32_t ps = rig.program(pixel);
    // (TEST_NEW_THINGS: another, first seen in the 20th frame, in a depth-tested scene: what a fight brings up.)
    const bool new_things = std::getenv("TEST_NEW_THINGS") != nullptr;
    cf.clear(), clause.clear();
    alu_clause(cf, 2, 8, 1);
    export_to(cf, cf::kExpDone, cf::kPixel, 0, 0, true);
    add_constant(clause, 0, 0, 1);
    add_constant(clause, 0, 0, 0);
    const std::vector<uint32_t> pixel_new = join(cf, clause, 2);
    const uint32_t ps_new = rig.program(pixel_new);

    const auto words = [&](uint32_t n, float scale) {
        std::vector<uint32_t> w(n);
        for (uint32_t& x : w) x = f2u(static_cast<float>(rig.pick(2000)) * scale);
        return w;
    };
    // Memory: three skinned buffers in turn, their source, static scenery with the pixel positions, colours rewritten
    // each frame (three in turn; one of them is never announced), uniform blocks in a ring.
    const uint32_t skinned_size = kVertices * 32 + 5000 * 32;
    uint32_t skinned[3], source, scenery, scenery_colours, moving[3], silent[3], ring[3];
    for (uint32_t& s : skinned) s = rig.alloc(skinned_size, 256), rig.write(s, words(skinned_size / 4, 0.001f)), rig.alloc(rig.pick(9000), 4);
    source = rig.alloc(kVertices * 32);
    rig.write(source, words(kVertices * 8, 0.01f));
    const uint32_t scenery_vertices = 60000;
    scenery = rig.alloc(scenery_vertices * 16, 4);
    {
        std::vector<uint32_t> w;
        for (uint32_t i = 0; i < scenery_vertices; ++i) { // (vertex i: the middle of pixel i mod kPixels, in clip space)
            const uint32_t x = i % kPixels % kWidth, y = i % kPixels / kWidth;
            w.insert(w.end(), {f2u((static_cast<float>(x) + 0.5f) / kWidth * 2 - 1), f2u((static_cast<float>(y) + 0.5f) / kHeight * 2 - 1),
                               f2u(0.5f), f2u(1.0f)});
        }
        rig.write(scenery, w);
    }
    rig.alloc(40u << 20); // (elsewhere)
    scenery_colours = rig.alloc(scenery_vertices * 16, 4);
    rig.write(scenery_colours, words(scenery_vertices * 4, 0.01f));
    const uint32_t moving_vertices = 12000;
    for (uint32_t& m : moving) m = rig.alloc(moving_vertices * 16, 4);
    for (uint32_t& m : silent) m = rig.alloc(moving_vertices * 16, 4), rig.write(m, words(moving_vertices * 4, 0.01f));
    const uint32_t ring_size = 512 * 64;
    for (uint32_t& r : ring) r = rig.alloc(ring_size);
    const uint32_t indices = rig.alloc(kPixels * 2 * 3, 4), target = rig.alloc(kPixels * 16, 0x800);

    const bool spared = std::getenv("TEST_SPARED") != nullptr || new_things;
    const uint32_t depth_buffer = rig.alloc(kPixels * 4 * 4, 0x800);
    const uint32_t screen = rig.alloc(kPixels * 16 * 4, 0x800);
    const char* const widths = std::getenv("TEST_WIDTHS");
    const uint32_t shown = widths ? rig.alloc(kPixels * 16 * 4, 0x800) : screen;
    const auto surface = [&](uint32_t at, uint32_t height, uint32_t width = kWidth) {
        gx2::ColorBuffer b{};
        b.surface.dim = 1;
        b.surface.width = b.surface.pitch = width;
        b.surface.height = height;
        b.surface.depth = b.surface.mip_levels = 1;
        b.surface.format = 0x823; // (four floats)
        b.surface.use = 3;
        b.surface.image = at;
        b.surface.tile_mode = 1;
        b.surface.alignment = 0x100;
        b.cb_color_size = (width / 8 - 1) | (width * height / 64 - 1) << 10;
        b.cb_color_info = 0x23u << 2 | 1u << 8 | 7u << 12;
        return b;
    };
    const auto registers = [&] {
        using namespace latte;
        rig.set(reg::VGT_PRIMITIVE_TYPE, 1); // points
        rig.set(reg::PA_SU_POINT_SIZE, 8u << 16 | 8u);
        rig.set(reg::PA_SU_POINT_MINMAX, 0xFFFFu << 16);
        rig.set(reg::SQ_PGM_RESOURCES_VS, 8);
        rig.set(reg::SQ_PGM_RESOURCES_PS, 8);
        rig.set(reg::SQ_PGM_START_FS, fs >> 8);
        rig.set(reg::SQ_PGM_START_FS + 4, static_cast<uint32_t>(fetch.size() * 4 / 8));
        rig.set(reg::SQ_PGM_START_PS, ps >> 8);
        rig.set(reg::SQ_PGM_START_PS + 4, static_cast<uint32_t>(pixel.size() * 4 / 8));
        rig.set(reg::SPI_VS_OUT_ID_0, 0xFFFFFF01u);
        rig.set(reg::SPI_PS_INPUT_CNTL_0, 1);
        rig.set(reg::SPI_PS_IN_CONTROL_0, 1);
        rig.set(reg::CB_SHADER_MASK, 0xF);
        rig.set(reg::CB_TARGET_MASK, 0xF);
        rig.set(reg::CB_COLOR0_BASE, target >> 8);
        rig.set(reg::CB_COLOR0_SIZE, (kWidth / 8 - 1) | (kPixels / 64 - 1) << 10);
        rig.set(reg::CB_COLOR0_INFO, 0x23u << 2 | 1u << 8 | 7u << 12);
        rig.set(reg::PA_CL_VTE_CNTL, 0x3F);
        rig.set(reg::PA_CL_VPORT_XSCALE_0, f2u(kWidth / 2.0f));
        rig.set(reg::PA_CL_VPORT_XSCALE_0 + 4, f2u(kWidth / 2.0f));
        rig.set(reg::PA_CL_VPORT_XSCALE_0 + 8, f2u(kHeight / 2.0f));
        rig.set(reg::PA_CL_VPORT_XSCALE_0 + 12, f2u(kHeight / 2.0f));
        rig.set(reg::PA_CL_VPORT_XSCALE_0 + 16, f2u(0.5f));
        rig.set(reg::PA_CL_VPORT_XSCALE_0 + 20, f2u(0.5f));
        for (uint32_t s : {reg::PA_SC_GENERIC_SCISSOR_TL, reg::PA_SC_VPORT_SCISSOR_0_TL}) {
            rig.set(s, 0);
            rig.set(s + 4, kHeight << 16 | kWidth);
        }
        rig.set(reg::SX_ALPHA_TEST_CONTROL, 0);
        rig.set(reg::CB_COLOR_CONTROL, 0xCCu << 16);
        rig.set(reg::VGT_DMA_NUM_INSTANCES, 1);
    };
    registers();

    uint64_t fence[3] = {}, picture = 0;
    for (int frame = 0; frame < frames; ++frame) {
        const uint32_t turn = static_cast<uint32_t>(frame) % 3, before = (turn + 2) % 3;
        rig.wait(fence[turn]); // (the title waits until the GPU is done with this turn's memory)
        // The title writes this frame's memory.
        rig.write(moving[turn], words(moving_vertices * 4, 0.02f));
        if (frame % 2 == 0) { // (never announced)
            const auto w = words(moving_vertices * 4, 0.03f);
            std::memcpy(guest_pointer(silent[turn]), w.data(), w.size() * 4);
        }
        uint32_t ring_at = ring[turn];
        std::vector<uint32_t> ring_words = words(ring_size / 4, 0.001f);
        std::memcpy(guest_pointer(ring[turn]), ring_words.data(), ring_size);
        rig.backend->cpu_wrote(ring[turn], ring_size);
        const auto block = [&](uint32_t cache, uint32_t size, uint32_t bank) {
            rig.set(cache + bank * 4, ring_at >> 8);
            rig.set(size + bank * 4, 1 + rig.pick(2));
            ring_at += 256;
        };
        // Skinning, in parts, into this turn's buffer from the last's and the source.
        rig.set(reg::VGT_STRMOUT_EN, 1);
        rig.set(reg::VGT_STRMOUT_BUFFER_EN, 1);
        rig.set(reg::VGT_STRMOUT_VTX_STRIDE_0, 8);
        rig.set(reg::VGT_STRMOUT_BUFFER_BASE_0, skinned[turn] >> 8);
        rig.set(reg::VGT_STRMOUT_BUFFER_SIZE_0, skinned_size / 4);
        rig.set(reg::PA_CL_CLIP_CNTL, 1u << 22);
        for (uint32_t part = 0, first = 0; first < kVertices; ++part) {
            const uint32_t count = std::min(500 + rig.pick(2500), kVertices - first);
            const bool hole = part % 3 == 2;
            rig.set(reg::SQ_PGM_START_VS, (hole ? vs_hole : vs_skin) >> 8);
            rig.set(reg::SQ_PGM_START_VS + 4, static_cast<uint32_t>(skin.size() * 4 / 8));
            rig.set(reg::VGT_STRMOUT_BUFFER_OFFSET_0, first * 8);
            rig.buffer(resource::kVsAttrib, skinned[before] + first * 32, skinned_size - first * 32, 32);
            rig.buffer(resource::kVsAttrib + 1, source + first * 32, (kVertices - first) * 32, 32);
            block(reg::SQ_ALU_CONST_CACHE_VS_0, reg::SQ_ALU_CONST_BUFFER_SIZE_VS_0, 0);
            rig.draw(Draw{Draw::kAuto, count, 0, 1, false});
            first += count;
            if (rig.pick(4) == 0) rig.submit();
        }
        rig.set(reg::VGT_STRMOUT_EN, 0);
        rig.set(reg::VGT_STRMOUT_BUFFER_EN, 0);
        rig.set(reg::PA_CL_CLIP_CNTL, 0);
        rig.set(reg::SQ_PGM_START_VS, vs_draw >> 8);
        rig.set(reg::SQ_PGM_START_VS + 4, static_cast<uint32_t>(draw_code.size() * 4 / 8));
        // Draws: each some pixels, their colours from each kind of buffer.
        const uint32_t draws = 40;
        const uint32_t width = widths && frame / std::atoi(widths) % 2 ? kWidth * 3 / 4 : kWidth;
        if (spared) {
            const gx2::ColorBuffer b = surface(screen, kHeight * 4, width);
            for (uint32_t s : {reg::PA_SC_GENERIC_SCISSOR_TL, reg::PA_SC_VPORT_SCISSOR_0_TL}) rig.set(s + 4, kHeight << 16 | width);
            const float grey[4] = {0.25f, 0.5f, 0.125f * static_cast<float>(frame % 7), 1.0f};
            rig.backend->clear_color(rig.regs, b, grey);
            rig.set(reg::CB_COLOR0_BASE, screen >> 8);
            rig.set(reg::CB_COLOR0_SIZE, uint32_t{b.cb_color_size});
            if (new_things) { // (four bytes a pixel of depth, tested, everything passes)
                rig.set(reg::DB_DEPTH_BASE, depth_buffer >> 8);
                rig.set(reg::DB_DEPTH_SIZE, uint32_t{b.cb_color_size});
                rig.set(reg::DB_DEPTH_INFO, 6);
                rig.set(reg::DB_DEPTH_CONTROL, 1u << 1 | 7u << 4);
            }
        }
        std::vector<uint16_t> list(kPixels * 3);
        for (uint32_t i = 0; i < draws; ++i) {
            block(reg::SQ_ALU_CONST_CACHE_VS_0, reg::SQ_ALU_CONST_BUFFER_SIZE_VS_0, 0);
            block(reg::SQ_ALU_CONST_CACHE_PS_0, reg::SQ_ALU_CONST_BUFFER_SIZE_PS_0, 1);
            const uint32_t kind = i % 5;
            if (new_things) {
                const bool fresh = frame >= 20 && kind == 3;
                rig.set(reg::SQ_PGM_START_PS, (fresh ? ps_new : ps) >> 8);
                rig.set(reg::SQ_PGM_START_PS + 4, static_cast<uint32_t>((fresh ? pixel_new : pixel).size() * 4 / 8));
            }
            const uint32_t have = kind == 0 ? kVertices : kind == 1 ? scenery_vertices : moving_vertices;
            const uint32_t from = kind == 0 ? skinned[turn] : kind == 1 ? scenery_colours : kind == 2 ? moving[turn] : kind == 3 ? silent[turn] : skinned[before];
            const uint32_t vertices = kind == 4 ? kVertices : have, stride = kind == 0 || kind == 4 ? 32 : 16;
            const uint32_t base = rig.pick(vertices - 3000);
            rig.buffer(resource::kVsAttrib, scenery, scenery_vertices * 16, 16);
            rig.buffer(resource::kVsAttrib + 1, from, vertices * stride, stride);
            rig.set(reg::SQ_VTX_BASE_VTX_LOC, base);
            const uint32_t count = 1 + rig.pick(400);
            if (rig.pick(2) == 0) {
                rig.draw(Draw{Draw::kAuto, count, 0, 1, false});
            } else { // (indexed: points here and there)
                const uint32_t low = rig.pick(1000);
                std::vector<uint16_t> index(count);
                for (uint16_t& x : index) x = static_cast<uint16_t>(low + rig.pick(1500));
                rig.set(reg::VGT_DMA_INDEX_TYPE, 0);
                std::memcpy(guest_pointer(indices), index.data(), count * 2); // (read as the draw is made)
                rig.draw(Draw{Draw::kIndexBuffer, count, indices, 1, false});
            }
            rig.set(reg::SQ_VTX_BASE_VTX_LOC, 0);
            if (rig.pick(12) == 0) rig.submit();
        }
        if (spared) {
            const gx2::ColorBuffer from = surface(screen, kHeight * 4, width), to = surface(target, kHeight);
            if (widths) { // (what the scene does not cover is black, and the shown one always there)
                const float black[4] = {0, 0, 0, 1};
                rig.backend->clear_color(rig.regs, to, black);
                rig.backend->clear_color(rig.regs, surface(shown, kHeight * 4), black);
            }
            rig.backend->copy_to_scan_buffer(surface(shown, kHeight * 4), 1);
            gx2::Surface top = from.surface; // (as high as the target copied into)
            top.height = kHeight;
            rig.backend->copy_surface(top, 0, 0, to.surface, 0, 0);
        }
        rig.swap();
        fence[turn] = rig.submit();
        rig.wait(fence[turn]);
        const uint64_t p = hash(static_cast<const uint8_t*>(guest_pointer(target)), kPixels * 16);
        const uint64_t s = hash(static_cast<const uint8_t*>(guest_pointer(skinned[turn])), skinned_size);
        std::printf("frame %d: picture %016llx stream-out %016llx\n", frame, static_cast<unsigned long long>(p),
                    static_cast<unsigned long long>(s));
        picture ^= p;
        if (save != nullptr) {
            if (std::FILE* f = std::fopen((std::string(save) + "/" + std::to_string(frame) + ".bin").c_str(), "wb")) {
                std::fwrite(guest_pointer(target), 1, kPixels * 16, f);
                std::fwrite(guest_pointer(skinned[turn]), 1, skinned_size, f);
                std::fclose(f);
            }
        }
    }
    if (rig.extra) std::fprintf(stderr, "test: %u extra frames drawn\n", rig.replays);
    {
        std::lock_guard lock(rig.mutex);
        rig.stop = true;
        rig.cv.notify_all();
    }
    rig.thread.join();
    std::fflush(stdout);
    std::_Exit(picture == 0 ? 1 : 0);
}
