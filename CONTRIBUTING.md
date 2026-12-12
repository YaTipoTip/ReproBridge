# Contributing

Use a fresh environment with Python 3.12, Node 24 and tsc 5.9.3 on PATH. Install with `python -m pip install -e ".[pytest]"`. Run `python -m unittest discover -s tests -v`. A skipped runtime is a coverage gap. Add a small failing regression case, include a negative case with similar output, and keep fixtures free of private data. For execution changes, run the Docker job and document engine versions.

To regenerate reports in a disposable environment:

```sh
python -m pip install -r examples/pandas-50980/requirements.txt -r examples/pyyaml-173/requirements.txt
python scripts/demos.py
```

Review the fixture commands first. Keep generated build caches out of commits. Changes affecting privacy need a threat description, tests and updated SECURITY.md. Use the PR checklist and disclose any skipped checks.
