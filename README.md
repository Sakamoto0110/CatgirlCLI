# CatgirlCLI

`catgirl-scene25` is a C++20 command-line consumer of the CatgirlGraphEngine
SDK. It uses the public C ABI for catalog loading, scene request validation
and all scene operations. The CLI handles files, command names and JSON
presentation.

## Build and run

Run from the CatgirlCLI checkout with CMake 3.25 or newer and the Visual Studio
C++ toolchain. The following example uses the workspace's Windows x64 Release
SDK and the Visual Studio 2026 generator.

```powershell
$sdk = (Resolve-Path ../SDKs/CatgirlGraphEngine/0.1.0.1).Path
$catalog = (Resolve-Path ../SDKs/CatgirlGraphEngine/catalogs/2.5.2).Path
cmake -S . -B build/consolidation-release -G 'Visual Studio 18 2026' -A x64 "-DCMAKE_PREFIX_PATH=$sdk"
cmake --build build/consolidation-release --config Release --target catgirl-scene25
cmake --install build/consolidation-release --config Release --prefix build/consolidated

$cli = (Resolve-Path build/consolidated/bin/catgirl-scene25.exe).Path
$draft = (Resolve-Path ../Worktrees/CatgirlGraphExplorer/expansion25a/tests/fixtures/scene25/scene.json).Path
& $cli $catalog evaluate $draft
& $cli --identity
```

The build output is `build/consolidation-release/bin/Release`. The Windows
install places the executable and SDK DLL in the same `bin` directory. Scene
commands require the Engine version selected at configure time. `--identity`
prints the version, ABI version and actual loaded module path.

```
catgirl-scene25 <scene-catalog-directory> <evaluate|rebase|migrate|query|edit> <input.json> [request.json]
```

The catalog directory contains `manifest.json`, `graph.json` and
`scene25.json`. A successful operation writes two-space-indented JSON to
stdout and exits with code `0`. Errors are prefixed with `Scene25:` on stderr
and exit with code `1`. Input files are read-only.

| Command | Input and optional request |
| --- | --- |
| `evaluate` | A SceneDraft. Returns its effective state, field states and diagnostics. |
| `rebase` | A SceneDraft. Returns the draft rebased from a recognized earlier catalog revision. |
| `migrate` | A legacy selection. The request may set `characterId` and `sourceCatalogRef`. |
| `query` | A SceneDraft and a request with `owner` and search options. |
| `edit` | A SceneDraft and a request with `operation` and its arguments. Returns `draft`, `report` and `evaluation`. |

Edit operations retain their original request shapes.

| `operation` | Other request members |
| --- | --- |
| `copyTraits` | `sourceId`, `targetId`, `fields` |
| `action` | `characterId`, `actionId` (a string or `null`) |
| `interactionType` | `interactionId`, `typeId` |
| `activate` | `activeCharacterIds` |
| `rename` | `characterId`, `alias` |
| `createCharacter` | `id`, optional `alias` |
| `removeCharacter` | `id` |
| `preset` | `presetId`, `roles`, `instanceId` |
| `promote` | Operates on a legacy draft. |

## Offline parity

The test compares the exit code and exact stdout and stderr bytes for every
case. It tests all five commands, every edit operation, all four query modes,
bounded and cancelled queries, malformed inputs, seven Studio contract
fixtures and 50 archived drafts. Use Python 3.11 or newer.

From the CatgirlCLI checkout, run the candidate from the standalone install
using the captured Windows reference and input archive in `tests/reference/`.
The archive preserves Studio's generated character IDs for byte-for-byte
comparison across test runs.

```powershell
python tests/check_parity.py --cli build/consolidated/bin/catgirl-scene25.exe `
    --catalog $catalog --sdk $sdk `
    --baseline tests/reference/scene25-2.5.2-win-x64.json --output build/consolidated-parity
```

The script starts each process from a separate working directory with only
Windows system directories in `PATH`. It verifies the SDK manifest and its
file digests, checks that the loaded DLL is app-local, and compares its digest
with the SDK manifest. `build/consolidated-parity/report.json` records the
comparison and the loaded DLL identity. Each case's stdout and stderr are
retained alongside the report.

To recapture the reference, omit `--baseline` and `--sdk`, point `--cli` to the
legacy binary built from `Worktrees/CatgirlGraphExplorer/expansion25a`, and
use a different `--output` directory. The original CLI source used for the
capture is `src/SceneCli.cpp` in that registered worktree at base
`c4ca5f11cb2a08234546a7a16b62d9f5fbfe1e9b` with the local 2.5.2 changes.
The CLI fixtures came from `tests/fixtures/scene25` in that checkout. The
Studio fixtures came from Release `CatalogCheck` in the registered
`Worktrees/CatgirlStudio/expansion25` checkout. The command used
`--scene-evidence` with the 2.5.2 catalog and `--replay-plan v251-shots/plan/prepared.json`.
Use `--explorer-fixtures` and `--studio-fixtures` together to capture a run
with different fixtures.

CatgirlCLI uses the same vendored nlohmann JSON header as the Explorer
worktree to retain its JSON file diagnostics and output formatting. Its MIT
license is in `third_party/nlohmann/LICENSE.MIT`.
