// make_wua FOLDER OUT.wua: a folder's files as a .wua (Cemu's ZArchive), for tests with made-up games.
#include <zarchive/zarchivewriter.h>

#include <algorithm>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>
#include <vector>

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    namespace fs = std::filesystem;
    std::ofstream out(argv[2], std::ios::binary);
    ZArchiveWriter z([](int32_t, void*) {},
                     [](const void* data, size_t n, void* to) {
                         static_cast<std::ofstream*>(to)->write(static_cast<const char*>(data), static_cast<std::streamsize>(n));
                     },
                     &out);
    std::vector<fs::path> files;
    for (const auto& e : fs::recursive_directory_iterator(argv[1])) {
        const std::string inside = fs::relative(e.path(), argv[1]).generic_string();
        if (e.is_directory()) z.MakeDir(inside.c_str(), true);
        else files.push_back(e.path());
    }
    std::sort(files.begin(), files.end());
    for (const fs::path& f : files) {
        const std::string inside = fs::relative(f, argv[1]).generic_string();
        std::ifstream in(f, std::ios::binary);
        const std::string data((std::istreambuf_iterator<char>(in)), {});
        if (!z.StartNewFile(inside.c_str())) return 1;
        z.AppendData(data.data(), data.size());
    }
    z.Finalize();
    return out ? 0 : 1;
}
