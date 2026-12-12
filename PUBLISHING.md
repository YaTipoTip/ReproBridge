# Maintainer release checklist

1. Review source, reports, license, repository title and account ownership. Choose a public repository under your own account. Enable private vulnerability reporting. Check availability and control of the PyPI distribution name reprobridge-local. If necessary rename the distribution and update references before building.
2. Initialize Git in ReproBridge if needed. Inspect git status and staged files. Keep dist, virtual environments and local reproductions out of Git. Commit reviewed sources. Create the GitHub repository and push the main branch only after authorization.
3. Require the hosted OS matrix and actual container tests before labeling the backend stable. Review package metadata. In a clean checkout and activated Python environment run:

```sh
python -m pip install build twine
python -m unittest discover -s tests -v
python -m build
python -m twine check --strict dist/*
python scripts/package.py
```

4. Inspect the wheel, sdist and parent-directory release ZIP. Install the wheel into a separate venv and run the README example outside the checkout. Calculate SHA-256 hashes for the release assets. Tag the reviewed commit v1.0.1, push the tag and create a GitHub release using RELEASE.md with archive and checksums attached.
5. Follow the [Python packaging guide](https://packaging.python.org/en/latest/tutorials/packaging-projects/). Test upload with `python -m twine upload --repository testpypi dist/*` using TestPyPI credentials. Verify the test installation. Only on explicit approval upload the validated artifacts using `python -m twine upload dist/*`. Supply credentials through the interactive prompt or a trusted publisher. Never commit credentials. Published versions are immutable, so increment the version for corrections.

No workflow in this repository publishes artifacts or submits applications.
