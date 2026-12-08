# Releasing

Versions are calendar dates, `YYYY.M.D` without zero padding, matching the release day.

1. Set `version` in `pyproject.toml` to the release date and run `uv lock`.
2. Move the changelog's "Unreleased" section under the new version.
3. Run **Actions > Publish > Run workflow**. It publishes a `YYYY.M.D.devN` build to [TestPyPI](https://test.pypi.org/), then installs it and
   streams a frame on Python 3.10 and 3.15.
4. Publish a GitHub release whose tag equals the version. The same workflow builds and tests it, then waits for a
   reviewer to approve the `pypi` deployment before it publishes to [PyPI](https://pypi.org/). [Read the Docs](https://about.readthedocs.com/) publishes the release's docs
   as `stable`.
