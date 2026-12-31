// (CATONIX) Two phones in an online match with added fighters, as the title's memory shows it (title/roster.cpp's part
// of title/online_match.h): the other phone's fighter comes as ZAKO B (id 62, record 121) and is put right.
// Built by online_fighters_test.sh; the title's own functions are not there, none that this runs needs them.
#include "title/roster.cpp"

#include <sys/mman.h>

namespace {
online::Opponent g_other;
std::string g_told;
std::vector<std::string> g_notices;
} // namespace
namespace cafe {
void (*g_fault_notes)() = nullptr;
uint8_t* guest_base() {
    static uint8_t* base = static_cast<uint8_t*>(mmap(nullptr, size_t{1} << 32, PROT_READ | PROT_WRITE,
                                                      MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0));
    return base;
}
bool guest_memory_committed(uint32_t address, uint32_t) { return address >= 0x10000000u && address < 0x40000000u; }
} // namespace cafe
namespace cafe::online {
Opponent opponent() { return g_other; }
void set_fighters(const std::string& text) { g_told = text; }
void set_in_online(bool) {} // (the app connects by it: tests/catonix_online)
void log(const char* format, ...) {
    va_list args;
    va_start(args, format);
    std::printf("      ");
    std::vprintf(format, args);
    std::printf("\n");
    va_end(args);
}
namespace cloud {
Link link(uint32_t) { return {true, 45}; }
void notice(std::string text) { g_notices.push_back(text); }
} // namespace cloud
} // namespace cafe::online

namespace {
int failures = 0;
void check(const char* what, bool ok) {
    std::printf("%-86s %s\n", what, ok ? "ok" : "WRONG");
    failures += !ok;
}
constexpr uint32_t kObject = 0x20000000, kMatch = 0x20001000, kMode = 0x20002000, kSidesAt = 0x20004000,
                   kSide[2] = {0x20010000, 0x20020000};

// A made-up pack at place k of a phone: files as an importer makes them, that name the place (its motion row, its
// subtitles' lines) here and there; `salt`: another fighter's, or another version of it.
void add(std::vector<Added>& phone, size_t k, const std::string& code, uint32_t donor, const fs::path& root, int salt,
         const std::string& name = "") {
    if (phone.size() <= k) phone.resize(k + 1);
    Added& a = phone[k];
    a.active = true;
    a.id = 64 + static_cast<uint32_t>(k);
    a.records[0] = 140 + 2 * static_cast<uint32_t>(k), a.records[1] = a.records[0] + 1;
    a.donor = donor;
    a.code = code;
    a.pack = root / code;
    fs::create_directories(a.pack);
    std::ofstream(a.pack / "character.ini") << "# " << (name.empty() ? code : name) << ", from SOME GAME (made on this machine)\n"
                                            << "code = " << code << "\nslot = " << k << "\ndonor = x" << donor << "\n";
    std::string moves;
    for (uint32_t i = 0; i < 3000; ++i) {
        uint32_t v = (i * 2654435761u + static_cast<uint32_t>(salt) * 40503u) >> 16;
        if (i % 7 == 0) v = row_of(k);
        if (i % 31 == 0) v = a.id << 8 | (i & 15);
        if (i % 13 == 0) v = i % 200; // (small numbers, some of them a row's by chance)
        moves += static_cast<char>(v >> 8), moves += static_cast<char>(v);
    }
    std::ofstream(a.pack / (a.code + ".moveset"), std::ios::binary) << moves;
    std::ofstream(a.pack / (a.code + ".motion"), std::ios::binary) << std::string(1001, static_cast<char>('a' + salt % 26));
    std::ofstream(a.pack / (a.code + ".bon"), std::ios::binary) << "bones";
}
uint32_t g_side = 0; // the side this phone's player has in the match: 1 on the phone that has joined the other's room
constexpr uint32_t kNobody = 139, kNoId = 63;
void sides(uint32_t own_id, uint32_t their_id, uint32_t own_id2 = kNoId, uint32_t their_id2 = kNoId, uint8_t their_kind = 2) {
    store8(kSide[g_side] + kProfileKind, 1), store8(kSide[1 - g_side] + kProfileKind, their_kind);
    store8(kSide[g_side] + kSideIds, static_cast<uint8_t>(own_id)), store8(kSide[g_side] + kSideIds + kSideMember, static_cast<uint8_t>(own_id2));
    store8(kSide[1 - g_side] + kSideIds, static_cast<uint8_t>(their_id));
    store8(kSide[1 - g_side] + kSideIds + kSideMember, static_cast<uint8_t>(their_id2));
}
void match(uint32_t kind, uint32_t own_record, uint32_t own_id, uint32_t their_record, uint32_t their_id) {
    store(kMode + kModeKind, kind);
    for (uint32_t i = 0; i < 4; ++i) store(kMode + kModeRecords + 4 * i, 139);
    store(kMode + kModeRecords + 4 * g_side, own_record);
    store(kMode + kModeRecords + 4 * (1 - g_side), their_record);
    sides(own_id, their_id);
}
// (who: 0 this phone's player, 1 the other's)
uint32_t record(uint32_t who, uint32_t m = 0) { return load(kMode + kModeRecords + 4 * ((who ^ g_side) + 2 * m)); }
uint32_t id(uint32_t who, uint32_t m = 0) { return load8(kSide[who ^ g_side] + kSideIds + kSideMember * m); }
uint32_t loads(uint32_t who, uint32_t r, uint32_t m = 0) { return online_record((who ^ g_side) + 2 * m, r); }
void frames(int n) { for (int i = 0; i < n; ++i) online_frame(); }
void pick(int k, uint32_t native_record = 139) {
    g_picks[0][0] = k >= 0 ? g_added[k].id : 0; // (as sub_033E2530 has it)
    if (k >= 0) own_pick(0, {g_added[k].code, 0, "", g_added[k].donor, added_name(g_added[k])}, g_added[k].records[0]);
    else own_pick(0, {}, native_record);
}
int place_of(const std::vector<Added>& phone, const std::string& code) {
    for (size_t k = 0; k < phone.size(); ++k)
        if (phone[k].active && phone[k].code == code) return static_cast<int>(k);
    return -1;
}

// The other phone: its own packs, at its own places, and the same code that answers.
std::vector<Added> g_there;
online_match::Picks g_their_picks;
online_match::Haves g_their_haves;
void there_picks(const std::string& code, uint32_t costume = 0) {
    g_their_picks = {};
    g_their_haves = {};
    if (const int k = place_of(g_there, code); k >= 0) g_their_picks[0] = {code, costume, "", g_there[k].donor, added_name(g_there[k])};
    g_other.fighters = online_match::text_of({g_their_picks, g_their_haves});
}
void talk(int times = 12) {
    for (int i = 0; i < times; ++i) {
        frames(8);
        const auto here = online_match::read(g_told);
        std::swap(g_added, g_there);
        g_their_haves = {};
        for (const std::string& code : online_match::asked(g_their_picks, here ? here->picks : online_match::Picks{}))
            if (const auto have = own_have(code, here ? here->haves : online_match::Haves{})) g_their_haves[code] = *have;
        std::swap(g_added, g_there);
        g_other.fighters = online_match::text_of({g_their_picks, g_their_haves});
        std::this_thread::sleep_for(std::chrono::milliseconds(4));
    }
    frames(8);
}
bool said(const std::string& a, const std::string& b = "") {
    return std::any_of(g_notices.begin(), g_notices.end(),
                       [&](const std::string& n) { return n.find(a) != std::string::npos && n.find(b) != std::string::npos; });
}
} // namespace

void both(const fs::path& root);
void on_side(uint32_t side, const fs::path& root);
int main(int, char** argv) {
    // records as the title has them: record 2 * id is fighter id's first costume
    for (uint32_t r = 0; r < 118; ++r) {
        store(record_address(r) + kRecId, r / 2), store(record_address(r) + kRecSlot, r % 2);
        store(record_address(r) + kRecInUse, 1);
    }
    store(kMatchObject, kObject);
    store(kObject + kMatchSides, kSidesAt);
    store(kObject + 228, kMatch);
    store(kMatch + 228, kMode);
    store(kSidesAt + 60, kSide[0]), store(kSidesAt + 64, kSide[1]);
    const fs::path root = argv[1];
    // This phone: five packs. The other: other ones as well, in another order. All made up.
    add(g_added, 0, "nct", 9, root / "here", 1, "Night Knight");
    add(g_added, 1, "nsa", 3, root / "here", 2, "Only Here");
    add(g_added, 2, "clv", 11, root / "here", 3, "Clay Vale");
    add(g_added, 3, "hme", 5, root / "here", 4, "Home Made");
    add(g_added, 4, "two", 6, root / "here", 5, "Same Code");
    add(g_there, 0, "rei", 27, root / "there", 6, "Only There");
    add(g_there, 1, "clv", 11, root / "there", 3, "Clay Vale");
    add(g_there, 7, "nct", 9, root / "there", 1, "Night Knight");
    add(g_there, 9, "hme", 5, root / "there", 4, "Home Made");
    add(g_there, 4, "two", 6, root / "there", 7, "Another One");
    g_active = true;
    store(kMatchObject, 0);
    frames(8);
    check("the title still starting (no match object): nothing read", !g_online_mode);
    store(kMatchObject, 0x00000BAD);
    frames(1);
    store(kMatchObject, kObject);
    store(kObject + 228, 0xFFFFFFFF);
    frames(1);
    check("... nor through words that are no addresses", !g_online_mode);
    store(kObject + 228, kMatch);

    const auto here = g_added, there = g_there;
    for (uint32_t side = 0; side < 2; ++side) {
        std::printf("-- this phone's player on side %u of the match\n", side);
        g_added = here, g_there = there;
        on_side(side, root);
    }
    g_added = here, g_there = there;
    both(root);
    store(0x10884B50 + 84, 66), store(0x10884B50 + 280, 0x21000000), store(0x21000000, 0x21000100);
    std::strcpy(reinterpret_cast<char*>(guest_pointer(0x21000100)), "Co_Intro");
    print_fighters();
    std::printf(failures ? "online fighters: %d WRONG\n" : "online fighters: ALL OK\n", failures);
    std::fflush(stdout);
    std::_Exit(failures != 0);
}

void on_side(uint32_t side, const fs::path& root) {
    g_side = side;
    g_other = {};
    g_notices.clear();
    store(kMode + kModeRecords + 4, 139);
    frames(8);
    pick(2);
    match(16, 144, 66, 121, 62);
    frames(8);
    check("alone: the pick is told, with its name", g_told.starts_with("2 clv:0:-:11:Clay_Vale - "));
    check("alone: nothing is touched", record(1) == 121 && id(1) == 62 && record(0) == 144);

    g_other = {0x0A4F07CA, "Kai", "", 1};
    there_picks("nct", 1);
    frames(8);
    check("before the other phone has said what it has: nothing is changed", record(1) == 121 && id(1) == 62 && record(0) == 144);
    talk();
    check("the same two fighters at other places of the roster: Clay Vale against Night Knight",
          record(0) == 144 && id(0) == 66 && record(1) == 141 && id(1) == 64);
    check("the player sees whom he plays, by name", said("Kai plays Night Knight"));
    PPCContext c{};
    c.r[3] = 62;
    check("the title asks for ZAKO B's record: the other's", online_zako() == 141u);
    check("the loader's place of the other with record 121: him; the own as it is", loads(1, 121) == 141 && loads(0, 144) == 144);
    match(16, 144, 62, 121, 62); // the title writes them again
    frames(1);
    check("written again: put right in the same frame", record(1) == 141 && id(1) == 64);
    const size_t told_before = g_notices.size();
    frames(200);
    check("the player is told once", g_notices.size() <= told_before + 1);

    match(16, 144, 66, 7, 3); // a round against TTT2's own 3 (they have picked again)
    there_picks("");
    talk(2);
    check("the other picks one of TTT2's own: left alone", record(1) == 7 && id(1) == 3 && record(0) == 144 && id(0) == 66);
    check("... and ZAKO B is not asked for", !online_zako());

    pick(3);
    there_picks("hme");
    match(16, 146, 67, 121, 62);
    talk();
    check("a fighter somebody made himself, the same files on both, nowhere known: itself against itself",
          record(0) == 146 && record(1) == 146 && id(1) == 67 && said("Kai plays Home Made"));

    g_notices.clear();
    there_picks("rei");
    match(16, 144, 66, 121, 62);
    pick(2);
    talk();
    check("a fighter only the other phone has: the donor (27)", record(1) == 54 && id(1) == 27 && record(0) == 144);
    check("... and the player is told which", said("Kai picked Only There", "not on this phone"));

    g_notices.clear();
    there_picks("two");
    match(16, 144, 66, 121, 62);
    talk();
    check("two packs of one code and one size, with other content: the donor (6)", record(1) == 12 && id(1) == 6 && record(0) == 144);
    check("... and the player is told", said("Another One", "not the same on both phones"));

    g_notices.clear();
    pick(1);
    there_picks("");
    match(16, 142, 65, 7, 3);
    talk();
    check("a fighter only this phone has: its donor here too", record(0) == 6 && id(0) == 3 && record(1) == 7);
    check("... and in the loader", loads(0, 142) == 6);
    check("... and the player is told", said("Only Here is not on Kai's phone"));

    // A phone with every place of the roster taken.
    for (int k = 5; k < 128; ++k) {
        const std::string code = {'q', static_cast<char>('a' + k / 26), static_cast<char>('a' + k % 26)};
        add(g_added, k, code, 1 + k % 50, root / "here", 100 + k, "Fighter " + std::to_string(k));
        if (k % 2) add(g_there, 127 - (k - 5) / 2, code, 1 + k % 50, root / "there", 100 + k, "Fighter " + std::to_string(k));
    }
    pick(127);
    there_picks(g_added[125].code);
    match(16, 140 + 2 * 127, 191, 121, 62);
    talk();
    check("128 packs here, 66 there, the last of them all: each itself",
          record(0) == 140 + 2 * 127 && id(0) == 191 && record(1) == 140 + 2 * 125 && id(1) == 189 && said("Kai plays Fighter 125"));
    check("... and what is told stays short", g_told.size() < 300);

    // The match loads while the phones still talk: the double, and it stays that, here as there.
    pick(2);
    there_picks("nct");
    match(16, 144, 66, 121, 62);
    frames(8);
    check("the match loads before all is told: the donor", loads(1, 121) == 18);
    talk();
    check("... and it stays the donor in this fight", record(1) == 18 && id(1) == 9);
    pick(2);
    match(16, 144, 66, 121, 62);
    talk();
    check("... and in the next, all told in time: himself", record(1) == 140 && id(1) == 64 && record(0) == 144);
    pick(1);
    there_picks("");
    match(16, 142, 65, 7, 3);
    talk(3);

    match(9, 142, 65, 121, 62); // VS on one phone
    frames(8);
    check("another mode: nothing is touched", record(0) == 142 && id(0) == 65 && record(1) == 121 && loads(1, 121) == 121);
    g_other = {};
    frames(8);
    check("the other phone gone: the player's own pick is his again", g_picks[0][0] == 65 && g_picks[1][0] == 0);
    match(16, 142, 65, 121, 62);
    g_other = {0x0A4F07CA, "Old", "1 - - clv:1-2-3", 2};
    frames(8);
    check("another phone with an older version: as before, and the player is told",
          record(1) == 121 && id(1) == 62 && record(0) == 142 && said("Old has another version"));
    store(kMode + kModeRecords + 4 * g_side, 77); // an online mode whose manager keeps something else there
    g_other = {0x0A4F07CA, "Kai", "", 3};
    there_picks("clv");
    talk();
    check("a mode manager that is not as expected: its words are not touched", record(1) == 121 && record(0) == 77 && id(1) == 66);
}

// The whole way of a match as a test of two phones had it (Dec 23, build 22): the phone that joins has its player on
// side 0 while he picks and warms up, and on side 1 from the match on. Each phone runs it by itself; both must come to
// the same fighter on the same side.
struct Team { std::string code[2]; uint32_t native[2] = {139, 139}; }; // a member: an added fighter's code, or a record of the title's
uint32_t number_of(const std::string& code) { const int k = place_of(g_added, code); return k < 0 ? 0u : g_added[k].id; }
std::string who_is(uint32_t record) {
    const int k = slot_of_record(record);
    return k >= 0 ? g_added[k].code : std::to_string(record);
}
std::string by_id(uint32_t id) {
    const int k = slot_of_id(id);
    return k >= 0 ? g_added[k].code : std::to_string(id);
}
struct Seen { std::string records, ids, loader; bool operator==(const Seen&) const = default; };
online_match::Picks picks_of(const std::vector<Added>& phone, const Team& t) {
    online_match::Picks out;
    for (int m = 0; m < 2; ++m)
        if (const int k = place_of(phone, t.code[m]); k >= 0) out[m] = {t.code[m], 0, "", phone[k].donor, added_name(phone[k])};
    return out;
}
Seen phone(const Team& own, const Team& theirs, bool joined) {
    const auto sent = [&](const Team& t, int m) { return t.code[m].empty() ? t.native[m] : 121u; }; // as the title sends them
    const auto native_id = [](uint32_t r) { return r == 139 ? kNoId : r == 121 ? 62u : r / 2; };
    // the select, alone: his cursor is side 0's
    g_side = 0;
    g_other = {};
    store(kObject + 228, kMatch);
    match(16, 139, 27, 139, 60);
    frames(8);
    for (uint32_t m = 0; m < 2; ++m) {
        const int k = place_of(g_added, own.code[m]);
        std::lock_guard lock(g_own_lock);
        own_pick(m, picks_of(g_added, own)[m], k >= 0 ? g_added[k].records[0] : own.native[m]);
    }
    const auto own_records = [&](uint32_t m) { const int k = place_of(g_added, own.code[m]); return k >= 0 ? g_added[k].records[0] : own.native[m]; };
    const auto own_ids = [&](uint32_t m) { const int k = place_of(g_added, own.code[m]); return k >= 0 ? g_added[k].id : native_id(own.native[m]); };
    // the warm-up against the CPU, in which the other phone comes
    store(kMode + kModeKind, 5);
    for (uint32_t m = 0; m < 2; ++m) store(kMode + kModeRecords + 8 * m, own_records(m)), store(kMode + kModeRecords + 4 + 8 * m, 118);
    sides(own_ids(0), 59, own_ids(1), 59, 5);
    frames(8);
    g_other = {0x0A4F07CA, "Other", "", 9};
    g_their_picks = picks_of(g_there, theirs);
    talk();
    const bool kept = load8(kSide[0] + kSideIds) == own_ids(0) && load8(kSide[1] + kSideIds) == 59;
    // no mode for a moment, then the match's sides
    store(kMatch + 228, 0);
    frames(9);
    g_side = joined ? 1 : 0;
    sides(own_ids(0), 60, own_ids(1), 60);
    frames(9);
    store(kMatch + 228, kMode);
    store(kMode + kModeKind, 16);
    for (uint32_t i = 0; i < 4; ++i) store(kMode + kModeRecords + 4 * i, 0);
    frames(9);
    // the other's record comes: his fighters, added ones as ZAKO B; and the title takes the match's records from the ids
    sides(own_ids(0), native_id(sent(theirs, 0)), own_ids(1), native_id(sent(theirs, 1)), 3);
    fix_side_ids();
    for (uint32_t p = 0; p < 2; ++p)
        for (uint32_t m = 0; m < 2; ++m) {
            const uint32_t id = load8(kSide[p] + kSideIds + kSideMember * m);
            const int k = slot_of_id(id);
            store(kMode + kModeRecords + 4 * (p + 2 * m), k >= 0 ? g_added[k].records[0] : id == kNoId ? 139 : id == 62 ? 121 : 2 * id);
        }
    frames(9);
    Seen seen;
    for (uint32_t place = 0; place < 4; ++place) {
        const uint32_t p = place & 1, m = place / 2, r = load(kMode + kModeRecords + 4 * place);
        seen.records += who_is(r) + " ";
        seen.ids += by_id(load8(kSide[p] + kSideIds + kSideMember * m)) + " ";
        const uint32_t native = p == g_side ? own_records(m) : sent(theirs, m);
        seen.loader += who_is(online_record(place, native)) + " ";
    }
    if (!kept) seen.ids += "(the warm-up was touched)";
    store(kObject + 228, 0);
    g_other = {};
    frames(9);
    store(kObject + 228, kMatch);
    return seen;
}
void both(const fs::path&) {
    std::printf("-- the whole way, on both phones\n");
    struct Case { const char* what; Team host, guest; const char* expected; };
    const Case cases[] = { // (records: side 0, side 1, then the partners'; ids: a donor's is record / 2)
        {"added against added", {{"nct", "nct"}}, {{"clv", "clv"}}, "nct clv nct clv "},
        {"the same, the other way round", {{"clv", "clv"}}, {{"nct", "nct"}}, "clv nct clv nct "},
        {"added against itself", {{"hme", "hme"}}, {{"hme", "hme"}}, "hme hme hme hme "},
        {"added against one of TTT2's own", {{"clv", "clv"}}, {{"", ""}, {14, 14}}, "clv 14 clv 14 "},
        {"one of TTT2's own against added", {{"", ""}, {14, 14}}, {{"clv", "clv"}}, "14 clv 14 clv "},
        {"TTT2's own on both", {{"", ""}, {8, 20}}, {{"", ""}, {14, 30}}, "8 14 20 30 "},
        {"two teams, each an added one and one of TTT2's own", {{"clv", ""}, {139, 20}}, {{"", "nct"}, {14, 139}}, "clv 14 20 nct "},
        {"two teams of four added fighters", {{"clv", "hme"}}, {{"nct", "clv"}}, "clv nct hme clv "},
        {"one alone against a team", {{"clv", ""}, {139, 139}}, {{"nct", "hme"}}, "clv nct 139 hme "},
        {"one with other files on the two phones: its donor on both", {{"two", "two"}}, {{"clv", "clv"}}, "12 clv 12 clv "},
        {"... on the other side", {{"clv", "clv"}}, {{"two", "two"}}, "clv 12 clv 12 "},
    };
    const auto mine = g_added, others = g_there;
    for (const Case& c : cases) {
        g_added = mine, g_there = others;
        const Seen host = phone(c.host, c.guest, false);
        g_added = others, g_there = mine;
        const Seen guest = phone(c.guest, c.host, true);
        const bool ok = host == guest && host.records == c.expected && host.loader == c.expected;
        check(c.what, ok);
        if (!ok)
            std::printf("  host:  records %s; ids %s; loads %s\n  guest: records %s; ids %s; loads %s\n", host.records.c_str(),
                        host.ids.c_str(), host.loader.c_str(), guest.records.c_str(), guest.ids.c_str(), guest.loader.c_str());
    }
    g_added = mine, g_there = others;
    check("a match of two others: no side is his", online_match::own_side(2, 3, 0) == -1 && online_match::own_side(255, -1, 1) == 1);
}
