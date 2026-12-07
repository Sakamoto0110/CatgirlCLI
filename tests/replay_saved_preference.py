"""Replay a saved and reopened preference revision against native ABI results."""

import argparse
from pathlib import Path

from check_parity import read_json, sha256, verify_sdk, write_json
from replay_weighted import Replay, require


def verify_result(name, actual, expected):
    different = sorted(key for key in actual.keys() | expected.keys()
                       if key not in actual or key not in expected or actual[key] != expected[key])
    require(not different, f"{name}: fields differ from the native oracle: {', '.join(different)}")


def run(args):
    cli, catalog, sdk, fixture_file, saved_file, reopened_file = (
        path.resolve(strict=True) for path in (args.cli, args.catalog, args.sdk, args.fixture, args.saved, args.reopened)
    )
    manifest = read_json(catalog / "manifest.json")
    source_files = {"fixture": fixture_file, "saved": saved_file, "reopened": reopened_file,
                    "catalogManifest": catalog / "manifest.json", "catalogGraph": catalog / "graph.json",
                    "catalogRules": catalog / "scene25.json"}
    digests = {name: sha256(path) for name, path in source_files.items()}
    require(digests["catalogGraph"] == manifest["graphSha256"]
            and digests["catalogRules"] == manifest["files"]["scene25.json"], "Catalog files do not match their manifest")

    fixture = read_json(fixture_file)
    draft = fixture["draft"]
    require(draft["catalogRef"] == manifest["catalogRef"], "The fixture draft uses a different catalog revision")
    sampling = fixture["sampling"]
    require(set(sampling) == {"temperature", "seeds"}, "Fixture sampling must specify temperature and seeds")
    documents = {"saved": read_json(saved_file), "reopened": read_json(reopened_file)}
    saved = documents["saved"]
    require(saved == documents["reopened"], "Reopening changed the saved preference document")
    require(saved["schemaVersion"] == "catgirl.scene-preferences/1"
            and saved["catalogRef"] == manifest["catalogRef"], "The preferences use a different schema or catalog")

    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    replay = Replay(cli, catalog, output)
    engine = verify_sdk(cli, sdk, replay.work)
    require(engine["abiVersion"] == 1, "Saved preference replay requires ABI 1")
    revision = saved["revision"]
    common = {"alternatives": fixture["alternatives"], "preferenceRevision": revision}
    for state, preferences in documents.items():
        options = dict(common, preferences=preferences)
        cases = (("rank", replay.rank, options), ("sample", replay.sample, dict(options, **sampling)))
        for kind, execute, request in cases:
            name = f"{state}-{kind}"
            actual = execute(name, draft, request)
            verify_result(name, actual, fixture["expected"][kind])
            if state == "reopened":
                require(replay.cases[name]["sha256"] == replay.cases[f"saved-{kind}"]["sha256"],
                        f"{name}: saved and reopened CLI output bytes differ")

    stale = "replay-stale" if revision != "replay-stale" else "replay-stale-2"
    replay.rank("reject-stale-revision", draft, dict(common, preferences=saved, preferenceRevision=stale),
                "Preference revision mismatch")
    reference = manifest["catalogRef"]
    foreign = reference[:-1] + ("1" if reference[-1] == "0" else "0")
    replay.sample("reject-stale-catalog", draft, dict(common, **sampling, preferences=dict(saved, catalogRef=foreign)),
                  "loaded catalog revision")
    require(digests == {name: sha256(path) for name, path in source_files.items()}, "A replay source file changed")

    report = {"status": "passed", "engine": engine, "executableSha256": sha256(cli),
              "catalogRef": draft["catalogRef"], "preferenceRevision": revision, "inputsSha256": digests,
              "cases": replay.cases}
    write_json(output / "report.json", report)
    print(f"{len(replay.cases)} saved preference replay checks passed. Report: {output / 'report.json'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cli", "catalog", "sdk", "fixture", "saved", "reopened", "output"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
