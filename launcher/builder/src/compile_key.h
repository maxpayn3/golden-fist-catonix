#pragma once

// (CATONIX) Which files of the kit the game's compiled code depends on, for the compiled files kept between builds
// (main.cpp, --objects-cache; tests/compile_key_test.cpp).
//
// Compiling the game takes a phone one to two hours, linking it a minute. The kept files are linked again when what they
// were compiled from is the same: the compiler, its arguments, and the files the compiler reads. Those are the
// toolchain's (sysroot/, clang/) and, of include/cafe, only the headers the generated code includes: cafe-recomp writes
// #include "cafe/ppc_ops.h" and "cafe/generated.h", and they include each other and ppc_context.h. The kit's other
// headers (runtime.h, guest.h, ...) are the runtime's own.
//
// Builds 10 to 23 took every header of the kit into the key, and the NOTICE. Build 23 declared one function in
// runtime.h, and every phone compiled all 259 files again for nothing. Keys written that way are still taken
// (old_files): what differed between those builds was that one header, in two versions.

#include <algorithm>
#include <array>
#include <filesystem>
#include <fstream>
#include <functional>
#include <set>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace compile_key {

namespace fs = std::filesystem;
using Digest = std::function<std::string(const fs::path&)>; // a file's SHA-256, hex
using Files = std::vector<std::pair<std::string, std::string>>; // path in the kit, digest

inline bool only_linked(const std::string& rel) {
    return rel.starts_with("lib/") || rel == "kit.ini" || rel == "VERSION" || rel == ".unpacked";
}

// The headers of include/ the generated code reads, by path in the kit ("include/cafe/ppc_ops.h").
inline std::set<std::string> headers_read(const fs::path& kit) {
    std::set<std::string> out;
    std::vector<std::string> next{"include/cafe/ppc_ops.h", "include/cafe/generated.h"};
    while (!next.empty()) {
        const std::string rel = next.back();
        next.pop_back();
        std::ifstream in(kit / rel);
        if (!in || !out.insert(rel).second) continue;
        for (std::string line; std::getline(in, line);) {
            const size_t hash = line.find_first_not_of(" \t");
            if (hash == std::string::npos || line[hash] != '#') continue;
            const size_t word = line.find_first_not_of(" \t", hash + 1);
            if (word == std::string::npos || line.compare(word, 7, "include") != 0) continue;
            const size_t from = line.find("cafe/", word), to = line.find_first_of("\">", from == std::string::npos ? 0 : from);
            if (from != std::string::npos && to != std::string::npos) next.push_back("include/" + line.substr(from, to - from));
        }
    }
    return out;
}

inline std::vector<std::string> files_in(const fs::path& kit) {
    std::vector<std::string> files;
    std::error_code ec;
    for (auto it = fs::recursive_directory_iterator(kit, ec); !ec && it != fs::recursive_directory_iterator(); it.increment(ec)) {
        if (!it->is_regular_file(ec) || it->is_symlink(ec)) continue;
        const std::string rel = it->path().lexically_relative(kit).generic_string();
        if (!only_linked(rel)) files.push_back(rel);
    }
    std::sort(files.begin(), files.end());
    return files;
}

// What compiling the generated code reads.
inline Files files_read(const fs::path& kit, const Digest& digest) {
    const std::set<std::string> headers = headers_read(kit);
    Files out;
    for (const std::string& rel : files_in(kit)) {
        if (rel == "NOTICE" || (rel.starts_with("include/") && !headers.contains(rel))) continue;
        out.emplace_back(rel, digest(kit / rel));
    }
    return out;
}

// The files as the key of builds 10 to 23 had them, in each version there was: this kit's own for what the generated
// code reads, those builds' for the rest.
inline std::array<Files, 2> old_files(const Files& read) {
    static constexpr std::string_view kRuntime[2] = {
        "88fd73a0b2eeea6762b7a8dff3c07d5fbd55a60dbce0bfbff0e5ae436d2ed648",  // builds 10 to 22
        "60429548429c896f9beb56afec366890588d63a060829ff94b0f1cf816f07d94"}; // build 23
    static constexpr std::pair<std::string_view, std::string_view> kRest[] = {
        {"NOTICE", "b627f623ae6ca27f1eb58c04753ff875e17f8d740f6df775bf23d7ea85139204"},
        {"include/cafe/export.h", "56dad8e4b041cc25d6859d10e20a520aa776e3adb5e9b0647ea30eadede359fd"},
        {"include/cafe/guest.h", "25183476cfaea080fe09fba64f8ce60aa3816594897070f3e726f5b5536a5421"},
        {"include/cafe/input.h", "ec6f91833ea91c3b4c3274a69f3708c64f9d6462116e1963bdf01c5b61f6573a"},
        {"include/cafe/layout.h", "ecf3f310fac90a8f60345e981c5b5d8845366014f57c8f401b43ee2dd7ad7b68"},
        {"include/cafe/sysmem.h", "6ca7d362faed5ea2f45c55ec4e3cafb79d995bd1b4ce476458b0cbd19ef9ac5c"},
        {"include/cafe/vfs.h", "559097ddd6c5c3b99faaa5f815d53d1f51be8489aceef4371fcb89a75ff2e066"}};
    std::array<Files, 2> out;
    for (size_t i = 0; i < out.size(); ++i) {
        out[i] = read;
        out[i].emplace_back("include/cafe/runtime.h", kRuntime[i]);
        for (const auto& [rel, digest] : kRest) out[i].emplace_back(rel, digest);
        std::sort(out[i].begin(), out[i].end());
    }
    return out;
}

inline std::string lines(const Files& files) {
    std::string out;
    for (const auto& [rel, digest] : files) out += "file " + rel + " " + digest + "\n";
    return out;
}

} // namespace compile_key
