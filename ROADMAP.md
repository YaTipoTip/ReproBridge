# Roadmap

1. Validate Linux engines including rootless Podman, cleanup, network denial and resource enforcement. Record actual CI outcomes across operating systems.
2. Evaluate larger, licensed public projects. Track false diagnostic matches, reduction ratio and elapsed time. Add managed offline dependency caches.
3. Improve JS parsing and dependency provenance. Consider a local UI after stability and review workflows are validated.

## Related work

[C-Reduce](https://github.com/csmith-project/creduce) offers language-specific transformations for C-family test cases and relies on an interestingness test. [Lithium](https://github.com/MozillaSecurity/lithium) is a flexible testcase reducer with line-oriented support. Both allow custom workflows. ReproBridge targets projects where the reporter needs file selection, a built-in failure check, a privacy review and a shareable bundle in one workflow. Its JS heuristics offer fewer structural transformations than a dedicated parser. No comparative speed claim.
