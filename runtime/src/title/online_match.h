#pragma once

// (CATONIX) An online match with the added fighters: what the two phones tell each other of them, and who fights.
//
// The title sends a fighter to the other console as one of its own 63. An added one (roster.cpp, ids from 64 on) is
// capped at 62 on the way, ZAKO B, a soldier of the Fight Lab with Paul's pictures: in a test of Clive against Noctis
// each phone showed its own fighter against "Paul", so each ran another fight, and the title ended both ("Connection
// was lost") as the first round began.
//
// So the phones tell each other, beside the title's own messages (os/nex_server.h: set_fighters, opponent), whom each
// player has picked, by its code and its name, and of each fighter picked, by either, whether they have it and what it
// is made of. No fighter is known here beforehand: any pack in the characters folder will do, also one a player made
// himself, at any place of the roster, among as many as there are. Both then decide alike who fights:
// * an added fighter both have, made of the same files: that fighter, on both;
// * one the other phone lacks, or has made of other files (another pack with the same code, too): on both, the TTT2
//   fighter its pack is built on (its donor), as a fight two phones run differently cannot last. The players are told
//   which fighter it is about. Nobody is kept from playing, and no phone sends its files to another.
//
// What a fighter is made of is told as a print (a hash) of the files its fight runs on. Those hold the pack's place in
// the roster (its motion row and its select id, in 16-bit words among all others), which may be another on the other
// phone. So each prints its own files with both places left out, its own and the other phone's: the same files give the
// same print then. Hence the places are told first, and the prints for them after that.
//
// This header holds the text, the print and the decision, without the title's memory (tests/online_match_test.cpp).

#include <array>
#include <cstdint>
#include <cstdio>
#include <map>
#include <optional>
#include <set>
#include <span>
#include <sstream>
#include <string>

namespace cafe::title::online_match {

struct Pick {
    std::string code;     // an added fighter's; empty: one of the title's own, or nobody
    uint32_t costume = 0; // its record: 0 or 1
    std::string outfit;   // its body's code, if one of its outfits
    uint32_t donor = 0;   // its donor's select id
    std::string name;     // as the player knows it: "Clive Rosfield"
    bool operator==(const Pick&) const = default;
};
using Picks = std::array<Pick, 2>;

struct Have {
    int place = -1;     // the pack's place in this phone's roster; -1: it has none of that code
    int with = -1;      // the other phone's place the print leaves out as well (its own place, before it knows)
    uint64_t print = 0;
    bool operator==(const Have&) const = default;
};
using Haves = std::map<std::string, Have>; // of each code asked about; one not in it: not looked at yet

struct Told {
    Picks picks;
    Haves haves;
    bool operator==(const Told&) const = default;
};

constexpr int kPlaces = 128;
constexpr size_t kNameMost = 24;

inline bool is_code(const std::string& s) {
    return s.size() == 3 && s.find_first_not_of("abcdefghijklmnopqrstuvwxyz") == std::string::npos;
}

// A name as the text can carry it: plain letters, no blanks at its ends; the code in capitals where nothing is left.
inline std::string plain_name(const std::string& name, const std::string& code) {
    std::string out;
    for (const char c : name) {
        const bool fits = c > ' ' && c < 0x7F && c != ':' && c != ',' && c != '_';
        if (fits) out += c;
        else if (!out.empty() && out.back() != ' ') out += ' ';
        if (out.size() >= kNameMost) break;
    }
    while (!out.empty() && out.back() == ' ') out.pop_back();
    if (!out.empty()) return out;
    for (const char c : code) out += static_cast<char>(c >= 'a' && c <= 'z' ? c - 'a' + 'A' : c);
    return out;
}

// A pack's name: its character.ini's `name`, else the first line, which the importer writes ("# Clive Rosfield, from
// TEKKEN 8 (made ...)"), else its code.
inline std::string name_in(std::istream& ini, const std::string& code) {
    std::string line, first, named;
    for (bool top = true; std::getline(ini, line); top = false) {
        if (top && line.starts_with("# ")) first = line.substr(2, line.find(", from ") == std::string::npos ? 0 : line.find(", from ") - 2);
        const std::string plain = line.substr(0, line.find('#'));
        const size_t equals = plain.find('=');
        if (equals == std::string::npos) continue;
        std::string key;
        for (const char c : plain.substr(0, equals))
            if (c != ' ' && c != '\t') key += c;
        if (key == "name") named = plain.substr(equals + 1);
    }
    return plain_name(plain_name(named, "").empty() ? first : named, code);
}

// The codes this phone must say what it has of: both players' picks.
inline std::set<std::string> asked(const Picks& a, const Picks& b) {
    std::set<std::string> codes;
    for (const Picks* picks : {&a, &b})
        for (const Pick& p : *picks)
            if (!p.code.empty()) codes.insert(p.code);
    return codes;
}

// "2 <pick> <pick> <haves>": a pick is "-" or code:costume:outfit or "-":donor:name (blanks as _); the haves are "-"
// or code:- (none) or code:place:with:print, by commas.
inline std::string text_of(const Told& t) {
    std::string out = "2";
    for (const Pick& p : t.picks) {
        if (p.code.empty()) {
            out += " -";
            continue;
        }
        std::string name = plain_name(p.name, p.code);
        for (char& c : name)
            if (c == ' ') c = '_';
        out += " " + p.code + ":" + std::to_string(p.costume) + ":" + (p.outfit.empty() ? "-" : p.outfit) + ":" +
               std::to_string(p.donor) + ":" + name;
    }
    std::string haves;
    for (const auto& [code, h] : t.haves) {
        char text[64];
        if (h.place < 0) std::snprintf(text, sizeof text, ":-");
        else std::snprintf(text, sizeof text, ":%d:%d:%016llx", h.place, h.with, static_cast<unsigned long long>(h.print));
        haves += (haves.empty() ? "" : ",") + code + text;
    }
    return out + " " + (haves.empty() ? "-" : haves);
}

// Another phone's text; nothing when it is not one this version reads.
inline std::optional<Told> read(const std::string& text) {
    std::istringstream words(text);
    std::string version, pick[2], haves;
    if (!(words >> version >> pick[0] >> pick[1] >> haves) || version != "2") return std::nullopt;
    const auto number = [](const std::string& s, uint32_t most) -> std::optional<uint32_t> {
        if (s.empty() || s.size() > 3 || s.find_first_not_of("0123456789") != std::string::npos) return std::nullopt;
        const uint32_t n = static_cast<uint32_t>(std::stoul(s));
        return n <= most ? std::optional(n) : std::nullopt;
    };
    Told t;
    for (int m = 0; m < 2; ++m) {
        if (pick[m] == "-") continue;
        std::istringstream fields(pick[m]);
        std::string code, costume, outfit, donor, name;
        std::getline(fields, code, ':');
        std::getline(fields, costume, ':');
        std::getline(fields, outfit, ':');
        std::getline(fields, donor, ':');
        std::getline(fields, name);
        const auto c = number(costume, 1), d = number(donor, 58);
        if (!is_code(code) || !c || !d || (outfit != "-" && !is_code(outfit))) return std::nullopt;
        t.picks[m] = {code, *c, outfit == "-" ? "" : outfit, *d, plain_name(name, code)};
    }
    if (haves != "-") {
        std::istringstream list(haves);
        for (std::string item; std::getline(list, item, ',');) {
            if (item.size() < 5 || item[3] != ':' || !is_code(item.substr(0, 3)) || t.haves.size() >= 8) return std::nullopt;
            Have& h = t.haves[item.substr(0, 3)];
            if (item.substr(4) == "-") continue;
            std::istringstream fields(item.substr(4));
            std::string place, with, print;
            std::getline(fields, place, ':');
            std::getline(fields, with, ':');
            std::getline(fields, print);
            const auto p = number(place, kPlaces - 1), w = number(with, kPlaces - 1);
            if (!p || !w || print.size() != 16 || print.find_first_not_of("0123456789abcdef") != std::string::npos) return std::nullopt;
            h = {static_cast<int>(*p), static_cast<int>(*w), std::stoull(print, nullptr, 16)};
        }
    }
    return t;
}

// ---- the print

struct Place {
    uint32_t row = 0, id = 0; // its motion row and its select id, which its moves name
};

// 16-bit words, high byte first as the console has them; a last odd byte counts as one.
inline uint64_t print_of(std::span<const uint8_t> data, Place a, Place b, uint64_t h) {
    constexpr uint64_t kPrime = 0x100000001B3ull;
    for (size_t i = 0; i < data.size(); i += 2) {
        uint32_t v = data[i] << 8 | (i + 1 < data.size() ? data[i + 1] : 0);
        if (v == a.row || v == b.row) v = 0x10000;                          // a row, whose of the two is not said
        else if (v >> 8 == a.id || v >> 8 == b.id) v = 0x20000 | (v & 0xFF); // a line of its subtitles: id << 8 | line
        h = (h ^ v) * kPrime;
        h ^= h >> 47;
    }
    return (h ^ data.size()) * kPrime;
}

// ---- the decision

enum class Verdict {
    kPending,    // not both have said all of it yet
    kSame,       // both have it, of the same files
    kThisLacks,  // this phone has none of that code
    kOtherLacks, // the other has none
    kDiffers,    // both have one of that code, not the same
};

// Of what the two phones say of a code, `mine` this phone's. Both come to the same from the same two texts.
inline Verdict verdict(const std::string& code, const Haves& mine, const Haves& theirs) {
    const auto a = mine.find(code), b = theirs.find(code);
    if (a == mine.end() || b == theirs.end()) return Verdict::kPending;
    if (a->second.place < 0) return Verdict::kThisLacks;
    if (b->second.place < 0) return Verdict::kOtherLacks;
    if (a->second.with != b->second.place || b->second.with != a->second.place) return Verdict::kPending;
    return a->second.print == b->second.print ? Verdict::kSame : Verdict::kDiffers;
}

// The other phone's place a print of this phone's is to leave out: what it said, else this phone's own.
inline int other_place(const std::string& code, int own, const Haves& theirs) {
    const auto b = theirs.find(code);
    return b != theirs.end() && b->second.place >= 0 ? b->second.place : own;
}

// ---- the sides

// The side (0 or 1) this phone's player has, by whose profile each side of the match is (its kind: 1 this phone's
// player, 2 and 3 another phone's, before and after his record has come, 5 the CPU, -1 nobody yet). In the select and
// the warm-up it is side 0; in the match the one who has opened the room has side 0 on both phones, so the one who
// joined has side 1. `last`: what it was, for the moments in which the sides say nothing. -1: a match of two others.
inline int own_side(int kind0, int kind1, int last) {
    const auto away = [](int kind) { return kind == 2 || kind == 3; };
    if (kind0 == 1 && kind1 != 1) return 0;
    if (kind1 == 1 && kind0 != 1) return 1;
    if (away(kind0) && away(kind1)) return -1;
    return last;
}

} // namespace cafe::title::online_match
