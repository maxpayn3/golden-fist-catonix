// Whose big portrait the select screen sets (runtime/src/title/select_portrait.h).
// clang++ -std=c++20 -Iruntime/src tests/select_portrait_test.cpp && ./a.out
#include "title/select_portrait.h"

#include <cstdio>

static bool ok = true;
static void check(bool good, const char* what) {
    std::printf("%-88s %s\n", what, good ? "ok" : "FAILED");
    ok = ok && good;
}

int main() {
    // The places by player and member: 0 1 / 2 3, or 0 2 / 1 3 (what the title uses is not known here).
    for (const bool across : {false, true}) {
        const auto place = [&](uint32_t p, uint32_t m) { return across ? p + 2 * m : 2 * p + m; };
        {
            SelectPortraits s; // nothing seen before: the screen opens with two added fighters
            s.turn(1, {0, 0}, {true, true});
            const int a = s.member(1, place(1, 0), 0), b = s.member(1, place(1, 1), 0);
            check(a == 0 && b == 1, "two added fighters at once: each their own");
            s.turn(1, {0, 0}, {false, true});
            check(s.member(1, place(1, 1), 0) == 1, "the second changes to another added one: the second's");
            s.turn(1, {0, 0}, {true, false});
            check(s.member(1, place(1, 0), 0) == 0, "the first changes: the first's");
        }
        {
            SelectPortraits s; // learnt from a team with a TTT2 fighter
            s.turn(0, {17, 0}, {true, true});
            check(s.member(0, place(0, 0), 17) == 0 && s.member(0, place(0, 1), 0) == 1, "a TTT2 fighter and an added one");
            s.turn(0, {0, 0}, {true, true});
            check(s.member(0, place(0, 1), 0) == 1 && s.member(0, place(0, 0), 0) == 0, "known places: in any order");
            check(s.member(1, place(0, 0), 0) == -1, "another player's turn: not told");
            s.close();
            check(s.member(0, place(0, 0), 0) == -1, "outside the cursors: not told");
        }
    }
    {
        SelectPortraits s; // (one place for both: then the order says it)
        s.turn(0, {5, 0}, {true, true});
        s.member(0, 0, 5), s.member(0, 0, 0);
        s.turn(0, {0, 0}, {true, true});
        const int a = s.member(0, 0, 0), b = s.member(0, 0, 0);
        check(a == 0 && b == 1, "a place that is both members': the first call the first's");
        check(s.member(0, 99, 0) == -1 && s.member(0, 1, 7) == -1, "a place or position that is nobody's");
    }
    std::printf(ok ? "select portraits: ALL OK\n" : "select portraits: FAILED\n");
    return ok ? 0 : 1;
}
