// (CATONIX) title/step_rate.h: two phones that take each step of a fight together, at made-up speeds and links, and
// what each one's log says of it.
#include "title/step_rate.h"

#include <cmath>
#include <cstdio>
#include <deque>
#include <string>

using cafe::title::StepRate;

namespace {
int failures = 0;

struct Phone {
    double frame; // seconds a title frame takes
    double next = 0;
    uint32_t step = 0;               // the next one
    std::deque<double> buttons;      // when the other's buttons for a step reach this phone
    StepRate rate;
    std::string line;
    double steps = 0, of = 0, frames = 0, without = 0, still = 0;
    unsigned delay = 0; int link = 0;
};

// Each phone sends its buttons for the step `window` after the one it takes, and takes a step in a frame once the
// other's for it are there. (`window`: the title's own; not known. Logs of 23 December: over 344 to 371 ms there and
// back the fight ran at 31 steps a second, so at least 6.)
void run(double a_ms, double b_ms, double round_trip_ms, unsigned window, Phone& a, Phone& b) {
    a.frame = a_ms / 1000, b.frame = b_ms / 1000;
    const double way = round_trip_ms / 2000;
    a.buttons.assign(window, 0), b.buttons.assign(window, 0);
    for (double now = 0; now < 21;) {
        Phone& p = a.next <= b.next ? a : b;
        Phone& q = &p == &a ? b : a;
        now = p.next;
        if (p.step < p.buttons.size() && p.buttons[p.step] <= now) {
            ++p.step;
            p.rate.step();
            // (sent with the next bundle of the title's, one each 30 ms)
            q.buttons.push_back(std::ceil(now / 0.030) * 0.030 + way);
        }
        const std::string line = p.rate.frame(now, 2, static_cast<int>(round_trip_ms));
        if (!line.empty()) p.line = line;
        p.next = now + p.frame;
    }
    for (Phone* p : {&a, &b})
        if (std::sscanf(p->line.c_str(),
                        "fight: %lf steps/s, %lf%% of its speed; %lf title frames/s, %lf of them without a step "
                        "(longest %lf ms); the buttons wait %u frames, link %d ms",
                        &p->steps, &p->of, &p->frames, &p->without, &p->still, &p->delay, &p->link) != 7)
            ++failures, std::printf("not to be read WRONG: %s\n", p->line.c_str());
}

void check(const char* what, bool ok, const Phone& p) {
    std::printf("%-52s %s%s\n", what, p.line.c_str(), ok ? "" : " WRONG");
    failures += !ok;
}
bool near(double a, double b, double by = 0.6) { return std::fabs(a - b) <= by; }
} // namespace

int main() {
    constexpr double kFull = 1001.0 / 60;
    {
        Phone a, b;
        run(kFull, 25, 100, 7, a, b);
        check("the fast phone, with one of 40 frames/s, 100 ms", near(a.steps, 40) && near(a.frames, 59.9) && near(a.without, 19.9), a);
        check("... the slow one: it waits for nobody", near(b.steps, 40) && near(b.frames, 40) && near(b.without, 0), b);
    }
    for (const double ms : {60.0, 100.0, 150.0}) {
        Phone a, b;
        run(kFull, kFull, ms, 7, a, b);
        check("both fast, seven steps sent ahead", near(a.steps, 59.9) && near(a.without, 0) && a.link == ms && a.delay == 2, a);
    }
    {
        Phone a, b;
        run(kFull, kFull, 360, 7, a, b);
        check("both fast, a way too long: both stand still", a.steps < 45 && a.without > 15 && b.without > 15, a);
    }
    {
        StepRate r;
        bool said = false;
        for (double t = 0; t < 30; t += 0.016) said |= !r.frame(t, 2, 100).empty();
        check("no fight: nothing said", !said, Phone{});
        for (double t = 30; t < 33; t += 0.016) r.step(), said |= !r.frame(t, 2, 100).empty();
        for (double t = 33; t < 60; t += 0.016) if (const auto l = r.frame(t, 2, -1); !l.empty()) said = true, std::printf("a fight of 3 s, then none: %s\n", l.c_str());
        failures += !said;
    }
    std::printf(failures ? "step rate: %d WRONG\n" : "step rate: ALL OK\n", failures);
    return failures != 0;
}
