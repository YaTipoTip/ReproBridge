# ReproBridge 2.0.0

Run `reprobridge demo --open` to see a cart calculation fail, watch the input shrink and inspect the traceback in the browser. The example needs only Python. For your own code, run `reprobridge start PATH` and pick the command or test that fails.

This release adds a reader for the people receiving a bug report. Use `reprobridge inspect reproduction.zip` to check what would run before deciding whether to replay it. The offline HTML report shows retained source, tracked lines, project size by trial and a Markdown draft. Review it for private data before sharing.

## Changes for existing users

* Select one failing pytest node with `--pytest`. Install pytest alongside ReproBridge or provide it in the image.
* Use `--shrink-json` and `--until-stable` to remove data that becomes unnecessary after a code change.
* Use `diff` to compare against the local original. Use `--json` to capture structured results in scripts.
* New cases check project content before replay. If you edit a case, capture again. Legacy cases keep their recorded checks. Use a 2.x reader for pytest cases.

[Measurements and limitations](TEST_RESULTS.md) · [Installation](README.md) · [Security notes](SECURITY.md)
