"""Let mjpeg-streamer read the camera itself: no capture loop, reconnects included.

With mode="full-on-demand" the camera is only opened while someone watches and is closed again
5 seconds after the last viewer leaves.
"""

from mjpeg_streamer import ManagedStream, Server

camera = ManagedStream("camera", 0, size=(640, 480), mode="full-on-demand")

with camera, Server("localhost", 8080) as server:
    server.add_stream(camera)
    print("Streaming at", server.urls()[0] + camera.name)
    input("Press Enter to stop\n")
