// (CATONIX) launcher/builder/src/compile_key.h: which files of the kit make the game's code compile again, and the
// keys of builds 10 to 23 still taken. `compile_key_test INCLUDE [KIT...]`: the repository's runtime/include, and
// unpacked kits of older builds, whose key (as those builds wrote it) must be one of the old ones.
#include "compile_key.h"

#include <cstdio>

namespace fs = std::filesystem;
namespace {
int failures = 0;
void check(const char* what, bool ok) {
    std::printf("%-88s %s\n", what, ok ? "ok" : "WRONG");
    failures += !ok;
}
std::string bytes(const fs::path& p) {
    std::ifstream in(p, std::ios::binary);
    return {std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>()};
}
std::string digest(const fs::path& p) { // (made-up kits: the bytes themselves do)
    return std::to_string(std::hash<std::string>{}(bytes(p)));
}
std::string sha(const fs::path& p) {
    FILE* f = popen(("sha256sum '" + p.string() + "'").c_str(), "r");
    char hex[65] = {};
    if (std::fread(hex, 1, 64, f) != 64) hex[0] = 0;
    pclose(f);
    return hex;
}
void put(const fs::path& p, const std::string& text) {
    fs::create_directories(p.parent_path());
    std::ofstream(p, std::ios::binary) << text;
}
} // namespace

int main(int argc, char** argv) {
    const fs::path include = argv[1], kit = fs::temp_directory_path() / "compile_key_test";
    fs::remove_all(kit);
    fs::create_directories(kit / "include");
    fs::copy(include, kit / "include", fs::copy_options::recursive);
    put(kit / "clang/include/stdint.h", "a"), put(kit / "sysroot/usr/include/math.h", "b"), put(kit / "NOTICE", "n");
    put(kit / "lib/libttt2_runtime.a", "r"), put(kit / "kit.ini", "k"), put(kit / "VERSION", "1"), put(kit / ".unpacked", "1");
    const auto key = [&] { return compile_key::lines(compile_key::files_read(kit, digest)); };
    const std::set<std::string> headers = compile_key::headers_read(kit);
    check("the generated code reads ppc_ops.h, generated.h and ppc_context.h, no other of the kit's own",
          headers == std::set<std::string>{"include/cafe/generated.h", "include/cafe/ppc_context.h", "include/cafe/ppc_ops.h"});
    const std::string first = key();
    for (const char* rel : {"include/cafe/runtime.h", "include/cafe/guest.h", "include/cafe/new.h", "lib/libttt2_runtime.a", "kit.ini", "VERSION", "NOTICE", ".unpacked"})
        put(kit / rel, bytes(kit / rel) + "\n// changed\n");
    check("the runtime changed, its headers, the version, the notice: only linked again", key() == first);
    for (const char* rel : {"include/cafe/ppc_ops.h", "include/cafe/ppc_context.h", "include/cafe/generated.h", "clang/include/stdint.h", "sysroot/usr/include/math.h"}) {
        const std::string was = bytes(kit / rel);
        put(kit / rel, was + "\n");
        check((std::string(rel) + " changed: compiled again").c_str(), key() != first);
        put(kit / rel, was);
    }
    put(kit / "include/cafe/ppc_context.h", "  #  include \"cafe/guest.h\"\n");
    check("a header one of them includes later counts from then on", compile_key::headers_read(kit).contains("include/cafe/guest.h") &&
                                                                         compile_key::headers_read(kit).contains("include/cafe/runtime.h"));
    fs::remove_all(kit);
    for (int i = 2; i < argc; ++i) {
        std::string old; // (as builds 10 to 23 had it: every file but the linked ones)
        for (const std::string& rel : compile_key::files_in(argv[i])) old += "file " + rel + " " + sha(fs::path(argv[i]) / rel) + "\n";
        bool found = false;
        for (int k = 2; k < argc; ++k)
            for (const auto& files : compile_key::old_files(compile_key::files_read(argv[k], sha))) found = found || compile_key::lines(files) == old;
        const auto now = compile_key::old_files(compile_key::files_read(argv[argc - 1], sha));
        const bool last = compile_key::lines(now[0]) == old || compile_key::lines(now[1]) == old;
        check((std::string(argv[i]) + ": its key is taken by the last kit given").c_str(), found && last);
    }
    std::printf(failures ? "compile key: %d WRONG\n" : "compile key: ALL OK\n", failures);
    return failures != 0;
}
