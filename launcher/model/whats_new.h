#pragma once

// (CATONIX) What an update added to the launcher: a small dot marks it for the players who had the app before, on the
// page's entry (Home's row and the page's tab), on its Settings section, and on the item itself. Each dot goes once what
// it is on was opened, and launcher.ini remembers it (news_seen). A first install has none: all is new there.

#include "facts.h"

#include <set>
#include <string>

namespace launcher::model {

struct NewThing {
    const char* id;      // the item: a setting's id, or a group of fighters (its game)
    const char* page;    // "fighters", "settings"
    const char* section; // Settings' section, "" on another page
};

// The next update's go under a line of their own; the older ones stay for those who skip a version.
inline constexpr NewThing kNewThings[] = {
    // after build 20 (version 1.0)
    {"tekken3", "fighters", ""},
    {"catonix", "fighters", ""},
    {"keep-speed", "settings", "display"},
    {"android:online", "settings", "launcher"},
    // (CATONIX) the guests: CJ and Kratos, from the player's own files
    {"guests", "fighters", ""},
    {"frame-skip", "settings", "display"},
};

// news_seen has an item's id once it was opened, "id@page" and "id@section" once only what leads to it was.
inline bool is_new(const LauncherSettings& s, const std::string& id) {
    for (const NewThing& n : kNewThings)
        if (id == n.id) return s.news && !s.news_seen.contains(id);
    return false;
}
inline bool new_on_page(const LauncherSettings& s, const std::string& page) {
    for (const NewThing& n : kNewThings)
        if (page == n.page && is_new(s, n.id) && !s.news_seen.contains(std::string(n.id) + "@page")) return true;
    return false;
}
inline bool new_in_section(const LauncherSettings& s, const std::string& section) {
    for (const NewThing& n : kNewThings)
        if (!section.empty() && section == n.section && is_new(s, n.id) &&
            !s.news_seen.contains(std::string(n.id) + "@section"))
            return true;
    return false;
}

inline void opened_item(LauncherSettings& s, const std::string& id) {
    if (is_new(s, id)) s.news_seen.insert(id);
}
inline void opened_page(LauncherSettings& s, const std::string& page) {
    for (const NewThing& n : kNewThings)
        if (page == n.page && is_new(s, n.id)) s.news_seen.insert(std::string(n.id) + "@page");
}
inline void opened_section(LauncherSettings& s, const std::string& section) {
    for (const NewThing& n : kNewThings)
        if (!section.empty() && section == n.section && is_new(s, n.id))
            s.news_seen.insert(std::string(n.id) + "@section");
}

// The app's start. `first`: this phone had no launcher.ini and has no game, so the app is new to it.
inline void start_news(LauncherSettings& s, bool first) {
    if (first && !s.news)
        for (const NewThing& n : kNewThings) s.news_seen.insert(n.id);
    s.news = true;
}

} // namespace launcher::model
