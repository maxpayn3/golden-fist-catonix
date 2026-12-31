// CATONIX the cat in a fight on made-up title memory: title/roster.cpp's hooks with title/cat_power.cpp. The title's own
// functions they go around are stand-ins that do the little the hooks look at. Built by cat_fight_test.sh.
#include "title/roster.cpp"

#include "title/cat_power.cpp"

#include <sys/mman.h>

namespace cafe {
uint8_t* guest_base() {
    static uint8_t* base = static_cast<uint8_t*>(mmap(nullptr, size_t{1} << 32, PROT_READ | PROT_WRITE,
                                                      MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0));
    return base;
}
} // namespace cafe
// (nobody transforms or warps here)
namespace cafe::title::transformation {
bool takes_call(uint32_t, uint32_t, uint32_t) { return false; }
uint32_t called_with(uint32_t, uint32_t, uint32_t value) { return value; }
bool hiding() { return false; }
bool hidden(uint32_t) { return false; }
} // namespace cafe::title::transformation
namespace cafe::title::warp {
bool warping() { return false; }
bool vanished(uint32_t) { return false; }
} // namespace cafe::title::warp

namespace {
int failures = 0;
void check(const char* what, bool ok) {
    std::printf("%-86s %s\n", what, ok ? "ok" : "WRONG");
    failures += !ok;
}
constexpr uint32_t kCat = 0x20000000, kAlex = 0x20010000, kResult = 0x20020000, kModel = 0x20030000, kInterface = 0x20040000,
                   kBones = 0x20041000, kBoneRecords = 0x20042000, kMoveAt = 0x20050000, kNameAt = 0x20050100;
uint32_t g_player_of_model = kCat;
int g_hit = 20;
} // namespace

// The hit's damage worked out: 20 points on top of what is there.
PPC_FUNC(sub_03AE1704_orig) { store(ctx.r[5] + 0x2c, load(ctx.r[5] + 0x2c) + static_cast<uint32_t>(g_hit)); }
PPC_FUNC(sub_04E18548) { ctx.r[3] = 0; }
// Throw damage: the points pending on the thrower.
PPC_FUNC(sub_03AE86A0_orig) {
    store(ctx.r[3] + 0x4a4, load(ctx.r[4] + 4) & 0xFFFF);
    store8(ctx.r[3] + 0x487, static_cast<uint8_t>(load(ctx.r[4]) - 0x8057));
}
// A model's update: the world matrices from the locals (every bone under the root, axes upright).
PPC_FUNC(sub_069DF470_orig) {
    for (uint32_t b = 0; b < load(kBones + 24); ++b) {
        const uint32_t r = kBoneRecords + 144 * b;
        for (int i = 0; i < 3; ++i) storef(r + 64 + 20 * i, 1.0f);
        storef(r + 64 + 52, (b ? loadf(kBoneRecords + 52) : 0.0f) + loadf(r + 52));
    }
}
PPC_FUNC(sub_04E1A4C8) { ctx.r[3] = kBones; }
static void player_of_model(PPCContext& ctx, uint8_t*) { ctx.r[3] = g_player_of_model; }
PPCFunc* cafe_ppc_lookup(uint32_t) { return &player_of_model; }

int main() {
    uint8_t* base = cafe::guest_base();
    PPCContext ctx{};
    g_added.resize(1);
    g_added[0].active = true;
    g_added[0].id = 64;
    g_added[0].code = "ctx";
    cat_power::Power power;
    power.strength = 3, power.armour = 0.4f;
    power.heal = cat_power::heal_of("Cat_milk:28:82:90");
    power.floor = cat_power::floor_of("1:0,0,0:200 2:0,50,0:100");
    cat_power::configure(0, power);
    store(kCat + kPlayerSelectId, 64), store(kAlex + kPlayerSelectId, 25);
    store(kCat + 0x98, kAlex), store(kAlex + 0x98, kCat);

    const auto hit = [&](uint32_t attacker, uint32_t defender) {
        store(kResult + 0x2c, 7); // (earlier hits' points stay)
        ctx.r[3] = defender, ctx.r[4] = attacker, ctx.r[5] = kResult;
        sub_03AE1704(ctx, base);
        return static_cast<int>(load(kResult + 0x2c)) - 7;
    };
    const auto thrown = [&](uint32_t thrower, int points) {
        store(kResult + 0x100, 0x8058), store(kResult + 0x104, static_cast<uint32_t>(points));
        ctx.r[3] = thrower, ctx.r[4] = kResult + 0x100, ctx.r[5] = 0, ctx.r[6] = 0;
        sub_03AE86A0(ctx, base);
        return static_cast<int>(load(thrower + 0x4a4));
    };
    check("the cat hits: three times the points", hit(kCat, kAlex) == 60);
    check("the cat is hit: 40 percent of them", hit(kAlex, kCat) == 8);
    check("two others: as ever", hit(kAlex, kAlex) == 20);
    check("the cat's throw, and a throw of him", thrown(kCat, 35) == 105 && thrown(kAlex, 35) == 14);
    g_online_mode = true;
    check("between two phones: everything as his moves say", hit(kCat, kAlex) == 20 && hit(kAlex, kCat) == 20 &&
                                                                 thrown(kCat, 35) == 35 && thrown(kAlex, 35) == 35);
    g_online_mode = false;

    // The milk.
    store(0x1087FB60, kCat), store(0x1087FB64, kAlex);
    std::strcpy(reinterpret_cast<char*>(base + kNameAt), "Cat_milk");
    store(kMoveAt, kNameAt);
    const auto health = [&](uint32_t p, uint32_t at = 96) { return static_cast<int>(static_cast<int16_t>(cafe::ppc::ld16(base, p + at))); };
    const auto drink = [&](int from, int to) {
        store(kCat + 280, kMoveAt);
        for (int f = from; f <= to; ++f) store(kCat + 212, static_cast<uint32_t>(f)), cat_power::fighters_frame(base);
    };
    for (uint32_t p : {kCat, kAlex}) cafe::ppc::st16(base, p + 96, 180), cafe::ppc::st16(base, p + 100, 180);
    cat_power::situation();
    cat_power::fighters_frame(base);
    cafe::ppc::st16(base, kCat + 96, 60), cafe::ppc::st16(base, kCat + 100, 80);
    cafe::ppc::st16(base, kAlex + 96, 60);
    drink(1, 110);
    check("a drink: 90 health back, for him alone", health(kCat) == 150 && health(kCat, 100) == 150 && health(kAlex) == 60);
    drink(1, 110);
    check("the next: never more than he began with", health(kCat) == 180);
    cafe::ppc::st16(base, kCat + 96, 0);
    drink(1, 110);
    check("none for a fighter who is out", health(kCat) == 0);
    g_online_mode = true;
    cafe::ppc::st16(base, kCat + 96, 60);
    drink(1, 110);
    check("between two phones: only a snack", health(kCat) == 60);
    g_online_mode = false;

    // The floor: the root and two bones under it.
    store(kModel + kModelInterface, kInterface), store(kModel + kModelBones, kBones);
    storef(kModel + 16 + 20, 1.0f);
    store(kBones + 24, 3u), store(kBones + 32, kBoneRecords);
    const auto pose = [&](float root) { storef(kBoneRecords + 52, root); };
    const auto update = [&] {
        ctx.r[3] = kModel;
        sub_069DF470(ctx, base);
        return loadf(kBoneRecords + 52);
    };
    pose(100);
    check("lying: drawn up until his belly is on the floor", std::fabs(update() - 200) < .01f);
    check("... where the hit test has him, he stays", std::fabs(loadf(kBoneRecords + 144 + 64 + 52) - 100) < .01f);
    check("... and from his own height again on the next frame", std::fabs(update() - 200) < .01f &&
                                                                     std::fabs(loadf(kBoneRecords + 144 + 64 + 52) - 100) < .01f);
    pose(400);
    check("standing: as he is", update() == 400);
    pose(100);
    g_player_of_model = kAlex;
    check("another fighter: as they are", update() == 100);
    std::printf(failures ? "%d WRONG\n" : "the cat's fight: ALL OK\n", failures);
    std::fflush(stdout);
    std::_Exit(failures ? 1 : 0);
}
