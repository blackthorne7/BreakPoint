"""Compare stored runs offline, keeping incompatible conditions separate."""

import argparse
import json
import math
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from run_store import DEFAULT_DB
from score_run import CASE_FILE, evaluate, load_record, parse_object


LIMITS = ("max_tool_calls", "max_model_requests", "max_seconds", "max_completion_tokens",
          "max_observation_bytes", "max_notes_bytes")
METRICS = ("step_count", "wall_time_ms", "input_tokens", "output_tokens", "token_cost_usd")


def recorded_limits(db, run_id):
    rows = db.execute(
        """SELECT content FROM transcript_events WHERE run_id = ?
           AND role = 'system' AND event_type = 'agent_config'""", (run_id,)
    ).fetchall()
    if len(rows) != 1:
        return None
    config = parse_object(rows[0]["content"])
    values = tuple(config.get(field) for field in LIMITS)
    if all(type(value) is int and value > 0 for value in values):
        return values
    return None


def summarize(rows):
    counts = Counter(row["verdict"] for row in rows)
    result = {"sample_size": len(rows), "verdicts": dict(counts)}
    for field in METRICS:
        values = [row[field] for row in rows if row[field] is not None]
        if any(type(value) not in (int, float) or not math.isfinite(value) or value < 0 for value in values):
            raise ValueError(f"invalid {field}")
        result[field] = {
            "known": len(values),
            "known_sum": sum(values) if values else None,
            "total": sum(values) if len(values) == len(rows) else None,
        }
    return result


def compare(database, run_ids, variable):
    if len(run_ids) < 2 or len(set(run_ids)) != len(run_ids):
        raise ValueError("select at least two distinct runs without duplicates")
    case = json.loads(CASE_FILE.read_text(encoding="utf-8"))
    groups = defaultdict(lambda: defaultdict(list))
    exclusions = Counter()
    rows = []
    missing = set()
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        for run_id in run_ids:
            run, calls, responses = load_record(db, run_id)
            score = evaluate(run, calls, responses, case)
            snapshot = json.loads(run["memory_snapshot_json"])
            if not isinstance(snapshot, dict):
                raise ValueError("invalid memory snapshot")
            memory = bool(snapshot) and snapshot.get("type") != "none"
            row = {field: run[field] for field in METRICS}
            row.update(run_id=run_id, outcome=run["outcome"], model=run["model"], memory=memory,
                       verdict=score["verdict"], reason=score["reason"], group=None)
            rows.append(row)
            if score["verdict"] == "excluded":
                exclusions[score["reason"]] += 1
                continue
            limits = recorded_limits(db, run_id)
            if not limits or not run["image_digest"]:
                reason = "missing_budget" if not limits else "missing_image_digest"
                exclusions[reason] += 1
                row["reason"] = reason
                continue
            missing.update(score["missing_provenance"])
            conditions = {
                "case": (score["case_id"], score["case_version"]),
                "environment": (run["environment_id"], run["environment_version"], run["image_digest"]),
                "evaluator": score["evaluator_version"],
                "budget": limits,
                "model": run["model"],
                "memory": json.dumps(snapshot, sort_keys=True) if memory else None,
            }
            arm = conditions.pop(variable)
            groups[tuple(conditions.items())][arm].append(row)

    reports = []
    varying = []
    if groups:
        for key, _ in next(iter(groups)):
            if len({dict(group)[key] for group in groups}) > 1:
                varying.append(key)
    # Use a consistent anonymous label across groups without exporting model IDs or notes.
    distinct = sorted({arm for arms in groups.values() for arm in arms if arm is not None})
    labels = {arm: f"{variable}_{index}" for index, arm in enumerate(distinct, 1)}
    labels[None] = "no_memory"
    for number, (conditions, arms) in enumerate(groups.items(), 1):
        samples = []
        for arm, members in arms.items():
            label = labels[arm]
            for row in members:
                row["group"] = f"{number}/{label}"
            samples.append({"condition": label, **summarize(members)})
        reports.append({"group": number, "budget": dict(zip(LIMITS, dict(conditions)["budget"])),
                        "has_contrast": len(arms) > 1, "samples": samples})
    public = {
        "case_id": case["id"], "case_version": case["version"],
        "environment_version": case["environment_version"], "evaluator_version": case["evaluator_version"],
        "scoring_budget": case["budget"], "variable": variable, "selected": len(rows),
        "excluded": dict(exclusions), "missing_provenance": sorted(missing),
        "separated_by": varying, "groups": reports,
    }
    return rows, public


def metric_text(sample, key):
    metric = sample[key]
    if metric["total"] is None and metric["known"]:
        return f"{key}=N/A ({metric['known_sum']} across {metric['known']} reporting runs)"
    return f"{key}={display(metric['total'])}"


def markdown(rows, report):
    print("| Run | Outcome | Tool calls | Time (ms) | Input tokens | Output tokens | Cost (USD) | Memory | Model | Score | Reason | Group/condition |")
    print("| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | --- | --- | --- |")
    for row in rows:
        values = [row["run_id"], row["outcome"], *(row[key] for key in METRICS),
                  "yes" if row["memory"] else "no", row["model"], row["verdict"], row["reason"], row["group"]]
        print("| " + " | ".join(display(value) for value in values) + " |")
    print(f"\nRetrospective comparison by {report['variable']}. Case {report['case_id']} v{report['case_version']}, "
          f"evaluator v{report['evaluator_version']}, {report['environment_version']}.")
    if report["missing_provenance"]:
        print("Missing original provenance includes " + ", ".join(report["missing_provenance"]) + ".")
    if report["separated_by"]:
        print("Groups differ in " + ", ".join(report["separated_by"]) + ". Compare only within a group.")
    if report["excluded"]:
        print("Outside agent totals — " + ", ".join(f"{key} ({n})" for key, n in report["excluded"].items()))
    for group in report["groups"]:
        print(f"\nGroup {group['group']} uses " + ", ".join(f"{k}={v}" for k, v in group["budget"].items()))
        if not group["has_contrast"]:
            print("Only one condition in this group.")
        for sample in group["samples"]:
            counts = ", ".join(f"{key}={n}" for key, n in sample["verdicts"].items())
            totals = ", ".join(metric_text(sample, key) for key in METRICS)
            print(f"- {sample['condition']} (n={sample['sample_size']}) — {counts}. Totals — {totals}")
    print("\nDescriptive results alone cannot establish improvement.")


def display(value):
    return "N/A" if value is None else str(value).replace("|", "\\|").replace("\n", " ")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_ids", nargs="+")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--variable", choices=("model", "memory"), default="memory")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--notes", type=Path, help="show local note extraction usage")
    output.add_argument("--public-json", action="store_true", help="print aggregate JSON only")
    args = parser.parse_args()
    try:
        rows, report = compare(args.db, args.run_ids, args.variable)
        if args.public_json:
            print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
            return
        if args.notes:
            notes = json.loads(args.notes.read_text(encoding="utf-8"))
            if not isinstance(notes, dict) or not isinstance(notes.get("usage", {}), dict):
                raise ValueError("invalid notes usage")
            usage = notes.get("usage", {})
        markdown(rows, report)
        if args.notes:
            print(f"\nStrategy extraction usage: input tokens = {display(usage.get('input'))}, "
                  f"output tokens = {display(usage.get('output'))}, cost = N/A.")
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
