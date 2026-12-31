// (CATONIX) title/online_match.h: what two phones tell each other of their added fighters, and that both decide alike.
#include "title/online_match.h"

#include <cstdio>
#include <vector>

using namespace cafe::title::online_match;

int main() {
    int failures = 0;
    const auto check = [&](const char* what, bool ok) {
        std::printf("%-86s %s\n", what, ok ? "ok" : "WRONG");
        failures += !ok;
    };
    // the text
    Told a{{{{"clv", 0, "", 11, "Clay Vale"}, {}}}, {{"clv", {4, 9, 0x1234}}, {"zzq", {}}}};
    Told b{{{{"nct", 1, "ncb", 9, "Night Knight"}, {"nsa", 0, "", 3, "NSA"}}}, {}};
    check("a text read back is the same", read(text_of(a)) == a && read(text_of(b)) == b);
    check("nobody picked, nothing asked", read(text_of({})) == Told{});
    Told odd{{{{"clv", 0, "", 11, " \xE3\x82\xAF Mr: X, the_2nd  of a very long name"}, {}}}, {}};
    check("a name the relay's lines can hold", text_of(odd) == "2 clv:0:-:11:Mr_X_the_2nd_of_a_very_l - -");
    check("a name of nothing readable: the code", plain_name("\xE3\x82\xAF", "clv") == "CLV" && plain_name("", "abc") == "ABC");
    for (const char* bad : {"", "1 - - -", "2 - -", "2 clv - -", "2 clv:2:-:3:X - -", "2 clv:0:-:63:X - -", "2 CLV:0:-:3:X - -",
                            "2 clv:0:-:-3:X - -", "2 - - clv", "2 - - clv:", "2 - - clv:1:2", "2 - - clv:1:2:12", "2 - - clv:128:2:0123456789abcdef",
                            "2 clv:0:xx:3:X - -", "2 clv:99999999999:-:3:X - -", "2 - - clv:1:2:0123456789ABCDEF",
                            "2 - - aaa:-,bbb:-,ccc:-,ddd:-,eee:-,fff:-,ggg:-,hhh:-,iii:-"})
        check((std::string("not read: \"") + bad + "\"").c_str(), !read(bad));

    // names in a pack
    const auto name = [](const char* ini) {
        std::istringstream in(ini);
        return name_in(in, "abc");
    };
    check("the importer's first line", name("# Clay Vale, from SOME GAME (made on this machine)\ncode = abc\n") == "Clay Vale");
    check("a pack's own name line", name("# Whatever, from X\ncode = abc\nname = My Fighter # mine\n") == "My Fighter");
    check("neither: the code", name("code = abc\n") == "ABC" && name("# a remark\ncode = abc\n") == "ABC" && name("") == "ABC");

    // the print: the same moves made for place 1 (row 64) and place 7 (row 71), and by chance numbers of both
    const auto file = [](uint32_t row, uint32_t id, int change) {
        std::vector<uint8_t> out;
        for (uint32_t i = 0; i < 500; ++i) {
            uint32_t v = i * 40503u & 0xFFFF;
            if (i % 5 == 0) v = row;
            if (i % 11 == 0) v = id << 8 | 3;
            if (i % 9 == 0) v = i % 130;
            if (change == static_cast<int>(i)) v ^= 0x100;
            out.push_back(static_cast<uint8_t>(v >> 8)), out.push_back(static_cast<uint8_t>(v));
        }
        return out;
    };
    const Place one{64, 65}, seven{71, 71};
    const auto x = file(64, 65, -1), y = file(71, 71, -1), z = file(71, 71, 23);
    check("one fighter at two places: the same print", print_of(x, one, seven, 1) == print_of(y, seven, one, 1));
    check("... and not without the other's place", print_of(x, one, one, 1) != print_of(y, seven, seven, 1));
    check("one number changed: another print", print_of(x, one, seven, 1) != print_of(z, seven, one, 1));
    check("a longer file: another print", [&] { auto w = x; w.push_back(0); return print_of(w, one, one, 1) != print_of(x, one, one, 1); }());

    // the decision, on both phones
    const auto both = [](const Haves& p, const Haves& q) { return std::pair{verdict("clv", p, q), verdict("clv", q, p)}; };
    using V = Verdict;
    check("nothing said yet", both({}, {}) == std::pair{V::kPending, V::kPending});
    check("places told, prints for them not yet", both({{"clv", {1, 1, 5}}}, {{"clv", {7, 7, 6}}}) == std::pair{V::kPending, V::kPending});
    check("one has answered for the other's place", both({{"clv", {1, 1, 5}}}, {{"clv", {7, 1, 6}}}) == std::pair{V::kPending, V::kPending});
    check("both have: the same", both({{"clv", {1, 7, 8}}}, {{"clv", {7, 1, 8}}}) == std::pair{V::kSame, V::kSame});
    check("both have: other files", both({{"clv", {1, 7, 8}}}, {{"clv", {7, 1, 9}}}) == std::pair{V::kDiffers, V::kDiffers});
    check("the same place on both", both({{"clv", {3, 3, 8}}}, {{"clv", {3, 3, 8}}}) == std::pair{V::kSame, V::kSame});
    check("one has none", both({{"clv", {3, 3, 8}}}, {{"clv", {}}}) == std::pair{V::kOtherLacks, V::kThisLacks});
    std::printf(failures ? "online match: %d WRONG\n" : "online match: ALL OK\n", failures);
    return failures != 0;
}
