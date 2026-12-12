# ReproBridge 2.1.0 verification

[68 Linux tests](reports/unittest-2.1.txt) passed on Python 3.12.16. Integration runs cover Python, Node, TypeScript, Pawn, C, C++, Go 1.24.2, Bash, Perl and a custom UTF-8 fixture. Each new language integration checks the source bytes, reduces a failure and replays the resulting ZIP and standalone script.

[Pawn example](examples/pawn-bug) · [report](reports/pawn-bug.html) · [manifest](reports/pawn-bug.json) · [ZIP](reports/pawn-bug.zip)

Pawn compiler 3.10.10 was built from the pawn-lang/compiler v3.10.10 source tag on Linux. It reported error 017 for ShowTotal at line 8. The reduced case produces that diagnostic at line 3. The project went from two files and 156 bytes to one file and 31 bytes in 32 candidate runs. Both replay methods matched twice. This case needs no open.mp includes. It does not establish compatibility with a full game server.

The other extension mappings are recognition rules. They have not all been tested with installed toolchains. Hosted CI, other operating systems and container runs for 2.1.0 remain pending. The following measurements and the six earlier report sets are retained from 2.0.0.

# ReproBridge 2.0.0 verification

Linux x86_64, Python 3.12.16, Node 24.24.0, npm 11.21.3, TypeScript 5.9.3. See [local test log](reports/unittest.txt). Tests cover source position tracking, branch changes after export, legacy replay and literal output markers. The [same-error fixture](examples/same-error/main.py) retained the input-dependent raise on line 3. In 1.0.0, removing the input selected line 4. Both branches returned the same exit code, exception type and message.

## Six local captures

Each row covers a small fixture. Counts and sizes cover project files including manifests, excluding packaging overhead. Wall time covers capture, reduction, validation and writing the bundle. Separate replay time is excluded. Each original and reduced case matched three times each. Each ZIP matched twice with the CLI, and each standalone verifier matched twice. Original file SHA-256 maps were unchanged. Each candidate was tried once, with a 40-candidate ceiling.

| Case | Files | Bytes | Seconds | Candidates |
|---|---:|---:|---:|---:|
| [pandas 2.2.3, NumPy 2.3.5](reports/pandas-50980.json) | 3 → 2 | 244 → 166 | 4.139 | 11 |
| [PyYAML 6.0.3](reports/pyyaml-173.json) | 3 → 2 | 214 → 145 | 0.862 | 11 |
| [NumPy 2.3.5](reports/numpy-27985.json) | 3 → 2 | 503 → 242 | 2.928 | 28 |
| [Python](reports/python-bug.json) | 1 → 1 | 92 → 45 | 0.61 | 3 |
| [Node](reports/node-bug.json) | 20 → 3 | 3037 → 358 | 6.303 | 28 |
| [TypeScript](reports/ts-bug.json) | 4 → 2 | 284 → 161 | 4.999 | 5 |

## What the upstream examples establish

* [pandas #50980](https://github.com/pandas-dev/pandas/issues/50980) · [source](examples/pandas-50980) · [result](reports/pandas-50980.zip). The type mismatch in a group comparison leads to a second failure while looking up the grouping column. Both TypeError and KeyError survived.
* [PyYAML #173](https://github.com/yaml/pyyaml/issues/173) · [source](examples/pyyaml-173) · [result](reports/pyyaml-173.zip). The loader returns a string for 1e+10. A local assertion turns the disputed numeric interpretation into a failure.
* [NumPy #27985](https://github.com/numpy/numpy/issues/27985) · [source](examples/numpy-27985) · [result](reports/numpy-27985.zip). With a negative stride beyond 53 bits, arange produced one integer where Python range produced two. An assertion captures the discrepancy. The upstream report used NumPy 2.2.0.

These are adaptations of reported symptoms, with deliberately removable code and files. They do not measure reduction of full upstream repositories or demonstrate the status of the latest versions. See scripts/demos.py and CONTRIBUTING.md for regeneration. Run from a clean checkout.

## Further checks

The historical 1.0.0 [offline bisect](reports/bisect.txt) used packaging 21.3, 22.0 and 23.2 with the legacy version string from examples/version-check. Two runs per overlay located 22.0 as the first rejecting candidate in this set. Tests also exercise budget exhaustion, a changing exception, timeout, excessive output, privacy controls, malformed archives, failure identity and source preservation.

No hosted Actions runs, macOS, Windows, Docker or Podman runtime checks were performed here. Tests of engine arguments and error handling leave isolation and resource enforcement unverified.

## Version 2 workflows

58 tests passed on Linux with pytest 9.2.0 available. The built-in demo took 68 candidate runs across three passes and shrank from 8 files and 1,247 bytes to 2 files and 209 bytes. A terminal session selected the Python fixture through start. A local Chromium check exercised the four tabs, file filtering, JSON source selection and the copy control or selection fallback. At a 360-pixel viewport the page stayed within the viewport on all four tabs. No external page requests were observed. This was a desktop browser with a narrow viewport.

The Python, Node and TypeScript examples are small. The pytest example uses one ordinary assertion. Custom test reporters and large monorepos need separate validation. A passing replay checks the observed symptom.
