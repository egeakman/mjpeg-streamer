# Releasing

Versions are calendar dates, `YYYY.M.D` without zero padding, matching the release day.

## One-time setup

PyPI and TestPyPI trust GitHub Actions directly, so no token is stored anywhere.

| Index | Trusted publisher settings | GitHub environment |
|---|---|---|
| [TestPyPI](https://test.pypi.org/manage/account/publishing/) | repository `egeakman/mjpeg-streamer`, workflow `publish.yml`, environment `testpypi` | `testpypi` |
| [PyPI](https://pypi.org/manage/account/publishing/) | repository `egeakman/mjpeg-streamer`, workflow `publish.yml`, environment `pypi` | `pypi` |

## Steps

1. Set `version` in `pyproject.toml` to the release date and run `uv lock`.
2. Move the changelog's "Unreleased" section under the new version.
3. Run **Actions > Publish > Run workflow**. It publishes a `YYYY.M.D.devN` build to TestPyPI, then installs it and
   streams a frame on Python 3.10 and 3.15.
4. Publish a GitHub release whose tag equals the version. The same workflow builds, tests and publishes it to PyPI,
   and Read the Docs publishes the release's docs as `stable`.
