"""Capture or replay the legacy Scene25 CLI's observable behavior offline."""

import argparse
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import subprocess
from zipfile import ZipFile


def read_json(path):
    return json.loads(path.read_bytes())


def write_json(path, document):
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass
class Case:
    name: str
    argv: list[str | Path]
    exit_code: int = 0


def cases(catalog, explorer, studio, work):
    scene = explorer / "scene.json"
    legacy = explorer / "legacy.json"
    query = explorer / "query-a.json"

    def write(name, document):
        path = work / f"{name}.json"
        write_json(path, document)
        return path

    def scene_case(name, command, draft=scene, request=None, exit_code=0, data=catalog):
        argv = [data, command, draft]
        if isinstance(request, dict):
            argv.append(write(name + "-request", request))
        elif request is not None:
            argv.append(request)
        return Case(name, argv, exit_code)

    yield Case("usage-no-arguments", [], 1)
    yield Case("usage-missing-arguments", [catalog, "evaluate"], 1)
    yield Case("usage-extra-arguments", [catalog, "evaluate", scene, query, "extra"], 1)
    yield scene_case("evaluate-prior-draft", "evaluate")
    yield scene_case("evaluate-with-unused-request", "evaluate", request=query)
    yield scene_case("rebase-prior-draft", "rebase")
    yield scene_case("migrate-with-defaults", "migrate", legacy)
    yield scene_case("migrate-with-source", "migrate", legacy, explorer / "migration-request.json")

    draft = read_json(scene)
    draft["catalogRef"] = read_json(catalog / "manifest.json")["catalogRef"]
    yield scene_case("rebase-current-draft", "rebase", write("current", draft))
    draft["catalogRef"] = "sha256:" + "0" * 64
    foreign = write("foreign", draft)
    yield scene_case("evaluate-foreign", "evaluate", foreign)
    yield scene_case("rebase-foreign", "rebase", foreign)
    yield scene_case("query-foreign", "query", foreign, query)
    yield scene_case("edit-foreign", "edit", foreign, {"operation": "promote"}, 1)

    yield scene_case("query-count", "query", request=query)
    bounded = read_json(query)
    for mode in ("find", "enumerate", "sample"):
        yield scene_case("query-" + mode, "query", request={**bounded, "mode": mode, "seed": 52, "maxResults": 1})
    yield scene_case("query-cancelled", "query", request={**bounded, "cancel": True})
    yield scene_case("query-max-states", "query", request={**bounded, "maxStates": 1})
    yield scene_case("query-inactive-owner", "query", request={**bounded, "owner": "c"})
    field = "outfit.slots.legs.pieceId"
    yield scene_case("query-effective-containment", "query", request={
        "owner": "a", "scopes": [{"field": field}], "contains": {field: "thighhigh"},
    })
    morphology = deepcopy(read_json(scene))
    morphology["characters"]["b"]["attributes"]["hipWidth"] = "notset"
    morphology["characters"]["b"]["locks"].append("hipWidth")
    yield scene_case("query-neutral-lock", "query", write("morphology", morphology), {
        "mode": "count", "owner": "b", "scopes": [{"field": "attributes.bustSize"},
                                                   {"field": "attributes.hipWidth"}],
    })

    edits = [
        ("copy-traits", {"operation": "copyTraits", "sourceId": "a", "targetId": "b",
                         "fields": ["attributes.hairColor", "attributes.species"]}),
        ("change-action", {"operation": "action", "characterId": "a", "actionId": "photograph"}),
        ("clear-action", {"operation": "action", "characterId": "a", "actionId": None}),
        ("change-interaction", {"operation": "interactionType", "interactionId": "address", "typeId": "wave-to"}),
        ("activate", {"operation": "activate", "activeCharacterIds": ["c", "a", "b"]}),
        ("rename", {"operation": "rename", "characterId": "a", "alias": "Lua 東京"}),
        ("create-character", {"operation": "createCharacter", "id": "d", "alias": "Delta"}),
        ("create-with-default-alias", {"operation": "createCharacter", "id": "d"}),
        ("remove-character", {"operation": "removeCharacter", "id": "b"}),
        ("apply-preset", {"operation": "preset", "presetId": "shore-conversation",
                          "roles": {"speaker": "new-a", "listener": "new-b"}, "instanceId": "new"}),
    ]
    for name, request in edits:
        yield scene_case("edit-" + name, "edit", request=request)

    yield scene_case("edit-promote-legacy", "edit", studio / "legacy-migrated.json", {"operation": "promote"})
    yield scene_case("edit-deactivate-legacy", "edit", studio / "legacy-migrated.json", {
        "operation": "activate", "activeCharacterIds": [],
    })
    yield scene_case("edit-promote-non-legacy", "edit", request={"operation": "promote"}, exit_code=1)
    yield scene_case("edit-unknown-operation", "edit", request={"operation": "unavailable"}, exit_code=1)
    yield scene_case("edit-no-request", "edit", exit_code=1)
    yield scene_case("query-no-request", "query", exit_code=1)
    yield scene_case("query-wrong-owner-type", "query", request={"owner": 123}, exit_code=1)
    yield scene_case("unknown-command", "unavailable", exit_code=1)

    invalid_inputs = {
        "syntax": b'{ "key": ] }',
        "duplicate-member": b'{ "key": 1, "key": 2 }',
        "nesting": b"[" * 66 + b"0" + b"]" * 66,
        "oversized": b" " * (16 * 1024 * 1024 + 1),
        "empty": b"",
    }
    for name, contents in invalid_inputs.items():
        path = work / f"invalid-{name}.json"
        path.write_bytes(contents)
        yield scene_case(f"input-{name}", "evaluate", path, exit_code=1)
    yield scene_case("missing-input", "evaluate", "missing-draft.json", exit_code=1)
    yield scene_case("invalid-input-before-missing-request", "evaluate", work / "invalid-syntax.json",
                     "missing-request.json", exit_code=1)
    yield scene_case("missing-request", "query", request="missing-request.json", exit_code=1)
    yield scene_case("request-syntax", "evaluate", request=work / "invalid-syntax.json", exit_code=1)
    yield scene_case("missing-catalog", "evaluate", data="missing-catalog", exit_code=1)
    incomplete = work / "catalog-without-graph"
    incomplete.mkdir(exist_ok=True)
    (incomplete / "manifest.json").write_bytes((catalog / "manifest.json").read_bytes())
    yield scene_case("missing-graph", "evaluate", data=incomplete.name, exit_code=1)

    for name in ("zero", "one", "two", "three", "conflict", "legacy-migrated", "locked-covered"):
        yield scene_case(f"studio-fixture-{name}", "evaluate", studio / f"{name}.json")
    archive = read_json(studio / "replay-251-offline.json")
    for index, row in enumerate(archive["cases"], start=1):
        path = work / f"archived-draft-{index:02}.json"
        path.write_bytes(row["result"]["document"].encode("utf-8"))
        yield scene_case(path.stem, "evaluate", path)


def invoke(cli, argv, cwd):
    env = os.environ.copy()
    flags = 0
    if os.name == "nt":
        system = Path(os.environ["SystemRoot"])
        env["PATH"] = os.pathsep.join((str(system / "System32"), str(system)))
        for key, name in {"USERPROFILE": "home", "APPDATA": "roaming", "LOCALAPPDATA": "local",
                          "TEMP": "temp", "TMP": "temp"}.items():
            directory = cwd / name
            directory.mkdir(exist_ok=True)
            env[key] = str(directory)
        flags = subprocess.CREATE_NO_WINDOW
    return subprocess.run([cli, *argv], cwd=cwd, env=env, capture_output=True, timeout=30,
                          check=False, creationflags=flags)


def verify_sdk(cli, sdk, work):
    manifest = read_json(sdk / "manifest.json")
    if manifest["schemaVersion"] != "catgirl.graph-engine-sdk/1" or manifest["product"] != "CatgirlGraphEngine":
        raise ValueError("Unexpected Engine SDK manifest")
    sdk_id = manifest.pop("sdkId")
    encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if sdk_id != "sha256:" + hashlib.sha256(encoded).hexdigest():
        raise ValueError("SDK ID does not match the package manifest")
    for name, expected in manifest["files"].items():
        if sha256(sdk / name) != expected:
            raise ValueError(f"SDK file does not match the package manifest: {name}")

    result = invoke(cli, ["--identity"], work)
    if result.returncode != 0 or result.stderr:
        raise ValueError(f"Cannot inspect the loaded Engine (exit {result.returncode}): {result.stderr!r}")
    identity = json.loads(result.stdout)
    module = Path(identity["modulePath"]).resolve(strict=True)
    runtime = manifest["runtime"]
    if module != cli.with_name(Path(runtime).name) or module.is_relative_to(sdk):
        raise ValueError(f"The Engine was not loaded from the executable directory: {module}")
    if identity["version"] != manifest["version"] or identity["abiVersion"] != manifest["abiVersion"]:
        raise ValueError(f"Loaded Engine version does not match {sdk_id}: {identity}")
    runtime_sha256 = sha256(module)
    if runtime_sha256 != manifest["files"][runtime]:
        raise ValueError(f"Loaded Engine does not match the package: {module}")
    return {**identity, "moduleSha256": runtime_sha256, "sdkId": sdk_id}


def run(args):
    cli, catalog = args.cli.resolve(strict=True), args.catalog.resolve(strict=True)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    work = output / "work"
    work.mkdir(exist_ok=True)
    if args.explorer_fixtures and args.studio_fixtures:
        explorer = args.explorer_fixtures.resolve(strict=True)
        studio = args.studio_fixtures.resolve(strict=True)
    elif args.explorer_fixtures or args.studio_fixtures:
        raise ValueError("Provide both Explorer and Studio fixture directories to override the captured inputs")
    else:
        fixture_archive = Path(__file__).resolve().parent / "reference/scene25-2.5.2-inputs.zip"
        with ZipFile(fixture_archive) as archive:
            archive.extractall(work / "fixtures")
        explorer, studio = work / "fixtures/explorer", work / "fixtures/studio"

    manifest = read_json(catalog / "manifest.json")
    sources = {name: sha256(catalog / name) for name in ("manifest.json", "graph.json", "scene25.json")}
    if sources["graph.json"] != manifest["graphSha256"] or sources["scene25.json"] != manifest["files"]["scene25.json"]:
        raise ValueError("Runtime data does not match the catalog manifest")
    if read_json(studio / "core-checks.json")["catalogRef"] != manifest["catalogRef"]:
        raise ValueError("Studio fixtures do not match the runtime catalog")

    baseline = None
    if args.baseline:
        if args.baseline.resolve() == output / "report.json":
            raise ValueError("Use separate output directories for the reference and candidate")
        baseline = read_json(args.baseline)
        if baseline["status"] != "passed" or baseline["catalogFiles"] != sources:
            raise ValueError("Runtime data does not match a passing reference capture")

    report = {"status": "passed", "catalogRef": manifest["catalogRef"], "catalogFiles": sources,
              "statistics": manifest["statistics"], "executableSha256": sha256(cli), "cases": {}}
    if args.sdk:
        report["engine"] = verify_sdk(cli, args.sdk.resolve(strict=True), work)
    failures = []
    for case in cases(catalog, explorer, studio, work):
        result = invoke(cli, case.argv, work)
        observed = {"exitCode": result.returncode}
        for channel in ("stdout", "stderr"):
            stream = getattr(result, channel)
            (output / f"{case.name}.{channel}").write_bytes(stream)
            observed[channel + "Sha256"] = hashlib.sha256(stream).hexdigest()
        report["cases"][case.name] = observed

        if result.returncode != case.exit_code:
            failures.append(f"{case.name}: expected exit {case.exit_code}, got {result.returncode}")
        elif result.returncode == 0:
            if result.stderr or not result.stdout:
                failures.append(f"{case.name}: expected JSON on stdout and empty stderr")
            else:
                json.loads(result.stdout)
        elif result.stdout or not result.stderr.startswith(b"Scene25: "):
            failures.append(f"{case.name}: expected a Scene25 diagnostic on stderr and empty stdout")

        if baseline is not None:
            expected = baseline["cases"].get(case.name, {})
            for field, value in observed.items():
                if value != expected.get(field):
                    failures.append(f"{case.name}: {field} differs from baseline")

    if baseline is not None and report["cases"].keys() != baseline["cases"].keys():
        failures.append("The case list differs from the captured baseline")
    if failures:
        report.update(status="failed", failures=failures)
    write_json(output / "report.json", report)
    print(f"{len(report['cases'])} cases, {len(failures)} differences. Report: {output / 'report.json'}")
    for failure in failures:
        print(failure)
    return 1 if failures else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("cli", "catalog", "output"):
        parser.add_argument(f"--{option}", type=Path, required=True)
    parser.add_argument("--explorer-fixtures", type=Path, help="Override the captured Explorer fixture directory")
    parser.add_argument("--studio-fixtures", type=Path, help="Override the captured Studio fixture directory")
    parser.add_argument("--baseline", type=Path, help="Compare against the report from the reference CLI")
    parser.add_argument("--sdk", type=Path, help="Verify the installed DLL against the Windows SDK manifest")
    raise SystemExit(run(parser.parse_args()))
