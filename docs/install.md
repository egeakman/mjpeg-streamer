# Install

| Your setup | Command |
|---|---|
| New setup | `pip install "mjpeg-streamer[opencv]"` |
| [OpenCV](https://opencv.org/) already installed | `pip install mjpeg-streamer` |
| You also want OpenCV's window functions (e.g. `cv2.imshow`) | `pip install mjpeg-streamer opencv-python` |
| Command line only | `uv tool install "mjpeg-streamer[opencv]"` or `pipx install "mjpeg-streamer[opencv]"` |
| [uv](https://docs.astral.sh/uv/) project | `uv add "mjpeg-streamer[opencv]"` |

## OpenCV

mjpeg-streamer needs OpenCV but does not depend on it, because OpenCV's [pip](https://pip.pypa.io/) packages clash:

| Package | Window functions | Extra modules |
|---|---|---|
| `opencv-python-headless` | no | no |
| `opencv-python` | yes | no |
| `opencv-contrib-python-headless` | no | yes |
| `opencv-contrib-python` | yes | yes |

All four provide the same `cv2` module, and [OpenCV supports only one per
environment](https://github.com/opencv/opencv-python#installation-and-usage). The `opencv` extra adds
`opencv-python-headless`. Skip the extra when you already have any of them, or an OpenCV from your system's
packages, conda, or your board's vendor.

- A virtual environment sees a system OpenCV only when you create it with `--system-site-packages`, for example
  `python -m venv --system-site-packages .venv` or `uv venv --system-site-packages`.
- Without any OpenCV, importing `mjpeg_streamer` or running `mjpeg-streamer` stops with the install command.
- `cv2.imshow` saying "the function is not implemented", or a broken `import cv2`, usually means two OpenCV
  packages. Check `pip list | grep -i opencv`, uninstall them all, and reinstall one.

## Python versions

| Python | Installs |
|---|---|
| 3.10 and newer | this release |
| 3.6 to 3.9 | `2024.2.8`, picked automatically by pip |
