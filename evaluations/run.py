"""Run known-answer cases and retain measured per-case latency and assertion failures."""

import json
from pathlib import Path

import pytest


class Report:
    def __init__(self):
        self.cases = []

    def pytest_runtest_logreport(self, report):
        if report.when == "call" or report.failed:
            self.cases.append(
                {
                    "case": report.nodeid,
                    "passed": report.passed,
                    "latency_ms": round(report.duration * 1000, 3),
                    "failure": str(report.longrepr) if report.failed else None,
                }
            )


if __name__ == "__main__":
    report = Report()
    result = pytest.main(["evaluations/test_analytical_cases.py", "-q"], plugins=[report])
    summary = {
        "cases": len(report.cases),
        "passed": sum(c["passed"] for c in report.cases),
        "failed": sum(not c["passed"] for c in report.cases),
        "results": report.cases,
        "scope": "Deterministic numerical correctness. Case wall times include assertions; not LLM evaluation or production benchmarks.",
    }
    Path("evaluations/results.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, indent=2))
    raise SystemExit(result)
