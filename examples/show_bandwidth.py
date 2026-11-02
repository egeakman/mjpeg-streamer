"""Print how much data the stream sends, summed over all viewers."""

import cv2

from mjpeg_streamer import Server, Stream

cap = cv2.VideoCapture(0)
stream = Stream("camera", size=(640, 480), quality=50, fps=30)

server = Server("localhost", 8080)
server.add_stream(stream)
server.start()
print("Streaming at", server.urls()[0] + stream.name, "- press q in the window to quit")

try:
    while True:
        ok, frame = cap.read()
        if not ok:
            print("No frame from the camera; stopping")
            break
        stream.set_frame(frame)
        cv2.imshow(stream.name, frame)
        if cv2.waitKey(1) == ord("q"):
            break
        print(f"{stream.get_bandwidth() / 1024:8.1f} KB/s", end="\r")
finally:
    server.stop()
    cap.release()
    cv2.destroyAllWindows()
