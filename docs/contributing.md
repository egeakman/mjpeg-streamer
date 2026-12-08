# Contributing

Issues and pull requests are welcome on [GitHub](https://github.com/egeakman/mjpeg-streamer).

## Setup

```bash
uv sync                  # environment with every dev tool
uv run prek install      # run the hooks on each commit
```

## Checks

| Check | Command | CI |
|---|---|---|
| Tests, in parallel | `uv run pytest` | Serially, on Python 3.10 to 3.15, on Linux x64 and ARM64, macOS, and Windows |
| One test file, serially | `uv run pytest -n 0 tests/test_server.py` | |
| Lint and format | `uv run prek run --all-files` | yes |
| Types | `uv run ty check` and `uv run pyright` | yes |
| Public API fully typed | `uv run pyright --verifytypes mjpeg_streamer --ignoreexternal` | yes |
| Docs | `uv run zensical serve`, then <http://localhost:8000> | Strict build on every push. [Read the Docs](https://about.readthedocs.com/) posts a preview link on each pull request. |

No test needs a camera. The contract tests in `tests/contract` also run against the `2024.2.8` release in CI.

## Benchmarks

| Script | Measures |
|---|---|
| `uv run python benchmarks/bench.py --viewers 1 5 20` | fps, latency, server CPU and bandwidth per viewer count |
| `uv run python benchmarks/ondemand.py` | `ManagedStream` idle CPU and time to first frame per mode |
| `uv run --with simplejpeg --with PyTurboJPEG python benchmarks/encoders.py` | JPEG encoders compared |

Close other apps first. Background load raises both latency and CPU.

## Dependencies

Lower bounds live in `pyproject.toml`, exact versions in `uv.lock`. [Dependabot](https://docs.github.com/en/code-security/dependabot) updates the lock file, the GitHub
Actions and the pre-commit hooks monthly.
