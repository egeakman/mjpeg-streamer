"""One server listening on several addresses.

Use your machine's LAN address (such as "192.168.1.100") to reach the stream from other devices, or "0.0.0.0" for
every address. Anyone on that network can then watch: see the README's security notes.
"""

import cv2

from mjpeg_streamer import Server, Stream

cap = cv2.VideoCapture(0)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)  # capture at the size you stream: much cheaper than full HD
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
stream = Stream("camera", size=(640, 480), quality=50, fps=30)

server = Server(["127.0.0.1", "::1"], 8080)  # IPv4 and IPv6 loopback
server.add_stream(stream)
server.start()
for url in server.urls():
    print("Streaming at", url + stream.name)
print("Press Ctrl+C to stop")

try:
    while True:
        ok, frame = cap.read()
        if not ok:
            print("No frame from the camera; stopping")
            break
        stream.set_frame(frame)
except KeyboardInterrupt:
    pass
finally:
    server.stop()
    cap.release()
