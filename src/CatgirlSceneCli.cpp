#include <CatgirlGraphEngine/CatgirlGraphEngine.h>
#include <nlohmann/json.hpp>

#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>
#include <memory>
#include <set>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#else
#include <dlfcn.h>
#endif

namespace {
using Json = nlohmann::json;
using Buffer = std::unique_ptr<cge_buffer, decltype(&cge_v1_buffer_release)>;
using Catalog = std::unique_ptr<cge_catalog, decltype(&cge_v1_catalog_release)>;

constexpr auto usage =
    "Usage: catgirl-scene25 <scene-catalog-directory> <evaluate|rebase|migrate|query|edit> <input.json> [request.json]";
constexpr auto weightedUsage =
    "Usage: catgirl-scene25 <scene-catalog-directory> <weighted-rank|weighted-sample> <draft.json> <request.json>";

cge_utf8 AsView(std::string_view text) {
    return {text.data(), text.size()};
}

std::string_view AsString(cge_utf8 text) {
    if (text.size == 0) return {};
    return {text.data, static_cast<std::size_t>(text.size)};
}

void Check(cge_status status, cge_buffer* rawError) {
    const Buffer error(rawError, cge_v1_buffer_release);
    if (status == CGE_OK) return;
    if (error) throw std::runtime_error(std::string(AsString(cge_v1_buffer_view(error.get()))));
    throw std::runtime_error("CatgirlGraphEngine failed with status " + std::to_string(status));
}

std::string ReadFile(const std::filesystem::path& path, std::string openError) {
    std::ifstream file(path, std::ios::binary);
    if (!file) throw std::runtime_error(std::move(openError));
    return {std::istreambuf_iterator<char>(file), std::istreambuf_iterator<char>()};
}

std::string ReadSceneFile(const std::filesystem::path& path) {
    if (std::filesystem::file_size(path) > 16 * 1024 * 1024)
        throw std::invalid_argument("Scene input is over 16 MiB");
    auto bytes = ReadFile(path, "Cannot open scene JSON");

    // Preserve legacy JSON diagnostics before reading the next file.
    std::vector<std::set<std::string>> members;
    static_cast<void>(Json::parse(bytes.begin(), bytes.end(), [&](int depth, Json::parse_event_t event, Json& part) {
        if (depth > 64) throw std::invalid_argument("Scene JSON nesting exceeds the supported depth");
        if (event == Json::parse_event_t::object_start) members.emplace_back();
        if (event == Json::parse_event_t::key && !members.back().insert(part.get<std::string>()).second)
            throw std::invalid_argument("Duplicate JSON member");
        if (event == Json::parse_event_t::object_end) members.pop_back();
        return true;
    }));
    return bytes;
}

Catalog OpenCatalog(const std::filesystem::path& directory) {
    const auto manifest = ReadSceneFile(directory / "manifest.json");
    const auto graphPath = directory / "graph.json";
    const auto graph = ReadFile(graphPath, "Cannot read the graph dataset: " + graphPath.string());
    const auto rules = ReadSceneFile(directory / "scene25.json");

    cge_catalog* handle = nullptr;
    cge_buffer* error = nullptr;
    const auto status = cge_v1_catalog_open(AsView(manifest), AsView(graph), AsView(rules), &handle, &error);
    Catalog catalog(handle, cge_v1_catalog_release);
    Check(status, error);
    return catalog;
}

cge_scene_operation ParseCommand(std::string_view command) {
    if (command == "evaluate") return CGE_SCENE_EVALUATE;
    if (command == "rebase") return CGE_SCENE_REBASE;
    if (command == "migrate") return CGE_SCENE_MIGRATE;
    if (command == "query") return CGE_SCENE_QUERY;
    if (command == "edit") return CGE_SCENE_EDIT;
    if (command == "weighted-rank") return CGE_SCENE_WEIGHTED_RANK;
    if (command == "weighted-sample") return CGE_SCENE_WEIGHTED_SAMPLE;
    throw std::invalid_argument("Unknown scene command");
}

std::filesystem::path LoadedEnginePath() {
#ifdef _WIN32
    HMODULE module = nullptr;
    if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                            reinterpret_cast<LPCWSTR>(&cge_v1_abi_version), &module))
        throw std::runtime_error("Cannot locate the loaded CatgirlGraphEngine module");
    std::wstring path(260, L'\0');
    for (;;) {
        const auto size = GetModuleFileNameW(module, path.data(), static_cast<DWORD>(path.size()));
        if (size == 0) throw std::runtime_error("Cannot read the loaded CatgirlGraphEngine module path");
        if (size < path.size()) return std::filesystem::path(path.substr(0, size));
        path.resize(path.size() * 2);
    }
#else
    Dl_info module{};
    if (!dladdr(reinterpret_cast<const void*>(&cge_v1_abi_version), &module) || !module.dli_fname)
        throw std::runtime_error("Cannot locate the loaded CatgirlGraphEngine module");
    return std::filesystem::absolute(module.dli_fname);
#endif
}

void PrintIdentity() {
    const auto path = LoadedEnginePath().u8string();
    const auto utf8 = std::string(reinterpret_cast<const char*>(path.data()), path.size());
    const Json identity = {{"abiVersion", cge_v1_abi_version()},
                           {"modulePath", utf8},
                           {"version", AsString(cge_v1_version())}};
    std::cout << identity.dump(2) << '\n';
}
}  // namespace

int main(int argc, char* argv[]) {
    try {
        if (argc == 2 && std::string_view(argv[1]) == "--identity") {
            PrintIdentity();
            return 0;
        }
        if (argc == 2 && std::string_view(argv[1]) == "--help") {
            std::cout << usage << '\n' << weightedUsage << '\n'
                      << "Usage: catgirl-scene25 --identity\n";
            return 0;
        }
        if (argc < 4 || argc > 5) throw std::invalid_argument(usage);
        if (cge_v1_abi_version() != CGE_ABI_VERSION)
            throw std::runtime_error("Unsupported CatgirlGraphEngine ABI version");
        if (AsString(cge_v1_version()) != CATGIRLCLI_ENGINE_VERSION)
            throw std::runtime_error("Unsupported CatgirlGraphEngine version");

        const auto catalog = OpenCatalog(argv[1]);
        const auto draft = ReadSceneFile(argv[3]);
        const auto request = argc == 5 ? ReadSceneFile(argv[4]) : std::string();
        const auto operation = ParseCommand(argv[2]);
        const bool weighted = operation == CGE_SCENE_WEIGHTED_RANK || operation == CGE_SCENE_WEIGHTED_SAMPLE;
        if (weighted && argc != 5)
            throw std::invalid_argument(std::string("Weighted selection requires a request JSON file. ") + weightedUsage);

        cge_buffer* rawOutput = nullptr;
        cge_buffer* error = nullptr;
        const auto status = cge_v1_scene_execute(catalog.get(), operation, AsView(draft),
                                                argc == 5 ? AsView(request) : cge_utf8{}, &rawOutput, &error);
        const Buffer output(rawOutput, cge_v1_buffer_release);
        Check(status, error);
        if (!output) throw std::runtime_error("CatgirlGraphEngine returned no scene result");
        const auto result = AsString(cge_v1_buffer_view(output.get()));
        if (weighted)
            std::cout << result << '\n';
        else
            std::cout << Json::parse(result).dump(2) << '\n';
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "Scene25: " << error.what() << '\n';
        return 1;
    }
}
