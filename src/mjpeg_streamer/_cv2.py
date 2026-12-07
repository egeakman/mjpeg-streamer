"""OpenCV, with a clear message when it is missing: mjpeg-streamer does not install it (see the `opencv` extra)."""

try:
    import cv2
except ModuleNotFoundError as exc:
    if exc.name != "cv2":  # cv2 exists but something it needs is missing: keep the original error
        raise
    raise ModuleNotFoundError(
        "mjpeg-streamer needs OpenCV (the cv2 module), and this Python environment has none.\n"
        'Install it with:  pip install "mjpeg-streamer[opencv]"   (adds opencv-python-headless)\n'
        "Or install the OpenCV package you prefer, such as opencv-python.",
        name="cv2",
    ) from None

__all__ = ["cv2"]
