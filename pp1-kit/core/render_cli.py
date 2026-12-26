"""Turn a results file into the workbook, and optionally the HTML preview.

    python -m core.render_cli --results results.json --out out.xlsx [--html out.html] [--previous prev_results.json] [--config cfg.json]

Prints the summary as JSON. Exit 0 when written, 1 when the input is not a valid results table or a file cannot be written.
"""
import argparse
import json
import sys
from pathlib import Path

from contracts.validate import validate_table
from core.preview_html import write_preview
from core.workbook import write_workbook


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m core.render_cli", description="Write the workbook from a results file.")
    p.add_argument("--results", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--html")
    p.add_argument("--previous", help="results file of the run before, to show what changed")
    p.add_argument("--config")
    a = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    try:
        results = _load(a.results)
        previous = _load(a.previous) if a.previous else None
        config = _load(a.config) if a.config else {}
        for name, rows in ((a.results, results), (a.previous, previous)):
            problems = validate_table("results", rows) if rows is not None else []
            if problems:
                print(f"{name} is not a valid results table:", *problems, sep="\n  ", file=sys.stderr)
                return 1
        summary = write_workbook(results, a.out, config, previous)
        if a.html:
            write_preview(results, a.html, config, previous)
    except PermissionError as e:
        print(f"Cannot write {e.filename2 or e.filename}. Is it open in Excel? Close it and run again.", file=sys.stderr)
        return 1
    except (OSError, ValueError) as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
