# (CATONIX) phone_page_test.cpp: Fighters > Tekken 3 as the Android app shows it, on a PC: the launcher's model and the
# fighters' status with Android's branches.
#   cmake -B BUILD -G Ninja tests/phone_page && ninja -C BUILD phone_page_test && BUILD/phone_page_test
cmake_minimum_required(VERSION 3.20)
project(phone_page_test LANGUAGES C CXX)
set(CMAKE_CXX_STANDARD 20)
set(BUILD_TESTING OFF)
set(LAUNCHER ${CMAKE_CURRENT_SOURCE_DIR}/../../launcher)
add_subdirectory(${LAUNCHER}/core core EXCLUDE_FROM_ALL)
# (the core's own Android parts are the NDK's C library's: built as for the PC)
add_compile_definitions(__ANDROID__)
add_subdirectory(${LAUNCHER}/model model EXCLUDE_FROM_ALL)
add_subdirectory(${LAUNCHER}/fighters fighters EXCLUDE_FROM_ALL)
add_executable(phone_page_test phone_page_test.cpp)
target_link_libraries(phone_page_test PRIVATE launcher_model ttt2_fighters)
