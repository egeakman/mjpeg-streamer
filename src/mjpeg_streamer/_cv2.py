"""Import OpenCV, with an install hint when it is missing."""

try:
    import cv2
except ModuleNotFoundError as exc:
    if exc.name != "cv2":  # cv2 is installed but broken, so its own error is more useful
        raise
    raise ModuleNotFoundError(
        "mjpeg-streamer needs OpenCV (the cv2 module), and this Python environment has none.\n"
        'Install it with:  pip install "mjpeg-streamer[opencv]"   (adds opencv-python-headless)\n'
        "Or install the OpenCV package you prefer, such as opencv-python.",
        name="cv2",
    ) from None

__all__ = ["cv2"]
