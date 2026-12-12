# ReproBridge

[По-русски](README.ru.md) · [Test results](TEST_RESULTS.md) · [Security](SECURITY.md) · [Release notes](RELEASE.md)

ReproBridge turns a failing command into a smaller project you can attach to a bug report. Use it with an interpreter, compiler or test runner. You choose the failure. ReproBridge deletes files, code and optionally JSON fields, then reruns the command in a fresh copy to check each edit.

For example, a shopping cart crashes when one item has no price. Which receipt, field or line matters? In the built-in example, eight files shrink to a Python script and this input.

```json
{"items":[{}]}
```

![Offline report showing the retained Python code and the two lines in the traceback](https://raw.githubusercontent.com/YaTipoTip/ReproBridge/main/assets/report.png)

## Try it in a minute

Use Python 3.10 or newer. From the extracted release directory on Linux or macOS, install the bundled wheel offline.

```sh
sh scripts/install.sh && . .venv/bin/activate
reprobridge demo --open
```

In Windows PowerShell, run `./scripts/install.ps1` and then `./.venv/Scripts/reprobridge.exe demo --open`. From a Git checkout, run `python -m pip install .` in a virtual environment. The distribution is called **reprobridge-local**. The CLI has no required third-party packages.

The demo runs a built-in Python program. Skip `--open` on a headless machine. Open the printed report path later. The Source tab highlights the traceback. Reduction shows which edits survived. Replay lists commands and dependencies. GitHub issue gives you a draft to copy. Nothing is posted.

## Work on your own project

```sh
reprobridge plan --project myapp
reprobridge start myapp --open
```

Plan reads the files without running them. Start suggests an entry point and up to 15 choices including simple top-level pytest tests. Choose a number or type a command. Review the code and dependencies first. Local execution gives the project your permissions and network access. The temporary copy does not restrict what the process can do. Use a prepared Docker or Podman image for isolation.

To reproduce a specific test, install pytest in the same environment as ReproBridge. In a checkout, `python -m pip install ".[pytest]"` installs both.

```sh
reprobridge capture --project examples/pytest-cart \
  --pytest test_cart.py::test_quantity --trust-local \
  --title "Subtotal ignores item quantity" --expected "Three items at 199 cents should cost 597 cents." \
  --out ../cart-case --open
reprobridge diff ../cart-case --project examples/pytest-cart --patch
reprobridge inspect ../cart-case/reproduction.zip
reprobridge verify ../cart-case/reproduction.zip --trust-local
```

Here the test expects 597 and gets 199. A missing module, a collection error or a different failing test should stop the reduction. Use a single exact pytest node and the standard short traceback. Custom reporters, plugins and parametrized IDs can interfere. Install any project dependencies yourself.

## Compilers and other languages

Run `reprobridge languages` to list the extension map and command suggestions. The list includes 62 languages and file formats. Recognition is based on filenames. Each suggested tool must be installed separately. The suggestions target simple entry points. For a full build, specify the exact failing command yourself.

Try the [Pawn fixture](examples/pawn-bug) with pawncc on PATH.

```sh
reprobridge plan --project examples/pawn-bug
reprobridge capture --project examples/pawn-bug --command "pawncc main.pwn" --match "error 017" --until-stable --trust-local --out ../pawn-case
reprobridge inspect ../pawn-case/reproduction.zip
```

The [report](reports/pawn-bug.html) shows the call to ShowTotal that triggers the missing symbol error. Include your project's .inc files or prepare them in the execution environment. For multiple .pwn files, use start to select an entry point. Keep essential include files with `--keep 'include/*'`. The compiler and open.mp SDK are not bundled.

For an unlisted language, pass the command that reproduces the failure and specify UTF-8 source paths. Replace the example tool and patterns with your own.

```sh
reprobridge capture --project myapp --command "mycompiler main.xyz" --source "*.xyz" --source "lib/*.defs" --require-text "E104" --trust-local
```

When supplied, the repeated --source patterns replace the default list for line reduction. Whole-file deletion still considers other files. Protect important files with --keep. To try all text files use `--source '*'`. Common manifests are protected. Binary and non-UTF-8 inputs are blocked by default. New cases track project locations in common Pawn, GCC, Clang, javac and Go compiler formats. Other output uses the existing diagnostic matcher. Unstable timestamps, absolute paths and custom formatting may prevent a match. A matching diagnostic cannot guarantee the same underlying cause.

## Share a case

1. Read the remaining files under `project/`, the commands in `reprobridge.json` and the report. The report includes source excerpts. Check the draft for sensitive information.
2. Run `reprobridge inspect PATH` to list commands, file sizes and checksum status without execution. Use `diff` with the original project to see which files disappeared. The optional patch view prints changed files locally and may contain private lines.
3. Attach `reproduction.zip` to the issue and paste the reviewed text from `ISSUE.md`. Opening a report or editing the draft does not update an existing ZIP. To change the project, capture again.

For scripted use, add `--json` to plan, demo, capture, reduce, inspect, diff, verify or export. Progress goes to stderr. A changed project checksum stops verification before the command runs. Anyone can rewrite a manifest, so inspect the contents even when the checksum matches. Older cases may lack this check.

## Choose how much to remove

Use `--shrink-json` for JSON fixtures up to 256 KiB. It tries deleting fields and array elements and may compact whitespace. Duplicate keys and non-finite values are skipped. Use `--keep` to protect configuration or data that makes a case understandable. Use `--until-stable` to revisit files and fields after code deletion. All passes share `--max-tests`.

In the [same-error example](examples/same-error/main.py) both branches raise the same exception. Removing input.txt would silently switch branches. Tracking the traceback keeps that file even though the exit code and message alone would allow its removal.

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

Run `python -m unittest discover -s tests -v`. Node and tsc enable integration tests. See CONTRIBUTING.md for the public cases. Exit 0 means success, 1 signals a verification failure, an inspect checksum mismatch or scan findings, 2 signals invalid inputs or a failed pipeline. ReproBridge contains no telemetry, AI service or upload command. MIT license.

## Inspect a case

The [NumPy example](examples/numpy-27985/main.py) compares two integer sequences. Its [report](reports/numpy-27985.html), [measurements](reports/numpy-27985.json) and [case](reports/numpy-27985.zip) show exactly which code survived. Download the HTML to open it locally. For a dependency-free exercise, inspect reports/python-bug.zip and its manifest first, then run:

```sh
reprobridge verify reports/python-bug.zip --trust-local
reprobridge export reports/python-bug.zip --preview --trust-local
```

The installed reader accepts extracted bundles and ReproBridge ZIPs with regular files, stored or deflated. It reads project files and metadata in memory and ignores supplied helper code. Setup and command still execute. Arbitrary project archives, directory entries, encrypted members, linked files and ambiguous paths are unsupported. The scanner flags binary data, some personal paths and email addresses as well as common credentials. Review any sharing decision manually.

Local Linux runs are documented in TEST_RESULTS.md. Docker and Podman support is experimental until the published engine jobs are verified. The standalone helper requires Python 3.10+ and the original project's runtime dependencies.
