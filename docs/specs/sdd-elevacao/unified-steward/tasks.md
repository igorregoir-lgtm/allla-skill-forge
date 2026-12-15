# Implementation and verification

1. RF-01, RF-07 · Exercise both histories and their failure cases in tests/test_unified_steward.py. Run `python3 -m unittest discover -s tests -p 'test_*steward.py'`.
2. RF-02, RF-03 · Integrate source readers, project checks and comparison in engine/local_steward.py. Compare an unchanged legacy snapshot and one changed support file.
3. RF-04 · Inspect engine/steward_report.py output in both languages at 320, 375 and 1280 pixels, with keyboard, touch and print. Check link targets and missing data.
4. RF-05, RF-06 · Validate each scheduler definition, quoting, ownership, retry and restoration paths. Rehearse a Mac upgrade on a copy and verify the loaded job against the same edition.
5. RF-01 through RF-07 · Run `python3 -m unittest discover -s tests`, `python3 tools/mutants.py`, the team bot tests and both README examples. Inspect the pull request and main CI by commit. Verify release archive against the merged tree.
