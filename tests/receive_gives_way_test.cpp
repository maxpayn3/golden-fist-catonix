// (CATONIX) The title's receive thread waits for a datagram with a mutex held that its main thread needs, and no
// datagram comes any more: the other phone is gone (os/network.cpp: receive_on; os/thread.cpp: held_up_mutex).
// Built by receive_gives_way_test.sh from the runtime's own sync.cpp, thread.cpp and network.cpp.
#include "os/network.cpp"

#include <sys/mman.h>
#include <atomic>
#include <cstdarg>
#include <cstdlib>
#include <thread>

namespace cafe {
uint8_t* guest_base() {
    static uint8_t* base = static_cast<uint8_t*>(mmap(nullptr, size_t{1} << 32, PROT_READ | PROT_WRITE,
                                                      MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0));
    return base;
}
bool guest_memory_committed(uint32_t address, uint32_t) { return address >= 0x10000000u && address < 0x40000000u; }
uint32_t system_alloc(uint32_t size, uint32_t alignment) {
    static uint32_t at = 0x11000000;
    at = (at + alignment - 1) & ~(alignment - 1);
    const uint32_t out = at;
    at += size;
    return out;
}
void set_current_context(PPCContext*) {}
PPCContext* current_context() { return nullptr; }
void track_thread_cpu(const char*, uint32_t) {}
void untrack_thread_cpu() {}
void fatal(const char* format, ...) {
    va_list args;
    va_start(args, format);
    std::vprintf(format, args);
    va_end(args);
    std::printf("\n");
    std::fflush(stdout);
    std::_Exit(70);
}
} // namespace cafe
namespace cafe::online {
bool enabled() { return true; }
uint32_t local_address() { return 0x0A4F0A0A; }
bool is_remote(uint32_t) { return false; }
void log(const char* format, ...) {
    va_list args;
    va_start(args, format);
    std::printf("      ");
    std::vprintf(format, args);
    std::printf("\n");
    va_end(args);
}
} // namespace cafe::online

extern "C" {
void imp_coreinit_OSInitMutex(cafe::PPCContext&, uint8_t*);
void imp_coreinit_OSLockMutex(cafe::PPCContext&, uint8_t*);
void imp_coreinit_OSUnlockMutex(cafe::PPCContext&, uint8_t*);
void imp_coreinit_OSCreateThread(cafe::PPCContext&, uint8_t*);
void imp_coreinit_OSResumeThread(cafe::PPCContext&, uint8_t*);
}

namespace {
using namespace cafe;
using Clock = std::chrono::steady_clock;
constexpr uint32_t kMutex = 0x12C93BAC, kBuffer = 0x12000000, kFrom = 0x12001000;
std::atomic<bool> g_stop{false};
std::atomic<int> g_got{0}, g_empty{0}, g_worst_ms{0}, g_taken{0};
int32_t g_fd;

template <typename F>
void call(PPCContext& ctx, F f, std::initializer_list<uint32_t> args) {
    int i = 3;
    for (const uint32_t a : args) ctx.r[i++] = a;
    f(ctx, guest_base());
}
// (as the title's: the mutex is taken for each datagram, and again at once for the next)
void receiver(PPCContext& ctx, uint8_t*) {
    while (!g_stop) {
        call(ctx, imp_coreinit_OSLockMutex, {kMutex});
        const int32_t n = os::receive_on(g_fd, kBuffer, 1500, 0, kFrom, nullptr);
        const uint8_t* b = guest<uint8_t>(kBuffer);
        if (n == 16 && std::all_of(b, b + 16, [](uint8_t v) { return v == 0; })) ++g_empty;
        else if (n > 0) ++g_got;
        call(ctx, imp_coreinit_OSUnlockMutex, {kMutex});
    }
}
void main_thread(PPCContext& ctx, uint8_t*) {
    for (int i = 0; i < 40 && !g_stop; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(3));
        const auto from = Clock::now();
        call(ctx, imp_coreinit_OSLockMutex, {kMutex});
        const int ms = static_cast<int>(std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now() - from).count());
        g_worst_ms = std::max(g_worst_ms.load(), ms);
        call(ctx, imp_coreinit_OSUnlockMutex, {kMutex});
        ++g_taken;
    }
}
} // namespace
extern "C" cafe::PPCFunc* cafe_ppc_lookup(uint32_t address) { return address == 0x02000000 ? receiver : main_thread; }

int main() {
    int failures = 0;
    const auto check = [&](const char* what, bool ok) {
        std::printf("%-86s %s\n", what, ok ? "ok" : "WRONG");
        failures += !ok;
    };
    os::Thread* host = os::create_internal_thread("test", 1);
    os::bind_current_thread(host);
    PPCContext& ctx = host->ctx;
    call(ctx, imp_coreinit_OSInitMutex, {kMutex});
    g_fd = os::socket_create(2, os::kSockDgram, 17);
    {
        std::lock_guard lock(os::g_net);
        os::socket_at(g_fd)->port = 65110;
    }
    const auto start = [&](uint32_t thread, uint32_t entry) {
        call(ctx, imp_coreinit_OSCreateThread, {thread, entry, 0, 0, thread + 0x20000, 0x10000, 16, 7});
        call(ctx, imp_coreinit_OSResumeThread, {thread});
    };
    start(0x13000000, 0x02000000);
    std::this_thread::sleep_for(std::chrono::milliseconds(200));
    check("nobody waits for it: a receive with no datagram stays where it is", g_empty == 0 && g_got == 0);
    os::deliver_here(0x0A4F07CA, 57589, 65110, {1, 2, 3});
    std::this_thread::sleep_for(std::chrono::milliseconds(30));
    check("a datagram gets through as ever", g_got == 1 && g_empty == 0);
    start(0x13100000, 0x02000004);
    for (int i = 0; i < 400 && g_taken < 40; ++i) std::this_thread::sleep_for(std::chrono::milliseconds(10));
    std::printf("      taken %d times, the longest wait %d ms, %d datagrams that say nothing\n", g_taken.load(), g_worst_ms.load(), g_empty.load());
    check("the other phone silent: the main thread gets the mutex each time it needs it", g_taken == 40);
    check("... within a few pictures", g_worst_ms < 150);
    const int before = g_empty;
    std::this_thread::sleep_for(std::chrono::milliseconds(200));
    check("... and after that the receive waits again", g_empty <= before + 1);
    // Datagrams there all the time: the thread is never kept waiting in the receive, and takes its mutex again at once.
    g_taken = 0, g_worst_ms = 0;
    std::atomic<bool> done{false};
    std::thread flood([&] {
        while (!done) {
            os::deliver_here(0x0A4F07CA, 57589, 65110, {1, 2, 3});
            std::this_thread::sleep_for(std::chrono::microseconds(5));
        }
    });
    start(0x13200000, 0x02000004);
    for (int i = 0; i < 400 && g_taken < 40; ++i) std::this_thread::sleep_for(std::chrono::milliseconds(10));
    done = true;
    flood.join();
    std::printf("      taken %d times, the longest wait %d ms\n", g_taken.load(), g_worst_ms.load());
    check("datagrams all the time: the main thread gets the mutex as well", g_taken == 40 && g_worst_ms < 150);
    std::fflush(stdout);
    std::_Exit(failures != 0);
}
