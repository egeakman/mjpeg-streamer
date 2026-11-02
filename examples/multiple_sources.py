"""One server, several streams: the camera at two settings, and a picture drawn in code."""

import time

import cv2
import numpy as np

from mjpeg_streamer import Server, Stream

cap = cv2.VideoCapture(0)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)  # capture at the size you stream: much cheaper than full HD
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

full = Stream("camera", size=(640, 480), quality=50, fps=30)
small = Stream("camera_small", size=(320, 240), quality=40, fps=10)
clock = Stream("clock", size=(320, 120), quality=80, fps=1)

server = Server("localhost", 8080)
for stream in (full, small, clock):
    server.add_stream(stream)
server.start()
print("Streams:", server.urls()[0], "- press Ctrl+C to stop")

try:
    while True:
        ok, frame = cap.read()
        if not ok:
            print("No frame from the camera; stopping")
            break
        # The same frame feeds two streams with different settings; each is encoded once per frame.
        full.set_frame(frame)
        small.set_frame(frame)

        # Any numpy image can be a source, not just a camera.
        picture = np.zeros((120, 320, 3), np.uint8)
        cv2.putText(picture, time.strftime("%H:%M:%S"), (40, 75), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (255, 255, 255), 2)
        clock.set_frame(picture)

except KeyboardInterrupt:
    pass
finally:
    server.stop()
    cap.release()
