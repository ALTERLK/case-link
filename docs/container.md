# CPU workbench and checks

Use the [single-user workbench](operations.md) on a private workstation. The image runs as UID 10001. It includes the source, fitted policies and aggregate reports. Model downloads, public corpora, imported issues, ballots, credentials and SQLite files stay outside the build context.

## Run the WordPress demo

Use Docker Engine with Linux containers. The base manifest pins Python 3.12 on Debian Bookworm. The Dockerfile selects a hash-pinned CPU wheel from the [official PyTorch index](https://download.pytorch.org/whl/cpu/torch/) for Linux x86-64 or ARM64. Direct application dependencies are pinned in the requirements files. Transitive package resolution can still vary between builds.

The first two commands build the runtime and create a named volume. The third fetches the pinned WordPress sample and encoder into the volume. This downloads about 160 MB in addition to the image and checks the files against the repository manifest.

```sh
docker build --target runtime -t case-link .
docker volume create case-link-demo
docker run --rm --read-only --tmpfs /tmp:mode=1777 -v case-link-demo:/app/.work case-link python -m caselink.fetch demo
docker run --rm --name case-link-local --read-only --tmpfs /tmp:mode=1777 -v case-link-demo:/app/.work -p 127.0.0.1:8765:8765 case-link
```

Keep the last process running. The first index build can take a few minutes on CPU. The health check polls the local metrics endpoint. When ready, use a second terminal for a GET-only probe.

```sh
docker exec case-link-local python scripts/ci_check.py --smoke
```

Expect HTTP 200 for the workbench, capacity explorer, sample and metrics. Open [the local workbench](http://127.0.0.1:8765/), select **Load examples**, then **Build queue**. The probe leaves review state untouched. Interactive queue creation and voting write to the volume. No operation in this demo changes GitHub.

Stop the process with Ctrl+C. Reuse the last run command to start it again with the same model cache and decisions. Each collection needs its own database. A fresh named volume inherits the image directory owner according to [Docker volume initialization](https://docs.docker.com/engine/storage/volumes/). For an existing mount, make sure UID 10001 can write to it. Use a dedicated volume for each approved dataset.

The native server listens on 127.0.0.1. The image passes `--container` so Docker can forward requests to its internal port. Keep the explicit [loopback publication](https://docs.docker.com/engine/network/port-publishing/) shown above. Run on a trusted host with trusted container peers. The workbench has no multi-user authentication. Never use the container switch for a native launch or publish the port to all host interfaces.

## Run the same checks as CI

The [workflow](../.github/workflows/check.yml) runs on pull requests, pushes to main and manual dispatch. Checkout uses read-only contents permission and does not retain credentials. Image builds need package and registry access. Tests run in an isolated container without a network route to GitHub or a model provider. They include local HTTP integration checks and use fixtures and checked-in aggregates. They do not rerun the model benchmarks.

```sh
docker build --target checks -t case-link-checks .
docker run --rm --network none --read-only --tmpfs /tmp:mode=1777 --tmpfs /app/.work:uid=10001,gid=10001 case-link-checks
```

If Docker is unavailable or the repository cannot run GitHub Actions, run the same lint, format and test runner from a fresh Python 3.12 environment. It uses a unique temporary directory under `.work` for each test run.

```sh
python -m pip install -r requirements-dev.txt
python scripts/ci_check.py
```

For native model inference, install CPU PyTorch and the additional model requirements documented in the [project setup](../README.md). With a native demo running, use `python scripts/ci_check.py --smoke` from a second terminal. The optional `--port` flag probes a different loopback port.
