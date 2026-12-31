// The cat's black line casts no shadow (runtime/src/title/black_line.h, runtime/src/gpu/shadowless_draws.h): on his own
// model as body.py makes it (black_line_test.sh writes it, with a made-up donor's skeleton and material) and on what the
// phone draws of it (title/fighter_detail.h, the reduced model).
//   black_line_test MODEL.nud SKELETON.bon
#include "title/black_line.h"

#include "gpu/shadowless_draws.h"
#include "title/fighter_detail.h"

#include <cstdio>
#include <fstream>
#include <iterator>

using namespace cafe::title;

namespace {
int failures = 0;
void check(bool ok, const char* what) {
    std::printf("%s %s\n", ok ? "ok  " : "FAIL", what);
    failures += !ok;
}
std::vector<uint8_t> read(const char* path) {
    std::ifstream in(path, std::ios::binary);
    return std::vector<uint8_t>(std::istreambuf_iterator<char>(in), {});
}

std::vector<uint8_t> guest;
constexpr uint32_t kGuest = 0x30000000;
const uint8_t* at(uint32_t address, uint32_t bytes) {
    return address < kGuest || address - kGuest + uint64_t{bytes} > guest.size() ? nullptr : guest.data() + (address - kGuest);
}

// Every polygon of `drawn` as the title draws it, its indices copied to guest memory: the lines are known, nothing else.
void drawn_as(const unblurred::Polygons& lines, const std::vector<uint8_t>& drawn, const char* what) {
    const auto all = unblurred::polygons(drawn, {});
    bool right = all.size() == 7;
    for (size_t k = 0; k < all.size(); ++k) {
        guest = all[k].second;
        const uint32_t count = static_cast<uint32_t>(guest.size() / 2);
        right = right && lines.find(at, kGuest, count) == (k == 1 || k == 3 || k == 5);
    }
    check(right, what);
}
} // namespace

int main(int argc, char** argv) {
    if (argc != 3) return 2;
    const auto model = read(argv[1]), skeleton = read(argv[2]);
    // body, its line, fish, its line, milk, its line, his closed eyes (a skin 1 % of his size over the face: no line)
    check(black_line::lines(model) == std::vector<size_t>{1, 3, 5}, "the three lines are found, nothing else");
    unblurred::Polygons lines;
    check(black_line::add(lines, model, model) == 3, "the lines' polygons");
    drawn_as(lines, model, "the whole model: the lines alone cast no shadow");

    fighter_detail::Options options;
    options.budget = 9000;
    std::string log;
    const auto reduced = fighter_detail::reduce({{"ctx.nud", model}}, skeleton, "ctx", options, &log);
    check(reduced.size() == 1, "his model is reduced");
    if (reduced.size() == 1) {
        const auto& less = reduced.begin()->second;
        check(less != model, "... to another one");
        unblurred::Polygons of_less;
        check(black_line::add(of_less, model, less) == 3, "the reduced model's lines, by their places");
        drawn_as(of_less, less, "the reduced model: the lines alone cast no shadow");
    }

    std::vector<uint8_t> cut(model.begin(), model.begin() + static_cast<std::ptrdiff_t>(model.size() / 2));
    check(black_line::lines(cut).empty() && black_line::lines({}).empty(), "a file cut short: none");

    using cafe::gpu::shadow_pass;
    check(shadow_pass(0) && !shadow_pass(1) && !shadow_pass(2), "a shadow map's pass: depth alone");
    std::printf(failures ? "%d FAILED\n" : "ALL OK\n", failures);
    return failures != 0;
}
