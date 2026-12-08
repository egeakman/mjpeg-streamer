"""The command line. Behavior shared with 2024.2.8 is pinned in tests/contract/test_cli.py."""

import http.client
import os
import signal
import subprocess
import sys
import time

import cv2
import numpy as np
import psutil
import pytest

from mjpeg_streamer import ManagedStream
from mjpeg_streamer._security import safe_source
from mjpeg_streamer.cli import _stop_all, main, parse_source, stream_name, unique_names
from tests.helpers import free_port, wait_for_port


def test_parse_source():
    assert parse_source("7") == 7
    assert parse_source("007") == 7
    assert parse_source("-1") == "-1"
    assert parse_source("٣") == "٣", "non-ASCII digits are not camera indexes"
    assert parse_source("clip.mp4") == "clip.mp4"


def test_stream_names_hide_credentials_and_queries():
    name = stream_name("cam", "rtsp://admin:hunter2@10.0.0.5:554/live?token=abc#x")
    assert name == "cam_rtsp_10_0_0_5_554_live"
    assert "hunter2" not in name
    assert "abc" not in name


def test_safe_source_hides_credentials_inside_pipelines():
    pipeline = "rtspsrc location=rtsp://admin:hunter2@10.0.0.5/live ! decodebin ! appsink"
    assert safe_source(pipeline) == "rtspsrc location=rtsp://10.0.0.5/live ! decodebin ! appsink"
    assert safe_source("rtsp://admin:hunter2@10.0.0.5:554/live?x=1") == "rtsp://10.0.0.5:554/live"
    assert safe_source(3) == "3"
    souphttp = 'souphttpsrc location="http://cam/video?auth=hunter2#t" ! jpegdec ! appsink'
    assert safe_source(souphttp) == 'souphttpsrc location="http://cam/video" ! jpegdec ! appsink'
    assert safe_source("rtspsrc location=rtsp://cam/live?token=hunter2 ! appsink") == (
        "rtspsrc location=rtsp://cam/live ! appsink"
    )
    assert safe_source("rtspsrc location=rtsp://cam/x user-id=admin user-pw=hunter2 ! appsink") == (
        "rtspsrc location=rtsp://cam/x user-id=*** user-pw=*** ! appsink"
    )
    assert "hunter2" not in safe_source("rtspsrc location=rtsp://admin:hun@ter2@cam/x ! appsink")
    assert safe_source("rtsp://admin:hun@ter2@cam/live") == "rtsp://cam/live"
    assert safe_source('rtspsrc user-pw="first second" location=rtsp://cam/x ! appsink') == (
        "rtspsrc user-pw=*** location=rtsp://cam/x ! appsink"
    )
    assert safe_source("rtsp://cam/user%3Dadmin%26password%3Dhunter2") == "rtsp://cam"
    # Xiongmai/XMEye cameras put the credentials in the path
    xm = "rtsp://10.0.0.5:554/user=admin&password=hunter2&channel=1&stream=0.sdp?real_stream"
    assert safe_source(xm) == "rtsp://10.0.0.5:554"


def test_stream_names_match_2024_for_ordinary_sources():
    assert stream_name("ender 3 pro", "video file.mp4") == "ender_3_pro_video_file_mp4"
    assert stream_name("source", 0) == "source_0"
    assert stream_name("cam", "rtsp://10.0.0.5:554/live") == "cam_rtsp_10_0_0_5_554_live"


def test_long_names_stay_valid_and_distinct():
    a = stream_name("source", "/videos/" + "a" * 100 + "/one.mp4")
    b = stream_name("source", "/videos/" + "a" * 100 + "/two.mp4")
    assert len(a) <= 64 and len(b) <= 64
    assert a != b


def test_long_name_suffix_ignores_credentials():
    url = "rtsp://{}@camera/" + "x" * 100
    assert stream_name("cam", url.format("admin:one")) == stream_name("cam", url.format("admin:two"))


@pytest.mark.parametrize(("args", "env"), [(["--auth", ""], None), ([], "")], ids=["flag", "environment"])
def test_an_empty_auth_setting_is_an_error(monkeypatch, capsys, args, env):
    monkeypatch.delenv("MJPEG_STREAMER_AUTH", raising=False)
    if env is not None:
        monkeypatch.setenv("MJPEG_STREAMER_AUTH", env)
    with pytest.raises(SystemExit) as exit_info:
        main(["--host", "127.0.0.1", "--port", "0", "-s", "missing.avi", *args])
    assert exit_info.value.code == 2
    assert "MJPEG_STREAMER_AUTH" in capsys.readouterr().err


def run_cli(cwd, *args, env=None):
    port = free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "mjpeg_streamer.cli", "--host", "127.0.0.1", "--port", str(port), *args],
        cwd=cwd,
        env={**os.environ, "PYTHONUNBUFFERED": "1", **(env or {})},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return proc, port


def write_video(path, frames: int = 30, fps: float = 15) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), fps, (64, 48))
    for i in range(frames):
        writer.write(np.full((48, 64, 3), i % 255, np.uint8))
    writer.release()


def test_colliding_names_get_a_number():
    names = unique_names("cam", ["a.mp4", "a-mp4", "rtsp://h/live?channel=1", "rtsp://h/live?channel=2"])
    assert list(names) == ["cam_a_mp4", "cam_a_mp4_2", "cam_rtsp_h_live", "cam_rtsp_h_live_2"]


def test_long_colliding_names_stay_valid():
    source = "rtsp://h/" + "x" * 100
    names = unique_names("cam", [source + "?a=1", source + "?a=2"])
    assert len(names) == 2
    assert all(len(name) <= 64 for name in names)


def test_credentials_never_reach_the_index_or_console(tmp_path):
    proc, port = run_cli(tmp_path, "-s", "rtsp://admin:hunter2@127.0.0.1:9/live", "--log-level", "info")
    try:
        wait_for_port(port)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/")
        page = conn.getresponse().read().decode()
    finally:
        proc.terminate()
        out, err = proc.communicate(timeout=10)
    assert "source_rtsp_127_0_0_1_9_live" in page
    ours = [line for line in err.splitlines() if "mjpeg_streamer" in line]
    assert ours, "the failed connection is logged"
    # OpenCV backends such as AVFoundation may echo the URL to stderr, which this test cannot control.
    assert "hunter2" not in page + out + "\n".join(ours)


def test_sources_keep_their_order(tmp_path):
    for name in ("b.avi", "a.avi"):
        write_video(tmp_path / name)
    proc, port = run_cli(tmp_path, "-s", "b.avi", "-s", "a.avi")
    try:
        wait_for_port(port)
        time.sleep(0.3)
    finally:
        proc.terminate()
        out, _ = proc.communicate(timeout=10)
    assert out.index("source_b_avi") < out.index("source_a_avi")


def test_allowed_hosts_lets_a_reverse_proxy_through(tmp_path):
    write_video(tmp_path / "clip.avi")
    proc, port = run_cli(tmp_path, "-s", "clip.avi", "--allowed-hosts", "camera.example.com", "cam.example.org")
    statuses = {}
    try:
        wait_for_port(port)
        for host in ("camera.example.com", "cam.example.org", "localhost", "127.0.0.1", "evil.example"):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/", headers={"Host": host})
            statuses[host] = conn.getresponse().status
            conn.close()
    finally:
        proc.terminate()
        proc.communicate(timeout=10)
    assert statuses == {
        "camera.example.com": 200,
        "cam.example.org": 200,
        "localhost": 200,
        "127.0.0.1": 200,
        "evil.example": 403,
    }


@pytest.mark.skipif(sys.platform == "win32", reason="Windows does not stop processes with these signals")
@pytest.mark.parametrize("stop_signal", [signal.SIGINT, signal.SIGTERM], ids=["ctrl-c", "sigterm"])
def test_stop_signal_exits_cleanly(tmp_path, stop_signal):
    write_video(tmp_path / "clip.avi")
    proc, _ = run_cli(tmp_path, "-s", "clip.avi", "--loop")
    # Waits for the banner instead of probing the port, because a connection accepted during shutdown
    # triggers CPython gh-109564.
    assert proc.stdout is not None
    assert any("Press Ctrl+C" in line for line in proc.stdout), "the CLI exited before serving"
    proc.send_signal(stop_signal)
    _, err = proc.communicate(timeout=10)
    assert proc.returncode == 0, err
    assert "Traceback" not in err


def test_idle_cli_does_not_spin(tmp_path):
    write_video(tmp_path / "clip.avi", frames=15, fps=5)
    proc, port = run_cli(tmp_path, "-s", "clip.avi", "--loop", "--show-bandwidth")
    try:
        wait_for_port(port)
        process = psutil.Process(proc.pid)
        process.cpu_percent()
        time.sleep(2.0)
        cpu = process.cpu_percent()
    finally:
        proc.terminate()
        proc.communicate(timeout=10)
    assert cpu < 5.0, f"the CLI used {cpu:.1f}% CPU with nobody watching"


def test_streams_stop_in_parallel():
    class SlowToStop(ManagedStream):  # like a source stuck in a read; stop() waits for it
        def stop(self, timeout: float = 5.0) -> None:
            time.sleep(0.5)

    begin = time.perf_counter()
    _stop_all([SlowToStop(f"cam{i}", i) for i in range(3)])
    assert time.perf_counter() - begin < 1.2, "one stuck source must not delay the others' release"
