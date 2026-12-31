// (CATONIX) The other ways of a pipeline a driver refuses (runtime/src/gpu/vulkan/other_ways.h): what each makes of a
// shader's text, which are asked for and in what order, and what is kept from one start of the game to the next.

#include "gpu/vulkan/other_ways.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <filesystem>

using namespace cafe::gpu::vk;

#define CHECK(x)                                                    \
    do {                                                            \
        if (!(x)) {                                                 \
            std::printf("FAILED, line %d: %s\n", __LINE__, #x);     \
            std::exit(1);                                           \
        }                                                           \
    } while (0)

int main() {
    const std::string kernel =
        "#version 460\n#extension GL_EXT_buffer_reference : require\n#extension GL_EXT_buffer_reference_uvec2 : require\n"
        "#extension GL_EXT_demote_to_helper_invocation : require\n\n"
        "layout(buffer_reference, std430, buffer_reference_align = 4) readonly buffer GuestWords { uint w[]; };\n"
        "layout(buffer_reference, std430, buffer_reference_align = 16) readonly buffer GuestVec4s { uvec4 v[]; };\n"
        "layout(location = 0) centroid in vec4 v0;\nlayout(location = 1) noperspective centroid in vec4 v1;\n"
        "layout(location = 0) out vec4 o0;\n"
        "uint gload(uvec4 b, uint off, uint n) {\n    GuestWords p = GuestWords(b.xy);\n    return p.w[off];\n}\n"
        "ivec4 kc(uint bank, uint index) {\n    return ivec4(GuestVec4s(uvec2(0)).v[index]);\n}\n"
        "ivec4 R[2];\n";
    const std::string plain = kernel + "void main() {\n    if (v0.x < 0.0) demote;\n    o0 = v1;\n}\n";
    const std::string loads = kernel + "void main() {\n    o0 = vec4(kc(1u, 2u));\n}\n";

    std::string t = other_text(plain, Way::kKill, true);
    CHECK(t.find("demote") == std::string::npos && t.find("discard;") != std::string::npos && t.find("centroid") != std::string::npos);
    t = other_text(plain, Way::kSimple, true);
    CHECK(t.find("centroid") == std::string::npos && t.find("noperspective in vec4 v1") != std::string::npos);
    CHECK(t.find("buffer_reference") == std::string::npos && t.find("gload") == std::string::npos && t.find("kc(") == std::string::npos);
    CHECK(t.find("ivec4 R[2];") != std::string::npos && t.find("o0 = v1;") != std::string::npos);
    t = other_text(loads, Way::kSimple, true); // (what it calls stays, with what that needs)
    CHECK(t.find("ivec4 kc(") != std::string::npos && t.find("GuestVec4s {") != std::string::npos &&
          t.find("GL_EXT_buffer_reference_uvec2") != std::string::npos && t.find("gload") == std::string::npos);
    CHECK(other_text(plain, Way::kCleared, true).find("ivec4 R[2] = ivec4[2](ivec4(0), ivec4(0));") != std::string::npos);
    CHECK(other_text(plain, Way::kShape, true).find("v1") == std::string::npos);
    CHECK(other_text(plain, Way::kShape, false) == plain); // (the vertex shader as it was)

    // A driver that takes nothing but the grey shape: after three pipelines only that is asked for.
    const std::string path = (std::filesystem::temp_directory_path() / "other_ways_test.ways").string();
    std::filesystem::remove(path);
    size_t asked = 0;
    {
        WayMemory m;
        m.open(path, "driver-1");
        for (uint64_t pipeline = 1; pipeline <= 12; ++pipeline) {
            CHECK(m.of(pipeline) == Way::kPlain);
            for (const Way w : m.order()) {
                ++asked;
                m.tried(w, w == Way::kShape);
                if (w == Way::kShape) m.keep(pipeline, w);
            }
        }
        CHECK(asked == 3 * 9 + 9);
        CHECK(m.order() == std::vector<Way>{Way::kShape});
    }
    {
        WayMemory m; // the next start: known, nothing is tried again
        m.open(path, "driver-1");
        for (uint64_t pipeline = 1; pipeline <= 12; ++pipeline) CHECK(m.of(pipeline) == Way::kShape);
        CHECK(m.of(13) == Way::kPlain);
        CHECK(m.order().size() == 9 && m.order().back() == Way::kShape); // a new one is asked for its own picture first
    }
    {
        WayMemory m; // another driver (or an update of it): all anew
        m.open(path, "driver-2");
        CHECK(m.of(1) == Way::kPlain);
        m.tried(Way::kSimple, true); // one that helps is asked for first from then on, and is never given up
        m.keep(1, Way::kSimple);
        for (int i = 0; i < 5; ++i) m.tried(Way::kSimple, false);
        CHECK(m.order().front() == Way::kSimple);
    }
    {
        WayMemory m;
        m.open(path, "driver-2");
        CHECK(m.of(1) == Way::kSimple && m.of(2) == Way::kPlain && m.order().front() == Way::kSimple);
        WayMemory none; // no cache folder: nothing is kept, everything works
        none.open("", "driver-2");
        none.keep(5, Way::kKill);
        CHECK(none.of(5) == Way::kKill);
    }
    std::filesystem::remove(path);
    std::printf("other ways: ok\n");
}
