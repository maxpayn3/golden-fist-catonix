#pragma once

// What `launcher.py status --game GAME` answers, for the launcher where there is no Python (Android): every fighter the
// importer knows and the state of their pack in the characters folder (added, older, newer, to update, what all added
// fighters share not made for it, ...), worked out as tools/characters/launcher.py status() does on a device without
// Steam, Tekken 7, Tekken 8 or a 3DS game image: fighters come there from files (the launcher's Import from a File;
// their updates are new exports from the computer with the games) and from a Tekken 3 disc image. One line of JSON,
// which launcher/core/status.h parse_status reads.

#include <filesystem>
#include <string>

namespace fighters {

// folder: the characters folder (empty: packs::default_folder()); game: the installed game (a folder, or the player's
// .wua read where it is), whose readability it tells.
// tekken3 (CATONIX): the Tekken 3 disc image the player chose on the phone, as the app's pack maker found it
// (tools/android/ttt2_phone.py check): its fighters are made here from it.
struct DiscImage {
    bool chosen = false, found = false;
    std::string path;  // the files' names, for the player
    std::string title; // what it is, when found
    std::string kind;  // why not, when not found: the reason's key ...
    std::string error; // ... and for the player
};
std::string status_json(const std::filesystem::path& folder, const std::filesystem::path& game,
                        const DiscImage& tekken3 = {});

} // namespace fighters
