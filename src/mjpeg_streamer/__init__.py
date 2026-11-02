from importlib.metadata import version

from .server import MjpegServer, Server
from .stream import Stream

__all__ = ["MjpegServer", "Server", "Stream"]
__version__ = version("mjpeg-streamer")
