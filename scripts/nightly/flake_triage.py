import argparse
import json
import time
from pathlib import Path


def read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def read_marker(directory, name):
    if directory is None:
        return None
    text = read_text(Path(directory) / name).strip()
    if not text:
        return None
    try:
        return float(text.split()[0])
    except ValueError:
        return None


def first_marker(directory, names):
    for name in names:
        value = read_marker(directory, name)
        if value is not None:
            return value
    return None


def elapsed_seconds(start, end):
    if start is None or end is None or end < start:
        return 0.0
    return round(end - start, 3)


def load_timings(directory, report_started_at, report_finished_at):
    report_marker = read_marker(directory, "report-start")
    boundary = report_marker if report_marker is not None else report_started_at
    job_start = read_marker(directory, "job-start")
    suite_start = read_marker(directory, "suite-start")
    suite_end = first_marker(directory, ("collect-start", "watchlist-start", "report-start"))
    if suite_start is not None and suite_end is None:
        suite_end = boundary
    collect_start = read_marker(directory, "collect-start")
    collect_end = first_marker(directory, ("rerun-start", "watchlist-start", "report-start"))
    if collect_start is not None and collect_end is None:
        collect_end = boundary
    rerun_start = read_marker(directory, "rerun-start")
    rerun_end = first_marker(directory, ("watchlist-start", "report-start"))
    if rerun_start is not None and rerun_end is None:
        rerun_end = boundary
    watchlist_start = read_marker(directory, "watchlist-start")
    watchlist_end = read_marker(directory, "watchlist-end")
    if watchlist_start is not None and watchlist_end is None:
        watchlist_end = boundary
    reporting_start = report_marker if report_marker is not None else report_started_at
    timings = {
        "setupSeconds": elapsed_seconds(job_start, suite_start),
        "suiteSeconds": elapsed_seconds(suite_start, suite_end),
        "collectSeconds": elapsed_seconds(collect_start, collect_end),
        "rerunSeconds": elapsed_seconds(rerun_start, rerun_end),
        "watchlistSeconds": elapsed_seconds(watchlist_start, watchlist_end),
        "reportingSeconds": elapsed_seconds(reporting_start, report_finished_at),
    }
    if job_start is not None:
        timings["totalSeconds"] = elapsed_seconds(job_start, report_finished_at)
    else:
        timings["totalSeconds"] = round(sum(timings.values()), 3)
    return timings


def classify(suite_outcome, rerun_outcome):
    if suite_outcome == "success":
        return "pass", "not-needed"
    if suite_outcome == "failure":
        if rerun_outcome == "success":
            return "flaky", "pass"
        return "fail", rerun_outcome or "unknown"
    if suite_outcome in {"timed_out", "cancelled"}:
        return "fail", "not-needed"
    return "skipped", "not-needed"


def read_failed_tests(path):
    if path is None:
        return []
    text = read_text(path)
    return [line for line in text.splitlines() if line]


def format_watchlist(path, outcome):
    if path is not None and Path(path).is_file():
        lines = [line.strip() for line in read_text(path).splitlines() if line.strip()]
        if lines == ["absent"]:
            return "absent"
        if lines:
            value = " ".join(lines)
            if outcome not in {"success", ""} and len(lines) < 3:
                value = value + " incomplete"
            return value
        if outcome == "success":
            return "absent"
    if outcome == "skipped":
        return "not-run"
    if outcome not in {"success", ""}:
        return "incomplete"
    return "unknown"


def build_report(*, sha, run_id, suite_outcome, rerun_outcome, watchlist, failed_tests, timings):
    classification, rerun = classify(suite_outcome, rerun_outcome)
    return {
        "sha": sha,
        "runId": run_id,
        "classification": classification,
        "rerun": rerun,
        "watchlist": watchlist,
        "failedTests": list(failed_tests),
        "suiteOutcome": suite_outcome,
        "timings": timings,
    }


def format_summary(report):
    timings = report["timings"]
    lines = [
        "## Python flake triage",
        "",
        f"- Classification: **{report['classification']}**",
        f"- Rerun of failed subset: {report['rerun']}",
        f"- Watchlist (3 runs): {report['watchlist']}",
        (
            "- Phase timings (seconds): "
            f"setup={timings['setupSeconds']:.2f}, "
            f"suite={timings['suiteSeconds']:.2f}, "
            f"collect={timings['collectSeconds']:.2f}, "
            f"rerun={timings['rerunSeconds']:.2f}, "
            f"watchlist={timings['watchlistSeconds']:.2f}, "
            f"reporting={timings['reportingSeconds']:.2f}, "
            f"total={timings['totalSeconds']:.2f}"
        ),
    ]
    if report["failedTests"]:
        lines.extend(["- Failed tests:", "", "```", *report["failedTests"], "```"])
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite-outcome", default="")
    parser.add_argument("--rerun-outcome", default="")
    parser.add_argument("--watchlist-outcome", default="")
    parser.add_argument("--failed-tests", type=Path)
    parser.add_argument("--watchlist-results", type=Path)
    parser.add_argument("--timings-dir", type=Path)
    parser.add_argument("--sha", default="")
    parser.add_argument("--run-id", default="0")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--github-output", type=Path)
    args = parser.parse_args(argv)
    report_started_at = time.time()
    suite_outcome = args.suite_outcome
    if suite_outcome == "failure" and args.timings_dir is not None:
        if read_text(args.timings_dir / "suite-exit").strip() in {"124", "137"}:
            suite_outcome = "timed_out"
    try:
        run_id = int(args.run_id)
    except ValueError:
        run_id = 0
    failed_tests = read_failed_tests(args.failed_tests)
    watchlist = format_watchlist(args.watchlist_results, args.watchlist_outcome)
    timings = load_timings(args.timings_dir, report_started_at, time.time())
    report = build_report(
        sha=args.sha,
        run_id=run_id,
        suite_outcome=suite_outcome,
        rerun_outcome=args.rerun_outcome,
        watchlist=watchlist,
        failed_tests=failed_tests,
        timings=timings,
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.summary is not None:
        with args.summary.open("a", encoding="utf-8") as output:
            output.write(format_summary(report))
    if args.github_output is not None:
        with args.github_output.open("a", encoding="utf-8") as output:
            output.write(f"classification={report['classification']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
