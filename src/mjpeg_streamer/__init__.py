"""Stream cameras, video files and numpy images to the browser as MJPEG over HTTP."""

from importlib.metadata import version

from .managed import ManagedStream
from .server import MjpegServer, Server
from .stream import Stream

__all__ = ["ManagedStream", "MjpegServer", "Server", "Stream"]
__version__ = version("mjpeg-streamer")
