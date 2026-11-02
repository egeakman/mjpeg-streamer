"""Stream frames you read yourself (here from camera 0) at http://localhost:8080/my_camera."""

import cv2

from mjpeg_streamer import Server, Stream

cap = cv2.VideoCapture(0)
stream = Stream("my_camera", size=(640, 480), quality=50, fps=30)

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
finally:
    server.stop()
    cap.release()
    cv2.destroyAllWindows()
