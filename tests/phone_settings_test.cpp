// (CATONIX) The display settings as a phone reads them (host/display_settings.h with TTT2_PHONE_SETTINGS): shaders in
// the background from the start, also for a file from before build 21, and as the player chose from then on.
#include "host/display_settings.h"

#include <cstdio>

namespace display = cafe::host::display;

int main() {
    int failed = 0;
    const auto check = [&](bool ok, const char* what) {
        if (!ok) std::fprintf(stderr, "FAILED: %s\n", what), ++failed;
    };
    check(display::Settings{}.async_shaders && display::parse("").settings.async_shaders, "a new phone: yes");
    check(display::parse("async_shaders = no\nshow_fps = yes\n").settings.async_shaders, "build 20's file: yes");
    check(display::parse("async_shaders = yes\n").settings.async_shaders, "chosen in build 20: yes");
    display::Settings off;
    off.async_shaders = false;
    check(display::parse(display::format(off)).settings == off, "chosen now: no, and kept");
    check(display::parse(display::format({})).settings == display::Settings{}, "the defaults written and read");
    std::puts(failed ? "phone settings: FAILED" : "phone settings: ALL OK");
    return failed != 0;
}
