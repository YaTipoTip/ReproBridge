# Changes

## 2.1.0

* Select arbitrary UTF-8 sources with repeated --source globs. List file types and suggested commands with languages.
* Track compiler locations during reduction and replay. Add a tested Pawn example with a local include.
* Report safe filenames and line numbers for privacy findings without printing the matched content.

## 2.0.0

* Added demo, interactive start, read-only plan and inspect, and a local diff view.
* Added single-node pytest matching, JSON fixture reduction and repeated passes with a shared trial budget.
* Added structured CLI results and an offline source viewer with a reduction trace and GitHub issue draft.
* Changed verification of new cases to reject project checksum mismatches before running any setup or command. Older bundles retain their recorded checks.
* Limited source previews and large-file line edits. The HTML report now contains retained source excerpts.

## 1.0.1

* Track project locations through source edits so equal exception messages at different statements cannot silently switch branches in supported traces.
* Check the reduced locations during verification, export and standalone replay. Keep 1.0.0 bundles readable.
* Add --require-text for an optional literal output marker, plus per-reason rejection counts and source locations in reports.
* Add a two-branch example and ten regression tests.

## 1.0.0

* Read and recheck ZIP bundles directly, reject unsafe names and validate manifest execution fields.
* Expand privacy screening to email, personal paths, session data and opaque files. List the export and issue text during capture preview.
* Include the MIT notice in standalone bundles, protect Markdown diagnostics and add repeatable measurements for three upstream cases.
* Stricter path and input checks can reject older bundles. Recapture from the reviewed source if necessary.

## 0.2.0 — development snapshot

* Added Python, function deletion, auto detection, diagnostic fingerprints and offline version search.
* Added opt-in local execution, Docker and Podman command construction, ZIP export, HTML reports and issue drafts.
* Changed CLI defaults. Line reduction is enabled. Verification requires at least two runs. Old manifests need recapture, and local runs require explicit trust.
* Added public regression fixtures and package validation.

## 0.1.0 — supplied baseline

JavaScript and TypeScript file and line reduction, user regex, secret scanning and standalone verification.
