cmake_minimum_required(VERSION 3.25)
project(CatgirlCLI LANGUAGES CXX)

include(GNUInstallDirs)
set(CATGIRLCLI_ENGINE_SDK_VERSION "0.1.0.2" CACHE STRING
    "Exact version of the weighted CatgirlGraphEngine SDK")
find_package(CatgirlGraphEngine ${CATGIRLCLI_ENGINE_SDK_VERSION} EXACT CONFIG REQUIRED
    HINTS "${CMAKE_CURRENT_SOURCE_DIR}/../SDKs/CatgirlGraphEngine/0.1.0.2")

set(runtime_dir "${CMAKE_CURRENT_BINARY_DIR}/bin/$<CONFIG>")
add_executable(catgirl-scene25 src/CatgirlSceneCli.cpp)
target_compile_features(catgirl-scene25 PRIVATE cxx_std_20)
target_compile_definitions(catgirl-scene25 PRIVATE CATGIRLCLI_ENGINE_VERSION="${CatgirlGraphEngine_VERSION}")
target_include_directories(catgirl-scene25 SYSTEM PRIVATE third_party)
target_link_libraries(catgirl-scene25 PRIVATE CatgirlGraphEngine::CatgirlGraphEngine ${CMAKE_DL_LIBS})
set_target_properties(catgirl-scene25 PROPERTIES
    CXX_EXTENSIONS OFF
    RUNTIME_OUTPUT_DIRECTORY "${runtime_dir}")

if(MSVC)
    target_compile_options(catgirl-scene25 PRIVATE /utf-8 /W4)
    set_target_properties(catgirl-scene25 PROPERTIES
        MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
endif()

if(WIN32)
    add_custom_target(stage-catgirl-graph-engine
        COMMAND "${CMAKE_COMMAND}" -E make_directory "${runtime_dir}"
        COMMAND "${CMAKE_COMMAND}" -E copy_if_different
            "$<TARGET_FILE:CatgirlGraphEngine::CatgirlGraphEngine>" "${runtime_dir}"
        VERBATIM)
    add_dependencies(catgirl-scene25 stage-catgirl-graph-engine)
elseif(APPLE)
    set_target_properties(catgirl-scene25 PROPERTIES INSTALL_RPATH "@loader_path/../${CMAKE_INSTALL_LIBDIR}")
else()
    set_target_properties(catgirl-scene25 PROPERTIES INSTALL_RPATH "$ORIGIN/../${CMAKE_INSTALL_LIBDIR}")
endif()

install(TARGETS catgirl-scene25 RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}")
install(IMPORTED_RUNTIME_ARTIFACTS CatgirlGraphEngine::CatgirlGraphEngine
    RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}"
    LIBRARY DESTINATION "${CMAKE_INSTALL_LIBDIR}")
install(FILES third_party/nlohmann/LICENSE.MIT
    DESTINATION "${CMAKE_INSTALL_DATADIR}/licenses/CatgirlCLI" RENAME nlohmann-json.LICENSE.MIT)
