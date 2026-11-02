"""Several servers can share streams, each on its own port (for example one for your LAN, one for localhost)."""

import cv2

from mjpeg_streamer import Server, Stream

cap = cv2.VideoCapture(0)

stream = Stream("camera", size=(640, 480), quality=50, fps=30)
preview = Stream("preview", size=(320, 240), quality=20, fps=10)

main = Server("localhost", 8080)
main.add_stream(stream)
main.add_stream(preview)

low_res = Server("localhost", 8081)
low_res.add_stream(preview)  # the same stream on a second server

try:
    main.start()
    low_res.start()
    print("Streaming at", main.urls()[0], "and", low_res.urls()[0], "- press q in the window to quit")
    while True:
        ok, frame = cap.read()
        if not ok:
            print("No frame from the camera; stopping")
            break
        stream.set_frame(frame)
        preview.set_frame(frame)
        cv2.imshow(stream.name, frame)
        if cv2.waitKey(1) == ord("q"):
            break
finally:
    main.stop()
    low_res.stop()
    cap.release()
    cv2.destroyAllWindows()
