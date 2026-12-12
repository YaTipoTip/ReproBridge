# ReproBridge 1.0.0

A first stable CLI for reducing repeatable Python, JavaScript and TypeScript failures. Start with a reviewed project and a failing command. The reducer tests deletions in fresh directories and packages the surviving example with an issue draft, local HTML report and replay script.

The [measured examples](TEST_RESULTS.md) include three upstream reports and three synthetic cases. Download the release archive and follow the [quick start](README.md). Users of earlier snapshots should recapture their examples. The ZIP reader applies stricter path checks.

The local runner has host permissions. Container runners remain experimental and require a preloaded trusted image. Review [security limitations](SECURITY.md) and every exported file before sharing. This release makes no claim of globally minimal output or identical root causes.
