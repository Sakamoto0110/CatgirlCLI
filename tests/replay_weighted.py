"""Replay the NativePilot evidence through the standalone weighted CLI."""

import argparse
from collections import Counter
from copy import deepcopy
import json
import math
from pathlib import Path

from check_parity import invoke, read_json, sha256, verify_sdk, write_json


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Replay:
    def __init__(self, cli, catalog, output):
        self.cli = cli
        self.catalog = catalog
        self.output = output
        self.work = output / "inputs"
        self.work.mkdir(parents=True)
        self.cases = {}

    def run(self, name, command, draft, request, error=None):
        draft_file = self.work / f"{name}-draft.json"
        write_json(draft_file, draft)
        args = [self.catalog, command, draft_file]
        if request is not None:
            request_file = self.work / f"{name}-request.json"
            write_json(request_file, request)
            args.append(request_file)
        result = invoke(self.cli, args, self.work)
        if error is not None:
            file = self.output / f"{name}.stderr"
            file.write_bytes(result.stderr)
            require(result.returncode == 1 and not result.stdout and result.stderr.startswith(b"Scene25: ")
                    and error.encode() in result.stderr, f"{name}: unexpected rejection {result.stderr!r}")
            observed = None
        else:
            file = self.output / f"{name}.json"
            file.write_bytes(result.stdout)
            require(result.returncode == 0 and not result.stderr, f"{name}: {result.stderr!r}")
            observed = json.loads(result.stdout)
            require(observed["schemaVersion"] == "catgirl.scene-weighted-selection/1"
                    and observed["catalogRef"] == draft["catalogRef"]
                    and observed["preferenceRevision"] == request.get("preferenceRevision"),
                    f"{name}: unexpected result identity")
        self.cases[name] = {"exitCode": result.returncode, "output": file.name, "sha256": sha256(file)}
        return observed

    def rank(self, name, draft, request, error=None):
        return self.run(name, "weighted-rank", draft, request, error)

    def sample(self, name, draft, request, error=None):
        return self.run(name, "weighted-sample", draft, request, error)


def alternatives(result):
    return [{key: row[key] for key in ("id", "assignments")} for row in result["candidates"]]


def rows(result):
    return {row["id"]: row for row in result["candidates"]}


def mode_request(request, mode, seeds):
    return dict(request, temperature=mode, seeds=seeds)


def rank_and_sample(replay, pilot, draft, request):
    rank = replay.rank("rank", draft, request)
    choices = rows(rank)
    expected = rows(pilot["exhaustiveOracle"])
    require(rank["status"] == "SAT" and rank["complete"] and rank["ranking"] == ["portrait", "landscape"]
            and rank["best"] == "portrait", "Unexpected mirror selfie ranking")
    for alternative in request["alternatives"]:
        name = alternative["id"]
        row = choices[name]
        require(row["assignments"] == alternative["assignments"] and row["status"] == "eligible"
                and row["breakdown"] == expected[f"{name}.plain.full"]["breakdown"],
                f"{name}: native explanation changed")

    first, last = pilot["seedRange"]
    seeds = list(range(first, last + 1))
    neutral = {"alternatives": request["alternatives"]}
    summary = {}
    for mode, expected_mode in pilot["calibration"].items():
        result = replay.sample(f"sample-{mode}", draft, mode_request(request, mode, seeds))
        draws = result["sampling"]["draws"]
        counts = Counter(row["id"] for row in draws)
        require([row["seed"] for row in draws] == seeds and counts == {
            "portrait": expected_mode["portraitDraws"], "landscape": expected_mode["landscapeDraws"]},
            f"{mode}: native seed replay changed")
        require(result["sampling"]["mode"] == mode and result["ranking"] == rank["ranking"]
                and result["status"] == rank["status"] and result["best"] == rank["best"],
                f"{mode}: sampling changed the eligible ranking")
        for row in result["candidates"]:
            require({k: v for k, v in row.items() if k != "probability"} == choices[row["id"]],
                    f"{mode}: sampling changed the candidate explanation")
        portrait_probability = rows(result)["portrait"]["probability"]
        require(math.isclose(portrait_probability, expected_mode["expectedPortraitShare"], abs_tol=1e-12),
                f"{mode}: native probability changed")

        fixed_seeds = [row["seed"] for row in expected_mode["replay"]]
        fixed = mode_request(request, mode, fixed_seeds)
        sample = replay.sample(f"replay-{mode}", draft, fixed)
        require(sample["sampling"]["draws"] == expected_mode["replay"], f"{mode}: fixed draws changed")
        reordered = dict(fixed, alternatives=request["alternatives"][::-1],
                         preferences=dict(request["preferences"], edges=request["preferences"]["edges"][::-1]))
        require(replay.sample(f"reordered-{mode}", draft, reordered) == sample, f"{mode}: replay is order-dependent")
        baseline = replay.sample(f"neutral-{mode}", draft, mode_request(neutral, mode, fixed_seeds))
        require(baseline["ranking"] == ["landscape", "portrait"]
                and all(row["probability"] == .5 and row["breakdown"]["score"] == 0
                        and not row["breakdown"]["contributions"] for row in baseline["candidates"]),
                f"{mode}: neutral candidates differ")
        if mode == "chaos":
            flipped = deepcopy(fixed)
            for edge in flipped["preferences"]["edges"]:
                edge["weight"] *= -1
            changed = replay.sample("chaos-reversed-weights", draft, flipped)
            require(changed["ranking"] != sample["ranking"] and changed["sampling"] == sample["sampling"],
                    "Chaos draws depend on weights")
        summary[mode] = {"counts": dict(counts), "portraitProbability": portrait_probability,
                         "fixedDraws": sample["sampling"]["draws"]}
    return summary


def verify_controls(replay, pilot, draft, request):
    oracle = pilot["exhaustiveOracle"]
    require(replay.rank("exhaustive", draft, dict(request, alternatives=alternatives(oracle))) == oracle,
            "Exhaustive ranking, conflicts or explanations differ from the native oracle")

    for fmt in ("portrait", "landscape"):
        name = f"locked-{fmt}"
        expected = pilot["controls"][name]
        locked = deepcopy(draft)
        locked["scene"]["attributes"]["format"] = rows(expected)[fmt]["assignments"][0]["value"]
        locked["scene"]["locks"] = ["format" if fmt == "portrait" else "attributes.format"]
        for mode, mode_evidence in pilot["calibration"].items():
            seeds = [row["seed"] for row in mode_evidence["replay"]]
            result = replay.sample(f"{name}-{mode}", locked, mode_request(request, mode, seeds))
            blocked = next(row for row in result["candidates"] if row["id"] != fmt)
            require(result["ranking"] == [fmt] and [row["id"] for row in result["sampling"]["draws"]] == [fmt] * len(seeds)
                    and any(reason["code"] == "locked-choice" for reason in blocked["reasons"]),
                    f"{name}: lock not honored in {mode}")
            if mode == expected["sampling"]["mode"]:
                require(result == expected, f"{name}: native lock explanation changed")

    occupied = deepcopy(draft)
    occupied["characters"]["a"]["pose"]["prefabId"] = "brucos"
    unknown = deepcopy(draft)
    unknown["characters"]["a"]["attributes"]["gaze"] = "unresolved-value"
    for name, control_draft in (("occupiedHands", occupied), ("allBlocked", occupied), ("unknown", unknown)):
        expected = pilot["controls"][name]
        mode = expected["sampling"]["mode"]
        seeds = [row["seed"] for row in pilot["calibration"][mode]["replay"]]
        options = mode_request(dict(request, alternatives=alternatives(expected)), mode, seeds)
        require(replay.sample(name, control_draft, options) == expected, f"{name}: native result changed")


def verify_rejections(replay, pilot, draft, request):
    foreign = "sha256:" + "0" * 64
    first_alt = request["alternatives"][0]
    first_edge = request["preferences"]["edges"][0]
    read_choice = next(edge["to"] for edge in request["preferences"]["edges"] if edge["scope"] == "actor")
    cases = [
        ("schema", "preference schema", lambda d, q: q["preferences"].update(schemaVersion="catgirl.scene-preferences/2")),
        ("draft-schema", "scene draft version", lambda d, q: d.update(schemaVersion="catgirl.scene-draft/2")),
        ("revision", "Preference revision mismatch", lambda d, q: q.update(preferenceRevision="different")),
        ("missing-revision", "preferenceRevision", lambda d, q: q.pop("preferenceRevision")),
        ("preference-catalog", "loaded catalog revision", lambda d, q: q["preferences"].update(catalogRef=foreign)),
        ("draft-catalog", "loaded catalog revision", lambda d, q: d.update(catalogRef=foreign)),
        ("unknown-choice", "outside the weighted choice domain", lambda d, q: q["preferences"]["edges"][0].update(to="no-such-id")),
        ("wrong-axis", "belongs to another axis", lambda d, q: q["alternatives"][0]["assignments"][0].update(value=read_choice)),
        ("wrong-owner", "outside the axis scope", lambda d, q: q["alternatives"][0]["assignments"][0].update(owner="a")),
        ("weight", "[-1, 1]", lambda d, q: q["preferences"]["edges"][0].update(weight=1.01)),
        ("direction", "endpoint direction", lambda d, q: q["preferences"]["edges"][0].update(
            {"from": first_edge["to"], "to": first_edge["from"]})),
        ("scope", "scope or endpoint direction", lambda d, q: q["preferences"]["edges"][0].update(scope="actor")),
        ("duplicate-edge", "Duplicate scoped preference edge", lambda d, q: q["preferences"]["edges"].append(first_edge)),
        ("duplicate-alternative", "Duplicate canonical alternative", lambda d, q: q["alternatives"].append(dict(first_alt, id="alias"))),
        ("duplicate-slot", "Duplicate assignment slot", lambda d, q: q["alternatives"][0]["assignments"].extend(first_alt["assignments"])),
        ("different-slots", "same assignment slots", lambda d, q: q["alternatives"][0].update(assignments=[])),
        ("provided-score", "Unknown weighted selection member", lambda d, q: q["alternatives"][0].update(score=1.0)),
    ]
    for name, error, change in cases:
        invalid_draft, invalid_request = deepcopy(draft), deepcopy(request)
        change(invalid_draft, invalid_request)
        replay.rank(f"reject-{name}", invalid_draft, invalid_request, error)

    replay.sample("reject-negative-seed", draft, dict(request, seeds=[-1]), "unsigned 64-bit integer")
    replay.sample("reject-invalid-temperature", draft, dict(request, temperature="cold"), "sampling temperature")
    require(all(f"reject-{name}" in replay.cases for name in pilot["rejectedInputs"]), "Missing pilot rejection cases")

    for command in (replay.rank, replay.sample):
        command(f"reject-missing-request-{command.__name__}", draft, None, "requires a request JSON file")
    replay.rank("reject-too-many-alternatives", draft, dict(request, alternatives=[first_alt] * 65), "1 to 64 alternatives")
    too_many_slots = dict(first_alt, assignments=first_alt["assignments"] * 17)
    replay.rank("reject-too-many-assignments", draft, dict(request, alternatives=[too_many_slots]), "Assignment limit")
    many_reviews = dict(request["preferences"], edges=[first_edge] * 1025)
    replay.rank("reject-too-many-reviews", draft, dict(request, preferences=many_reviews), "Preference edge limit")
    many_actors = deepcopy(draft)
    many_actors["activeCharacterIds"] += [f"actor-{number}" for number in range(8)]
    replay.rank("reject-too-many-actors", many_actors, request, "at most eight active actors")
    replay.sample("reject-too-many-seeds", draft, dict(request, seeds=list(range(50001))), "1 to 50000 seeds")
    replay.sample("reject-overflow-seed", draft, dict(request, seeds=[2**64]), "unsigned 64-bit integer")
    limit = replay.sample("sample-seed-limit", draft, dict(request, seeds=list(range(50000))))
    require(len(limit["sampling"]["draws"]) == 50000 and limit["sampling"]["draws"][-1]["seed"] == 49999,
            "Sampling did not retain the complete 50,000-seed boundary")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("cli", "catalog", "sdk", "pilot", "output"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    args = parser.parse_args()
    cli, catalog, sdk, pilot_file = (p.resolve(strict=True) for p in (args.cli, args.catalog, args.sdk, args.pilot))
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    replay = Replay(cli, catalog, output)
    manifest = read_json(catalog / "manifest.json")
    pilot = read_json(pilot_file)
    catalog_files = {name: sha256(catalog / name) for name in ("manifest.json", "graph.json", "scene25.json")}
    require(manifest["catalogRef"] == pilot["catalogRef"] and manifest["graphSha256"] == catalog_files["graph.json"]
            and manifest["files"]["scene25.json"] == catalog_files["scene25.json"], "Native pilot catalog differs")
    identity = verify_sdk(cli, sdk, replay.work)
    draft, request = (pilot["fixture"][key] for key in ("draft", "request"))
    sampling = rank_and_sample(replay, pilot, draft, request)
    verify_controls(replay, pilot, draft, request)
    verify_rejections(replay, pilot, draft, request)
    report = {"status": "passed", "engine": identity, "executableSha256": sha256(cli),
              "catalogRef": pilot["catalogRef"], "catalogFiles": catalog_files, "pilotSha256": sha256(pilot_file),
              "seedRange": pilot["seedRange"], "sampling": sampling, "cases": replay.cases}
    write_json(output / "report.json", report)
    print(f"{len(replay.cases)} weighted CLI cases passed. Report: {output / 'report.json'}")


if __name__ == "__main__":
    main()
