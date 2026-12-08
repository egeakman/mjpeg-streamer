"""Old module path, kept so `from mjpeg_streamer.mjpeg_streamer import MjpegServer, Stream` keeps working."""

from .server import MjpegServer, Server
from .stream import Stream

__all__ = ["MjpegServer", "Server", "Stream"]
