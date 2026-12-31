# The pack maker alone (launcher/fighters/packmaker.cpp) as a static ARM64 Linux program, for its tests on a PC under
# qemu-aarch64-static (tests/packmaker/run.sh): the same sources and Python build as the app's, with Debian's
# aarch64-linux-gnu compiler in place of the NDK's.
cmake_minimum_required(VERSION 3.20)
project(packmaker_test LANGUAGES C CXX)
set(CMAKE_CXX_STANDARD 20)
set(REPO ${CMAKE_CURRENT_SOURCE_DIR}/../..)
set(BUILD_TESTING OFF)
include(FetchContent)
set(ZSTD_BUILD_PROGRAMS OFF CACHE BOOL "" FORCE)
set(ZSTD_BUILD_TESTS OFF CACHE BOOL "" FORCE)
set(ZSTD_BUILD_SHARED OFF CACHE BOOL "" FORCE)
FetchContent_Declare(zstd URL https://github.com/facebook/zstd/archive/refs/tags/v1.5.7.tar.gz
    URL_HASH SHA256=37d7284556b20954e56e1ca85b80226768902e2edabd3b649e9e72c0c9012ee3 SOURCE_SUBDIR build/cmake)
FetchContent_MakeAvailable(zstd)
add_library(test_zarchive STATIC ${REPO}/third_party/ZArchive/src/zarchivereader.cpp
    ${REPO}/third_party/ZArchive/src/zarchivewriter.cpp ${REPO}/third_party/ZArchive/src/sha_256.c)
target_include_directories(test_zarchive PUBLIC ${REPO}/third_party/ZArchive/include)
target_link_libraries(test_zarchive PRIVATE libzstd_static)
set_source_files_properties(${REPO}/third_party/ZArchive/src/zarchivewriter.cpp PROPERTIES COMPILE_OPTIONS "-include;cstdlib")
add_library(ZArchive::zarchive ALIAS test_zarchive)
add_subdirectory(${REPO}/launcher/core core)
add_subdirectory(${REPO}/launcher/fighters fighters)
# A folder made into a .wua (tests/packmaker/run.sh's made-up game).
add_executable(make_wua make_wua.cpp)
target_link_libraries(make_wua PRIVATE test_zarchive)
target_link_options(make_wua PRIVATE -static)
