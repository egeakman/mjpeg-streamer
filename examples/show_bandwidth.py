"""Print how much data the stream sends, summed over all viewers."""

import cv2

from mjpeg_streamer import Server, Stream

cap = cv2.VideoCapture(0)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)  # capture at the size you stream: much cheaper than full HD
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
stream = Stream("camera", size=(640, 480), quality=50, fps=30)

server = Server("localhost", 8080)
server.add_stream(stream)
server.start()
print("Streaming at", server.urls()[0] + stream.name, "- press Ctrl+C to stop")

try:
    while True:
        ok, frame = cap.read()
        if not ok:
            print("No frame from the camera; stopping")
            break
        stream.set_frame(frame)
        print(f"{stream.get_bandwidth() / 1024:8.1f} KB/s", end="\r")
except KeyboardInterrupt:
    pass
finally:
    server.stop()
    cap.release()
