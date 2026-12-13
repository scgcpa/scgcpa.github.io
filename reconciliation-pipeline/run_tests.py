"""Run the full pipeline on several randomly generated months and record the results.

Each run regenerates the data with a new seed, reconciles it, and scores it against
that month's answer key. Ends by restoring the default month so data/ and output/
match what the website shows.

Run:  python run_tests.py      (writes output/test_runs.json)
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEEDS = range(1, 11)


def run(*args: str) -> str:
    """Run one script in this folder and return its output."""
    return subprocess.run([sys.executable, *args], cwd=HERE, capture_output=True, text=True, check=True).stdout


def main() -> None:
    """Reconcile and score every seed, then restore the default month."""
    runs = []
    for s in SEEDS:
        run("generate_data.py", str(s))
        run("reconcile.py")
        run("score.py")
        score = json.loads((HERE / "output" / "score.json").read_text(encoding="utf-8"))
        summary = json.loads((HERE / "output" / "summary.json").read_text(encoding="utf-8"))
        runs.append({"seed": s, "lines": score["lines"], "correct": score["correct"], "difference_cents": summary["difference_cents"]})
        print(f"seed {s:>2}: {score['correct']}/{score['lines']} lines correct, difference {summary['difference_cents'] / 100:,.2f}")
    run("generate_data.py")
    run("reconcile.py")
    run("score.py")
    result = {"months": len(runs), "lines": sum(r["lines"] for r in runs), "correct": sum(r["correct"] for r in runs),
              "all_reconciled": all(r["difference_cents"] == 0 for r in runs), "runs": runs}
    (HERE / "output" / "test_runs.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"\n{result['correct']} of {result['lines']} lines correct across {result['months']} months; "
          f"all reconciled to zero: {result['all_reconciled']}")


if __name__ == "__main__":
    main()
