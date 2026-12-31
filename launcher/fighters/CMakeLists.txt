# Importing fighters from a file (import_character.py --import) and telling what is in one (launcher.py file), in C++
# for the launcher where there is no Python (Android): ttt2_fighters, which the launcher calls in its own process, and
# ttt2-fighters, the same on the command line (tests). The PC's launcher still runs the Python importer.
#
# Needs zlib (the game's own dependency; Android's NDK has it): without it this folder is left out.
if(NOT TARGET ZLIB::ZLIB)
    find_package(ZLIB QUIET)
endif()
if(NOT TARGET ZLIB::ZLIB)
    message(STATUS "launcher/fighters: no zlib, the C++ file import is left out")
    return()
endif()

# (Android: by its name, so that the static pack maker gets the NDK's libz.a and the app's libraries the system's libz.so;
# FindZLIB names the .so's own path.)
set(ttt2_zlib ZLIB::ZLIB)
if(ANDROID)
    set(ttt2_zlib z)
endif()

add_library(ttt2_fighters STATIC
    archive.cpp
    art.cpp
    bc.cpp
    definitions.cpp
    fighter_file.cpp
    fighters.cpp
    image.cpp
    lmb.cpp
    nut.cpp
    packs.cpp
    pyjson.cpp
    shared_build.cpp
    fighters_status.cpp
    subtitles.cpp
    unicode.cpp
    voice.cpp
    zip.cpp)
target_include_directories(ttt2_fighters PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
target_compile_features(ttt2_fighters PUBLIC cxx_std_20)
target_compile_options(ttt2_fighters PRIVATE -Wall -Wextra)
# (what is made from the packs' pictures must come out as the Python's arithmetic makes it: no fused multiply-adds)
target_compile_options(ttt2_fighters PRIVATE -ffp-contract=off)
target_link_libraries(ttt2_fighters PUBLIC ttt2_launcher_core PRIVATE ${ttt2_zlib})
# The game read from the player's .wua where it is (the Android app never unpacks it), as the game itself reads it
# (runtime/src/wua.cpp): where ZArchive is built (not in the launcher-only builds).
if(TARGET ZArchive::zarchive)
    target_sources(ttt2_fighters PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/../../runtime/src/wua.cpp)
    target_include_directories(ttt2_fighters PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/../../runtime/src)
    target_link_libraries(ttt2_fighters PRIVATE ZArchive::zarchive)
    target_compile_definitions(ttt2_fighters PRIVATE TTT2_FIGHTERS_WUA=1)
endif()

add_executable(ttt2-fighters tool.cpp)
target_link_libraries(ttt2-fighters PRIVATE ttt2_fighters)
if(ANDROID)
    # (The app runs it from its native library folder, the only place an app may start programs from, where Android
    # puts only lib*.so: FightersService starts it.)
    set_target_properties(ttt2-fighters PROPERTIES OUTPUT_NAME libttt2-fighters SUFFIX ".so"
        RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR})
endif()

# (CATONIX) The pack maker: a fighter made on the phone from the player's own disc image (Gon, from Tekken 3) by the PC's
# importer, with Python, numpy and Pillow built in: TTT2_PYTHON_DIR, tools/android/python.sh's OUT folder for the same
# ABI. A static program: its maths library is its own, so every phone makes the same files (packmaker.cpp).
set(TTT2_PYTHON_DIR "" CACHE PATH "tools/android/python.sh's OUT folder: builds the pack maker (empty: left out)")
if(TTT2_PYTHON_DIR)
    add_executable(ttt2-packmaker packmaker.cpp)
    target_include_directories(ttt2-packmaker SYSTEM PRIVATE ${TTT2_PYTHON_DIR}/include)
    target_link_libraries(ttt2-packmaker PRIVATE ttt2_fighters
        ${TTT2_PYTHON_DIR}/lib/_multiarray_umath.o ${TTT2_PYTHON_DIR}/lib/_umath_linalg.o
        ${TTT2_PYTHON_DIR}/lib/_pocketfft_umath.o ${TTT2_PYTHON_DIR}/lib/_imaging.o
        ${TTT2_PYTHON_DIR}/lib/libpython3.13.a ${ttt2_zlib} m)
    target_link_options(ttt2-packmaker PRIVATE -static LINKER:--gc-sections)
    if(ANDROID)
        target_link_options(ttt2-packmaker PRIVATE LINKER:-z,max-page-size=16384)
        set_target_properties(ttt2-packmaker PROPERTIES OUTPUT_NAME libttt2-packmaker SUFFIX ".so"
            RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR})
    endif()
endif()

if(BUILD_TESTING OR NOT DEFINED BUILD_TESTING)
    add_executable(ttt2_fighters_test fighters_test.cpp)
    target_link_libraries(ttt2_fighters_test PRIVATE ttt2_fighters ZLIB::ZLIB)
    add_test(NAME launcher_fighters_test COMMAND ttt2_fighters_test)
    set_tests_properties(launcher_fighters_test PROPERTIES LABELS launcher)
endif()
