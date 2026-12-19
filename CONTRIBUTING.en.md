# Contributing to Sceneit

[한국어](CONTRIBUTING.md)

Thanks for helping out! Bug reports, editing feedback, docs fixes, tests, and code changes are all welcome.

## Report a problem so we can reproduce it

Search [GitHub Issues](https://github.com/penguin-in-forest/Sceneit/issues) first to see if someone has already reported the same problem. When opening a new issue, please include:

- The Sceneit release or commit, your operating system, and chip type
- The preset and model you used, and the length and resolution of the source video
- The last step that worked, steps to reproduce, what you expected, and the actual error message

If you attach a recording or log, use material that can be shared publicly and hide API keys and account details. For feedback on an edited result, note the timestamp in the output video where the problem shows up.

## Make a change

1. Fork the repository and create a branch, e.g. `fix/negative-cut-start` or `docs/contributing-en`.
2. Keep each commit focused on one change. Commit messages start with a short type, such as `feat:`, `fix:`, `docs:`, `test:`, `ci:`, or `chore:`. Korean or English are both fine.
3. Open a pull request against `main` and fill in the template.

## Verify your change

Set up the development environment as described in [Run from source](README.md#run-from-source), then run the tests from the repository root:

```sh
.venv/bin/python -m unittest discover -s tests
```

The same tests run automatically on every pull request through GitHub Actions.

If you changed editing or rendering, export one sample to MP4 and describe the result in your pull request. When comparing speed, use the same source, preset, and machine, and follow the per-stage measurements in the [benchmark](docs/benchmark.md) (Korean).
