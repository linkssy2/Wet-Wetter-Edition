cmake_minimum_required(VERSION 3.25)
project(WET LANGUAGES C CXX)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
option(WET_SHIPPING "Build an isolated host for local player compilation" OFF)
if(WET_SHIPPING)
    set(XEX_GENERATED_ROOT "${CMAKE_BINARY_DIR}/generated")
    add_compile_options("$<$<COMPILE_LANGUAGE:C,CXX>:-ffile-prefix-map=${CMAKE_SOURCE_DIR}=.>")
endif()
include(sdk/cmake/XexRecomp.cmake)
file(GLOB XEX_HOST_SOURCES CONFIGURE_DEPENDS src/common/*.cpp)
add_xex_image(WET disc/default.xex game.toml 128 game)
target_sources(WET PRIVATE src/wet.rc)
include(src/live/guide.cmake)
set_property(TARGET WET_code APPEND PROPERTY LINK_DEPENDS "$<TARGET_FILE:WET>")
if(WET_SHIPPING)
    # Both inherited loopback and achievement test paths are development-only.
    target_compile_definitions(wet_guide PRIVATE XEX_NO_TEST_FIXTURES=1)
    set_property(SOURCE sdk/runtime/xam/net.cpp
                 APPEND PROPERTY COMPILE_DEFINITIONS XEX_NO_TEST_FIXTURES=1)
    add_executable(wet_extract tools/wet_extract.cpp sdk/runtime/xex/xex.cpp sdk/runtime/xex/lzx.cpp)
    set_target_properties(wet_extract PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${XEX_COMPILER_DIR}")
    target_include_directories(wet_extract PRIVATE sdk/runtime)
    add_dependencies(WET wet_extract)
    set_source_files_properties("${XEX_GENERATED_ROOT}/game/host_bodies.cpp" PROPERTIES COMPILE_OPTIONS "-ffunction-sections")
    get_target_property(host_link WET LINK_OPTIONS)
    list(REMOVE_ITEM host_link -g)
    set_property(TARGET WET PROPERTY LINK_OPTIONS "${host_link}")
    target_link_options(WET PRIVATE -Wl,/OPT:REF)
endif()

# The normal guest imports WET.exe by name. Keep the replay host and its import
# library separate while sharing the same generated exports and guest DLL.
get_target_property(replay_sources WET SOURCES)
add_executable(WET_replay WIN32 EXCLUDE_FROM_ALL ${replay_sources})
if(WET_SHIPPING)
    # Test only. The portable installer supplies the guest from the verified disc.
    add_dependencies(WET_replay WET)
else()
    add_dependencies(WET_replay WET_code)
endif()
foreach(prop IN ITEMS INCLUDE_DIRECTORIES COMPILE_OPTIONS COMPILE_DEFINITIONS LINK_OPTIONS LINK_LIBRARIES)
    get_target_property(value WET ${prop})
    set_property(TARGET WET_replay PROPERTY ${prop} "${value}")
endforeach()
target_compile_definitions(WET_replay PRIVATE WET_REPLAY=1)
# Apply after copying definitions so the separate replay retains F3 and traces.
if(WET_SHIPPING)
    target_compile_definitions(WET PRIVATE WET_SHIPPING=1)
endif()
set_target_properties(WET_replay PROPERTIES
    OUTPUT_NAME WET ENABLE_EXPORTS ON DEFINE_SYMBOL WET_EXPORTS
    LINK_DEPENDS "$<TARGET_FILE:WET>"
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/replay"
    ARCHIVE_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/replay"
    PDB_OUTPUT_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/replay")
