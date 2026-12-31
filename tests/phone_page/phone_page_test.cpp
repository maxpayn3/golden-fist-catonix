// (CATONIX) Fighters > Tekken 3 as a phone shows it: launcher/fighters' status of the packs with a disc image chosen or
// not, read and drawn by the launcher's model built as for Android (-D__ANDROID__; CMakeLists.txt). Made-up answers only.
#include "builders.h"
#include "fighters_status.h"
#include "status.h"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <string>

using namespace launcher;
using namespace launcher::model;

namespace {
int failed = 0;
void check(bool ok, const std::string& what) {
    std::printf("%s %s\n", ok ? "ok  " : "FAIL", what.c_str());
    failed += !ok;
}

Facts phone(const std::filesystem::path& packs, const fighters::DiscImage& disc) {
    Facts f;
    f.caps = Caps::linux_caps();
    f.caps.prerequisites_listed = false;
    f.caps.file_first = true;
    f.importer = f.python = "/lib/libttt2-fighters.so";
    f.install.state = InstallState::kInstalled;
    f.chosen_game = "content://game";
    std::string error;
    f.status = parse_status(fighters::status_json(packs, {}, disc), &error);
    if (!f.status) check(false, "the status is read: " + error);
    return f;
}

const GameGroup* tekken3(const CharactersView& v) {
    for (const GameGroup& g : v.games)
        if (g.game == kTekken3) return &g;
    return nullptr;
}
const Action* button_of(const CharactersView& v, const std::string& id) {
    const GameGroup* g = tekken3(v);
    if (g)
        for (const FighterRow& r : g->rows)
            for (const Action& a : r.buttons)
                if (a.id == id) return &a;
    return nullptr;
}
const Fact* fact(const CharactersView& v, const std::string& id) {
    for (const Fact& f : v.facts)
        if (f.id == id) return &f;
    return nullptr;
}

// A pack folder with just what its state is read from.
void pack(const std::filesystem::path& packs, const std::string& ini) {
    std::filesystem::create_directories(packs / "gon");
    std::ofstream(packs / "gon" / "character.ini") << ini;
}
} // namespace

int main() {
    std::string name = (std::filesystem::temp_directory_path() / "phone-page-XXXXXX").string();
    const std::filesystem::path packs = mkdtemp(name.data());
    std::filesystem::create_directories(packs);

    { // Nothing chosen: Gon is listed, Add says what to do first, Choose Disc Image is there.
        const CharactersView v = characters_view(phone(packs, {}));
        const GameGroup* g = tekken3(v);
        const auto listed = [&](const char* name) {
            return g && std::any_of(g->rows.begin(), g->rows.end(), [&](const auto& r) { return r.name == name; });
        };
        check(g && g->rows.size() == 3 && listed("gon") && listed("gun_jack") && listed("julia"),
              "no disc: Gon, Gun Jack and Julia are listed");
        const Action* add = button_of(v, "fighter:gon");
        const Action* choose = button_of(v, "choose-tekken3");
        check(add && !add->enabled && !add->why.empty(), "no disc: Add is dimmed: " + (add ? add->why : ""));
        check(choose && choose->enabled && choose->label == "Choose Disc Image…", "no disc: Choose Disc Image…");
        const Fact* f = fact(v, kTekken3);
        check(f && f->lines.back().actions.size() == 1 && f->lines.back().actions[0].id == "choose-tekken3",
              "no disc: the group's header has it too");
        check(!fact(v, "look3ds") && !fact(v, "steam") && !fact(v, kTekken7), "nothing of the 3DS look, Steam or Tekken 7");
    }
    { // Refused: its reason, and another to choose.
        const std::string why = "Choose a (Track 1).bin together with a.cue.";
        const CharactersView v = characters_view(phone(packs, {true, false, "a.cue", "", "cue_alone", why}));
        const Action* add = button_of(v, "fighter:gon");
        const Action* choose = button_of(v, "choose-tekken3");
        check(add && !add->enabled && add->why == why, "refused: Add says why: " + (add ? add->why : ""));
        check(choose && choose->label == "Change Disc Image…", "refused: Change Disc Image…");
        const Fact* f = fact(v, kTekken3);
        check(f && f->lines[0].text.find(why) != std::string::npos, "refused: the group says why");
    }
    const fighters::DiscImage found{true, true, "a (Track 1).bin", "Tekken 3 (Europe, SCES-01237)", "", ""};
    { // Found: Add.
        const CharactersView v = characters_view(phone(packs, found));
        const Action* add = button_of(v, "fighter:gon");
        check(add && add->enabled && add->label == "Add", "found: Add can be pressed");
        check(!button_of(v, "choose-tekken3"), "found: no second Choose beside Add");
        check(tekken3(v)->rows[0].looks.empty(), "found: no 3DS look switch");
    }
    { // An older pack of his: made again here with the disc, exported again elsewhere without one.
        pack(packs, "code = gon\nname = Gon\nimporter = 1\n");
        const Facts with = phone(packs, found), without = phone(packs, {});
        const auto gon = [](const Facts& f) {
            return *std::find_if(f.status->fighters.begin(), f.status->fighters.end(), [](const Fighter& g) { return g.name == "gon"; });
        };
        check(gon(with).installed && gon(with).outdated && !gon(with).reexport && gon(with).game_here, "an older pack, disc found");
        const Action* again = nullptr;
        const CharactersView v = characters_view(with);
        again = button_of(v, "fighter:gon");
        check(again && again->enabled && again->label == "Add Again", "an older pack: Add Again");
        check(gon(without).reexport, "an older pack without a disc: a new export is asked for");
    }
    { // CATONIX the cat: no disc, no other game; Add works at once, and so does making an older pack of his again.
        const auto cat = [](const Facts& f) {
            return *std::find_if(f.status->fighters.begin(), f.status->fighters.end(), [](const Fighter& g) { return g.name == "catonix"; });
        };
        const auto row = [](const CharactersView& v) -> const FighterRow* {
            for (const GameGroup& g : v.games)
                if (g.game == kOwnFighter && g.rows.size() == 1) return &g.rows[0];
            return nullptr;
        };
        const Facts f = phone(packs, {});
        const CharactersView v = characters_view(f);
        const FighterRow* r = row(v);
        check(cat(f).game_here && !cat(f).installed && cat(f).moveset_saved, "the cat: made here");
        check(r && r->display == "CATONIX" && r->buttons.size() == 1 && r->buttons[0].id == "fighter:catonix" &&
                  r->buttons[0].enabled && r->buttons[0].label == "Add",
              "the cat: Add, with nothing to choose" + (r && !r->buttons.empty() ? ": " + r->buttons[0].why : std::string()));
        check(v.games.back().heading == "CATONIX's characters" && v.games.back().about.find("no other game or disc") != std::string::npos,
              "the cat: his group says so");
        std::filesystem::create_directories(packs / "ctx");
        std::ofstream(packs / "ctx" / "character.ini") << "code = ctx\nname = CATONIX\nimporter = 1\n";
        const Facts old = phone(packs, {});
        const CharactersView w = characters_view(old);
        const FighterRow* again = row(w);
        check(cat(old).outdated && !cat(old).reexport, "the cat: an older pack is made again here");
        check(again && std::any_of(again->buttons.begin(), again->buttons.end(), [](const Action& a) {
                  return a.id == "fighter:catonix" && a.enabled && a.label == "Add Again";
              }), "the cat: Add Again");
        std::filesystem::remove_all(packs / "ctx");
        Facts none = phone(packs, {});
        none.caps.tekken3_here = false;
        const CharactersView x = characters_view(none);
        check(row(x) && row(x)->buttons.empty(), "the cat: no button without the pack maker");
    }
    { // An app without the pack maker: as before, only a file brings him.
        std::filesystem::remove_all(packs / "gon");
        Facts f = phone(packs, {});
        f.caps.tekken3_here = false;
        const CharactersView v = characters_view(f);
        check(!button_of(v, "fighter:gon") && !button_of(v, "choose-tekken3") && !fact(v, kTekken3), "no pack maker: no buttons");
    }
    std::printf(failed ? "%d FAILED\n" : "ALL OK\n", failed);
    return failed ? 1 : 0;
}
