# ReproBridge 1.0.1

This patch corrects a false match in 1.0.0. In the same-error example a removed input file caused a fallback branch to raise the same ValueError. The reducer now tracks the original lines of recognized project frames and checks their updated positions when replaying a bundle.

For cases with ambiguous traces, --require-text adds a literal marker to the replay checks. It is visible in the manifest and issue draft. Use a public marker. The HTML report explains rejected edits and lists tracked source locations.

Old cases still replay with their original checks. Recapture from your original project to enable the new ones. See TEST_RESULTS.md for validation and limitations. Only use --trust-local after reviewing the project and command.
