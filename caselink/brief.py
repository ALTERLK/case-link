"""Export the read-only capacity explorer with no external services or scripts."""

from argparse import ArgumentParser
import json
from pathlib import Path

from .config import OUTPUT, WORK


def render() -> str:
    template = Path(__file__).with_name("brief.html").read_text(encoding="utf-8")
    report = json.loads((OUTPUT / "benchmark.json").read_text(encoding="utf-8"))
    data = {"all": report["holdout"], **report["by_community"]}
    # Keep the export self-contained and never carry individual rows or titles.
    payload = json.dumps(
        data, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    )
    return template.replace("__RESULTS__", payload.replace("<", r"\u003c"))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path, default=WORK / "brief.html")
    path = parser.parse_args().output
    if path.suffix.lower() != ".html":
        parser.error("Choose an HTML output file")
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(render(), encoding="utf-8", newline="\n")
    print(path)


if __name__ == "__main__":
    main()
