#pragma once

// (CATONIX) A pipeline the driver refuses, asked for in other words.
//
// Some drivers' compilers fail on shaders that others take: on an Adreno 710
// with the phone's own driver, vkCreateGraphicsPipelines answered
// VK_ERROR_UNKNOWN (-13) for every material of the fighters, and they were
// fought unseen. The answer names no reason, so the same picture is asked for
// in other words, one after the other, until the driver takes one. The last
// does not draw the same picture, but one: the shape in plain grey, better
// than nothing there.
//
// Each way costs such a compiler up to a second, and a fighter has a dozen
// materials: all of them, on the renderer's thread, took longer than the title
// waits for its GPU, and it gave up ("GX2PrintGPUStatus", an assertion). So a
// worker tries them (Renderer::other_ways), a way that never helped is given
// up after three pipelines, and what helped is kept for the next start of the
// game (WayMemory). The log says each time what failed and what helped.
// TTT2_PIPELINE_FAIL=N (tests): the first N ways count as failed.
//
// (No Vulkan here: tests/other_ways_test.cpp.)

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <mutex>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace cafe::gpu::vk {

// (In the file by these numbers: a new one goes before kCount, and kWaysVersion up.)
enum class Way : uint8_t { kPlain, kNoCache, kUnoptimised, kOptimised, kDiscard, kCleared, kOptimisedOnly, kShape, kKill, kSimple, kCount };
constexpr int kWaysVersion = 2;

inline const char* way_name(Way w) {
    switch (w) {
    case Way::kPlain: return "as always";
    case Way::kNoCache: return "without the pipeline cache";
    case Way::kUnoptimised: return "with the driver's optimiser off";
    case Way::kOptimised: return "with its shaders optimised before the driver gets them";
    case Way::kDiscard: return "optimised, discard for demote";
    case Way::kCleared: return "optimised, every register cleared where it is declared";
    case Way::kOptimisedOnly: return "optimised, the driver's optimiser off";
    case Way::kShape: return "as a plain grey shape (its own pixel shader never worked)";
    case Way::kKill: return "optimised, as the SPIR-V of older drivers, with its kill";
    case Way::kSimple: return "optimised, as the SPIR-V of older drivers, its inputs and helpers at their simplest";
    default: return "?";
    }
}

// SPIR-V 1.3, whose `discard` is OpKill: in 1.6, the version of Vulkan 1.3, it is OpTerminateInvocation and `demote`
// is part of the core, instructions a compiler of 2023 may know by name only.
constexpr bool older_spirv(Way w) { return w == Way::kKill || w == Way::kSimple; }

inline void replace_all(std::string& s, std::string_view from, std::string_view to) {
    for (size_t at = s.find(from); at != std::string::npos; at = s.find(from, at + to.size())) s.replace(at, from.size(), to);
}

// The helper function `head...` { ... } of the translator's header taken out where nothing calls `name`.
inline bool drop_unused(std::string& s, std::string_view head, std::string_view name) {
    const size_t at = s.find(head);
    if (at == std::string::npos) return true;
    const size_t end = s.find("\n}\n", at);
    if (end == std::string::npos) return false;
    const size_t called = s.find(name, end);
    if (called != std::string::npos || s.find(name) < at) return false;
    s.erase(at, end + 3 - at);
    return true;
}

// The shader's text said another way; "" where that way has nothing to say about it.
inline std::string other_text(const std::string& glsl, Way way, bool pixel) {
    if (glsl.empty()) return {};
    std::string s = glsl;
    if (way == Way::kDiscard || older_spirv(way)) {
        replace_all(s, "demote;", "discard;");
        replace_all(s, "#extension GL_EXT_demote_to_helper_invocation : require\n", "");
    }
    if (way == Way::kSimple) {
        // (One sample a pixel: a centroid is its middle. Both stages, whose interface must agree.)
        replace_all(s, ") centroid ", ") ");
        replace_all(s, ") noperspective centroid ", ") noperspective ");
        replace_all(s, ") flat centroid ", ") flat ");
        // Loads by address, where only the header has them.
        const bool words = drop_unused(s, "uint gload(uvec4 b, uint off, uint n) {", "gload(");
        const bool vec4s = drop_unused(s, "ivec4 kc(uint bank, uint index) {", "kc(");
        if (words && vec4s && s.find("GuestOut") == std::string::npos) {
            for (const std::string_view line : {"layout(buffer_reference, std430, buffer_reference_align = 4) readonly buffer GuestWords { uint w[]; };\n",
                                                "layout(buffer_reference, std430, buffer_reference_align = 16) readonly buffer GuestVec4s { uvec4 v[]; };\n",
                                                "#extension GL_EXT_buffer_reference : require\n",
                                                "#extension GL_EXT_buffer_reference_uvec2 : require\n"}) {
                replace_all(s, line, "");
            }
        }
    } else if (way == Way::kCleared) {
        // ("ivec4 R[n];": see Translator::run)
        const size_t at = s.find("\nivec4 R["), end = at == std::string::npos ? at : s.find("];", at);
        if (end == std::string::npos) return {};
        const int n = std::atoi(s.c_str() + at + 9);
        if (n <= 0 || n > 256) return {};
        std::string zeros = " = ivec4[" + std::to_string(n) + "](";
        for (int i = 0; i < n; ++i) zeros += i ? ", ivec4(0)" : "ivec4(0)";
        s.insert(end + 1, zeros + ")");
    } else if (way == Way::kShape && pixel) {
        // Its outputs alone, lit by the shape's own slope to the screen.
        std::string outputs, body;
        for (size_t at = s.find("layout(location = "); at != std::string::npos; at = s.find("layout(location = ", at + 1)) {
            const size_t line = s.find('\n', at);
            const std::string text = s.substr(at, line - at);
            const size_t out = text.find(") out ");
            if (out == std::string::npos) continue;
            outputs += text + "\n";
            const std::string type = text.substr(out + 6, text.find(' ', out + 6) - out - 6);
            const std::string name = text.substr(text.rfind(' ') + 1, text.find(';') - text.rfind(' ') - 1);
            body += "    " + name + " = " + (type == "vec4" ? "vec4(vec3(grey), 1.0)" : type + "(0)") + ";\n";
        }
        s = "#version 460\n" + outputs +
            "void main() {\n"
            "    float z = gl_FragCoord.z / max(gl_FragCoord.w, 1e-6);\n"
            "    vec2 slope = vec2(dFdx(z), dFdy(z));\n"
            "    float grey = 0.25 + 0.35 / (1.0 + 40.0 * length(slope));\n" + body + "}\n";
    }
    return s;
}

// What this driver needed: which way for which pipeline, from one start of the game to the next, and which ways are
// worth asking for. From any thread.
class WayMemory {
public:
    // The file (none: nothing is kept) and the driver, whose own ways these are: another driver's file is started again.
    void open(const std::string& path, const std::string& driver) {
        std::lock_guard lock(mutex_);
        path_ = path;
        head_ = "ways " + std::to_string(kWaysVersion) + " " + driver;
        if (path_.empty()) return;
        std::ifstream in(path_);
        std::string line;
        fresh_ = !std::getline(in, line) || line != head_;
        while (!fresh_ && std::getline(in, line)) {
            unsigned long long name = 0;
            int way = 0;
            if (std::sscanf(line.c_str(), "%llx %d", &name, &way) != 2 || way <= 0 || way >= static_cast<int>(Way::kCount)) continue;
            known_[name] = static_cast<Way>(way);
            ++helped_[way];
        }
    }

    Way of(uint64_t pipeline) {
        std::lock_guard lock(mutex_);
        const auto it = known_.find(pipeline);
        return it == known_.end() ? Way::kPlain : it->second;
    }

    void keep(uint64_t pipeline, Way way) {
        std::lock_guard lock(mutex_);
        if (!known_.try_emplace(pipeline, way).second) return;
        if (path_.empty()) return;
        std::ofstream out(path_, fresh_ ? std::ios::trunc : std::ios::app);
        if (fresh_) out << head_ << "\n";
        fresh_ = false;
        char line[40];
        std::snprintf(line, sizeof line, "%016llx %d\n", static_cast<unsigned long long>(pipeline), static_cast<int>(way));
        out << line;
    }

    void tried(Way way, bool worked) {
        std::lock_guard lock(mutex_);
        ++(worked ? helped_ : failed_)[static_cast<int>(way)];
    }

    // The ways to ask for, the likeliest first: what helped most, then each that has not failed three times without
    // ever helping. The grey shape last, always: each pipeline is asked for its own picture before.
    std::vector<Way> order() {
        std::lock_guard lock(mutex_);
        std::vector<Way> ways;
        for (const Way w : {Way::kOptimised, Way::kKill, Way::kSimple, Way::kNoCache, Way::kUnoptimised, Way::kDiscard,
                            Way::kCleared, Way::kOptimisedOnly}) {
            const int i = static_cast<int>(w);
            if (helped_[i] == 0 && failed_[i] >= 3) continue;
            size_t at = 0;
            while (at < ways.size() && helped_[static_cast<int>(ways[at])] >= helped_[i]) ++at;
            ways.insert(ways.begin() + static_cast<std::ptrdiff_t>(at), w);
        }
        ways.push_back(Way::kShape);
        return ways;
    }

private:
    std::mutex mutex_;
    std::string path_, head_;
    bool fresh_ = true;
    std::unordered_map<uint64_t, Way> known_;
    uint32_t helped_[static_cast<int>(Way::kCount)] = {}, failed_[static_cast<int>(Way::kCount)] = {};
};

} // namespace cafe::gpu::vk
