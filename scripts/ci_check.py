"""Run offline repository checks, or probe a running local demo with GET only."""

import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def checks():
    def run(*args):
        subprocess.run([sys.executable, "-m", *args], cwd=ROOT, check=True)

    run("ruff", "check", "--no-cache", ".")
    run("ruff", "format", "--no-cache", "--check", ".")
    # Never use an existing directory as pytest's --basetemp.
    work = ROOT / ".work"
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ci-", dir=work) as directory:
        run(
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--basetemp",
            str(Path(directory) / "test-data"),
        )


def smoke(port):
    import httpx

    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=10
    ) as client:
        for path in ("/", "/study", "/v1/sample", "/v1/metrics"):
            response = client.get(path).raise_for_status()
            if path.startswith("/v1/"):
                if not isinstance(response.json(), dict):
                    raise RuntimeError(f"Expected an object at {path}")
            elif "text/html" not in response.headers.get("content-type", ""):
                raise RuntimeError(f"Expected HTML at {path}")
            print("GET", path, response.status_code)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--smoke", action="store_true", help="Probe a running local workbench"
    )
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.smoke:
        smoke(args.port)
    else:
        checks()


if __name__ == "__main__":
    main()
