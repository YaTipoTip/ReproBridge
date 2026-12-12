# ReproBridge 1.0.1

[Русский](README.ru.md) · [Measurements](TEST_RESULTS.md) · [Security](SECURITY.md) · [Release guide](PUBLISHING.md)

Turn a repeatable Python, JavaScript or TypeScript failure into a smaller folder you can inspect before opening an issue. ReproBridge reruns the command in a fresh copy after each edit. The included decimal-formatting case shrank from 20 files to three while keeping the same Node error and exit code.

## Two identical exceptions

The [same-error example](examples/same-error/main.py) raises the same ValueError at two different lines depending on whether input.txt exists. Version 1.0.0 could remove the input and preserve the wrong failure. With 1.0.1 the reduced case keeps the input and removes the fallback branch.

```sh
reprobridge capture --project examples/same-error --trust-local --out ../branch-case
reprobridge verify ../branch-case/reproduction.zip --trust-local
```

Open report.html to see the remaining source locations and the reasons candidates were rejected.

## Try the bundled example

Python 3.10+ with venv is required. The release ZIP contains an offline wheel. From the extracted ReproBridge directory on Linux or macOS:

```sh
sh scripts/install.sh && . .venv/bin/activate
reprobridge doctor
reprobridge capture --project examples/python-bug --trust-local
reprobridge verify examples/python-bug-repro --trust-local
```

On Windows PowerShell:

```powershell
.\scripts\install.ps1
.\.venv\Scripts\Activate.ps1
reprobridge capture --project examples/python-bug --trust-local
```

For a source checkout without dist, use Python 3.10+ in a virtual environment and run `python -m pip install .`. No runtime dependencies for the CLI. Install your project's runtimes and dependencies separately. Use the same activated environment throughout. The distribution is named `reprobridge-local` and installs the `reprobridge` command.

Open **examples/python-bug-repro/report.html** locally. Inspect project/, reprobridge.json, verify.py and ISSUE.md. Edit the expected behaviour in the issue before posting. The adjacent reproduction.zip contains the generated case. Each capture needs a new destination outside the input. Move the previous result or use --out.

## Execution policy

Only use --trust-local for reviewed projects, commands, dependencies and manifests. They have your host permissions and network. Without this flag an interactive terminal can explicitly authorize local execution by typing TRUST. Noninteractive sessions fail closed. For other cases use a trusted, preloaded Linux image on a local engine:

```sh
docker pull python:3.12-slim
reprobridge capture --project examples/python-bug --engine docker --image python:3.12-slim --out ../isolated
reprobridge verify ../isolated --engine docker --image python:3.12-slim
```

The pull is a separate preparation step. Substitute podman for docker if supported. Prepare dependencies in the image before capture. The image needs /bin/sh, cp, mkdir and the requested runtime on PATH. Pin an image digest for sharing. See SECURITY.md before processing confidential material.

## Commands

| Task | Example |
|---|---|
| Inspect without running the project | `reprobridge scan --project myapp` |
| Estimate without writing a bundle | `reprobridge reduce --project myapp --command "python main.py" --max-tests 30 --preview --trust-local` |
| Target a specific exception | `reprobridge capture --project examples/node-bug --command "node src/main.js" --match RB-DECIMAL-001 --trust-local` |
| Compile TypeScript | `reprobridge capture --project examples/ts-bug --match TS2322 --trust-local` |
| Check and list an extracted case | `reprobridge export myapp-repro --preview --trust-local` |
| Recheck and package | `reprobridge export myapp-repro --out reviewed.zip --trust-local` |
| Replay without installing the CLI | `python -I verify.py --trust-local` from the reviewed case |
| Check available tools | `reprobridge doctor` |

capture and reduce run the same end-to-end pipeline. Use --max-tests 0 to capture without shrinking. --preview still executes code. --files-only skips function and line deletion. Repeat --keep 'path/*' to freeze files or --exclude 'private/*' to omit them. Globs match relative POSIX paths. --setup runs an optional command in every copy. Commands use POSIX quoting even on Windows, with no host shell pipeline. Prefer a small project-local script to long commands. Never put credentials in arguments.

Auto detection checks tsconfig.json, npm start and common Python/JS/TS entry points. Override ambiguous choices with --command. Reports list package.json declarations, requirements.txt and PEP 621 dependencies (Python 3.11+). Lockfiles and common manifests are retained. No automatic downloads or dependency resolution. node_modules and virtual environments are excluded. Use an offline setup, e.g. a reviewed script populating dependencies from a prepared image. The report distinguishes host tools from the selected execution mode.

## How matching works

The initial command must fail unless --exit-code 0 is explicitly requested. Replay checks the exit code and SHA-256 of the normalized diagnostic. For recognized Python traceback frames, Node stacks and standard TypeScript diagnostics, it also compares the ordered file and line locations inside the snapshot. The reducer tracks original line indices through deletions, so removing unrelated code above an error is allowed. The manifest records positions in the reduced files. Manually changing those positions requires a fresh capture.

Use --match for an additional trusted regular expression during capture. The expression is never executed from a received bundle. To require a literal substring during both capture and replay, add e.g. `--require-text "READING_INPUT"` when the program prints that marker. It is case-sensitive, has a 512-character limit, and is stored in plaintext. Use only public, non-sensitive markers. Version 1.0.0 bundles retain their original weaker checks. Recapture from original sources to enable location tracking.

Missing frames, generated files, custom formatters, source maps and several causes on one line can make location checks incomplete. A matching trace cannot establish root cause. With no project frames, consider a marker and keep the relevant fixtures. The counts in the report distinguish executed trials from edits skipped because they would remove a tracked line.

Each candidate runs once. Baseline and final checks default to two fresh runs each, adjustable with --verify 2..10. More checks help expose intermittent failures without proving determinism. Candidate limit 60 by default, maximum 1000. Each run defaults to 20 seconds, local setup to 120 seconds. Container timeout covers both. Timeouts and output above 1 MiB cannot qualify. A failed validation stops export. Input cap 10,000 files and 100 MiB.

The reducer deletes groups of files, then tries top-level Python functions with AST ranges and JS/TS function declarations using brace counting, then chunks of UTF-8 lines. Every edit must pass the check. Budgeted reduction cannot guarantee a global minimum. Use --keep for fixtures that make the bug understandable.

## Offline version search

Prepare one directory per version with importable Python packages or CommonJS modules directly inside. Supply versions oldest to newest. Here the first candidate accepts legacy version strings. Later ones raise InvalidVersion. In a disposable environment prepare the three test directories:

```sh
for v in 21.3 22.0 23.2; do python -m pip install --target "../rb-$v" "packaging==$v"; done
reprobridge bisect --project examples/version-check --command "python main.py" --versions ../rb-21.3 ../rb-22.0 ../rb-23.2 --max-checks 3 --trust-local
```

This local mode sets PYTHONPATH and NODE_PATH. Check actual imports if your project shadows packages. Native ESM does not generally use NODE_PATH. Each distinct probe runs twice. The search assumes a clean first version, a failing last version and a single transition. Inconsistent or unrelated failures abort. The answer is relative to supplied candidates.

## Development

Run `python -m unittest discover -s tests -v`. Node and tsc enable integration tests. See CONTRIBUTING.md for the public cases. Exit 0 means success, 1 signals a verification failure or scan findings, 2 signals invalid inputs or a failed pipeline. ReproBridge contains no telemetry, AI service or upload command. MIT license.

## Inspect a case

The [NumPy example](examples/numpy-27985/main.py) compares two integer sequences. Its [report](reports/numpy-27985.html), [measurements](reports/numpy-27985.json) and [case](reports/numpy-27985.zip) show exactly which code survived. Download the HTML to open it locally. For a dependency-free exercise, inspect reports/python-bug.zip and its manifest first, then run:

```sh
reprobridge verify reports/python-bug.zip --trust-local
reprobridge export reports/python-bug.zip --preview --trust-local
```

The installed reader accepts extracted bundles and ReproBridge ZIPs with regular files, stored or deflated. It reads project files and metadata in memory and ignores supplied helper code. Setup and command still execute. Arbitrary project archives, directory entries, encrypted members, linked files and ambiguous paths are unsupported. The scanner flags binary data, some personal paths and email addresses as well as common credentials. Review any sharing decision manually.

Local Linux runs are documented in TEST_RESULTS.md. Docker and Podman support is experimental until the published engine jobs are verified. The standalone helper requires Python 3.10+ and the original project's runtime dependencies.
