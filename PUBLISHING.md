# Releasing 2.1.0

Use the reviewed source commit in YaTipoTip/ReproBridge. If starting from the supplied patch, apply it once to a clean checkout based on 15f6e9c. The patch includes binary reports. Review the staged file list and keep local virtual environments and dist out of Git.

```sh
git apply --check ../ReproBridge_2.1.0.patch
git apply --index ../ReproBridge_2.1.0.patch
git diff --cached --stat
```

Commit and push the reviewed changes to a release branch. Run the full GitHub Actions matrix, including Windows, macOS, Docker and Podman. Resolve failures before tagging. From a fresh checkout of the approved commit with Node 24 and TypeScript 5.9.3 on PATH, use a clean Python environment.

```sh
python -m pip install build twine ".[pytest]"
python -m unittest discover -s tests -v
python -m build
python -m twine check --strict dist/*
python scripts/package.py
```

Check the wheel and source archive versions. Try the wheel in a second environment outside the checkout. Run `reprobridge demo`, inspect the ZIP and replay it. Compare the supplied binaries with reports/SHA256SUMS if using them. A fresh build can have different timestamps and needs fresh checksums. Verify that dist contains only the selected wheel and sdist.

Create the GitHub tag v2.1.0 on that commit. Use RELEASE.md as the release body. Attach the reviewed ZIP and checksums. Verify ownership of reprobridge-local and the version on PyPI before uploading. Test with a separate TestPyPI account if available. When approved, run the following in the clean build directory.

```sh
python -m twine upload dist/reprobridge_local-2.1.0-py3-none-any.whl dist/reprobridge_local-2.1.0.tar.gz
```

Use the interactive prompt or a trusted publisher. Keep tokens out of commands, commits and chat. In a fresh environment, install `reprobridge-local==2.1.0` from PyPI and check the version and demo. This repository does not upload packages or submit applications automatically.
