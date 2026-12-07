# CatgirlCLI

`catgirl-scene25` is a C++20 command-line consumer of the CatgirlGraphEngine
SDK. It uses the public C ABI for catalog loading, scene request validation
and all scene operations. The CLI handles files, command names and JSON
presentation.

## Build and run

Run from the CatgirlCLI checkout. This example uses the CMake bundled with
Visual Studio 2026 and the workspace's Windows x64 Release SDK.

```powershell
$sdk = (Resolve-Path ../SDKs/CatgirlGraphEngine/0.1.0.2).Path
$catalog = (Resolve-Path ../SDKs/CatgirlGraphEngine/catalogs/2.5.2).Path
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$cmake = & $vswhere -latest -products '*' -find 'Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe' |
    Select-Object -First 1
& $cmake -S . -B build/weighted-release -G 'Visual Studio 18 2026' -A x64 "-DCMAKE_PREFIX_PATH=$sdk"
& $cmake --build build/weighted-release --config Release --target catgirl-scene25
& $cmake --install build/weighted-release --config Release --prefix build/weighted

$cli = (Resolve-Path build/weighted/bin/catgirl-scene25.exe).Path
$draft = (Resolve-Path ../Worktrees/CatgirlGraphExplorer/expansion25a/tests/fixtures/scene25/scene.json).Path
& $cli $catalog evaluate $draft
& $cli --identity
```

The build output is `build/weighted-release/bin/Release`. The local install
places the executable and SDK DLL in `build/weighted/bin`. Scene commands
require ABI 1 and the exact Engine version selected at configure time.
`--identity` prints the version, ABI version and actual loaded module path.
Use `--help` to see both command forms.

To build against the historical weighted preview, use a fresh build directory and
set `-DCATGIRLCLI_ENGINE_SDK_VERSION=0.1.0.1` and
`-DCMAKE_PREFIX_PATH=<CatgirlGraphEngine build>/cge-todo-003-native/sdk-candidate`.
The installed consolidation SDK also reports 0.1.0.1. Use the preview package
manifest and DLL digest to distinguish the two packages.

```
catgirl-scene25 <scene-catalog-directory> <evaluate|rebase|migrate|query|edit> <input.json> [request.json]
```

The catalog directory contains `manifest.json`, `graph.json` and
`scene25.json`. A successful legacy command writes two-space-indented JSON to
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

## Weighted selection

```
catgirl-scene25 <scene-catalog-directory> <weighted-rank|weighted-sample> <draft.json> <request.json>
```

Both commands require a current SceneDraft and a request file following the
[SDK weighted selection contract](../CatgirlGraphEngine/docs/weighted-selection.md).
Use explicit alternatives with canonical assignments. To apply a preference set,
supply both `preferences` and its matching `preferenceRevision`. Omitting
both gives all eligible candidates neutral scores. The draft and any preference
set must identify the loaded catalog. The CLI forwards the request to the SDK
and writes the native `catgirl.scene-weighted-selection/1` JSON to stdout.

| Command | Result |
| --- | --- |
| `weighted-rank` | Ranks the explicit domain and exposes scoped contributions, scores, candidate reasons and evaluator diagnostics. |
| `weighted-sample` | Returns the same ranking and explanations, with probabilities and draws for the supplied unsigned 64-bit seeds. Modes are `low`, `normal`, `high` and `chaos`. Defaults are `normal` and seed `0`. |

The SDK limits each call to 64 alternatives, 16 assignments per alternative,
128 reviewed edges and eight active actors. Sampling accepts up to 50,000 seeds
and preserves request order and repeated seeds. The SDK exhausts the supplied
domain synchronously.

`SAT`, `UNSAT` and `UNKNOWN` are valid JSON results and exit with code `0`.
`UNKNOWN` indicates unresolved eligibility and produces no draws. Invalid
requests, catalog mismatches and revision mismatches use the usual error stream
and exit with code `1`. Weighted commands are opt-in. Legacy commands retain
their existing evaluation and search behavior.

### Replay the NativePilot offline

Run the following from the CatgirlCLI checkout against the local install. Use
a fresh output directory for each replay.

```powershell
python -B tests/replay_weighted.py --cli $cli --catalog $catalog --sdk $sdk `
    --pilot ../Evidence/GraphEngine/Calibration/NativePilot/native-pilot.json `
    --output build/weighted-replay
```

The runner extracts the exact pilot draft and request. It keeps the native
ranking, explanations and one JSON output per mode for seeds 0 through 32,767.
It also verifies the recorded fixed draws, neutral preferences, locks,
conflicts, catalog and revision rejections, and seed limits. The report
records the executable hash and compares the app-local DLL actually loaded by
the CLI against the supplied SDK manifest. The `inputs` directory contains the
requests used, including `rank-draft.json` and `rank-request.json` for manual
replay.

### Replay a saved preference revision

Run `tests/replay_saved_preference.py` with the standalone CLI, its SDK package
and the catalog. Supply the SDK's saved preference document with `--saved`
and the preference document returned after reopening it with `--reopened`.
Both are `catgirl.scene-preferences/1` JSON objects. Use a disposable copy
when exercising authoring or persistence in another application.

The `--fixture` JSON object contains `draft`, `alternatives`, `sampling`
(with `temperature` and `seeds`), and `expected` (with the complete native
`rank` and `sample` outputs for that revision). The runner compares every
result field, including breakdowns, and verifies that the saved and reopened
requests produce identical stdout bytes. It also checks mismatched revision
and catalog errors. Supply a fresh directory with `--output` to retain the
report and native outputs. The input preference files are read-only.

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
python -B tests/check_parity.py --cli $cli `
    --catalog $catalog --sdk $sdk `
    --baseline tests/reference/scene25-2.5.2-win-x64.json --output build/weighted-parity108
```

The script starts each process from a separate working directory with only
Windows system directories in `PATH`. It verifies the SDK manifest and its
file digests, checks that the loaded DLL is app-local, and compares its digest
with the SDK manifest. `build/weighted-parity108/report.json` records the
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
