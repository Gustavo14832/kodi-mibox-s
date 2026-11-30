"""Run on an isolated Android emulator after installing the compiled ARM APK."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time

from PIL import Image


ADDON = "plugin.video.cinema.previewtest"
DATA_DIR = "/sdcard/Download/cinema-qa"
PROFILE = DATA_DIR + "/.kodi"
OUTPUT = Path("/tmp/cinema-android-qa")
REQUESTS = []


def adb(*args):
    return subprocess.check_output(["adb", *args])


def rpc(method, **params):
    body = json.dumps({"jsonrpc": "2.0", "method": method, "id": 1, "params": params})
    with socket.create_connection(("127.0.0.1", 19090), timeout=4) as channel:
        channel.sendall(body.encode() + b"\n")
        buffer = b""
        decoder = json.JSONDecoder()
        while True:
            block = channel.recv(65536)
            if not block:
                raise ConnectionError("Kodi disconnected")
            buffer += block
            while buffer.strip():
                try:
                    message, length = decoder.raw_decode(buffer.lstrip().decode())
                except (ValueError, UnicodeDecodeError):
                    break
                buffer = buffer.lstrip().decode()[length:].encode()
                if message.get("id") == 1:
                    if "error" in message:
                        raise RuntimeError(message["error"])
                    return message["result"]


def until(check, description, seconds=15):
    end = time.monotonic() + seconds
    last = None
    while time.monotonic() < end:
        try:
            last = check()
            if last:
                print(description, flush=True)
                return
        except OSError as error:
            last = str(error)
        time.sleep(0.25)
    raise RuntimeError(f"{description} timed out ({last!r})")


def label(key):
    return rpc("XBMC.GetInfoLabels", labels=[key])[key]


def screenshot(name):
    data = adb("exec-out", "screencap", "-p")
    (OUTPUT / (name + ".png")).write_bytes(data)
    return Image.open(io.BytesIO(data)).convert("RGB")


def green_preview(image):
    w, h = image.size
    # The preview is on the right of the header, above the posters.
    pixels = image.crop((int(w * .68), int(h * .17), int(w * .90), int(h * .36))).resize((20, 12))
    return sum(g > 130 and g > r * 2 and g > b * 2 for r, g, b in pixels.getdata()) > 175


class FixtureServer(SimpleHTTPRequestHandler):
    def do_GET(self):
        REQUESTS.append((time.monotonic(), self.path))
        if self.path == "/live.m3u8":
            first = next(t for t, path in REQUESTS if path == "/live.m3u8")
            sequence = min(11, int((time.monotonic() - first) / 2))
            parts = [f"#EXTINF:2.000,\nlive{i}.ts" for i in range(sequence, sequence + 4)]
            playlist = (f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n"
                        f"#EXT-X-MEDIA-SEQUENCE:{sequence}\n" + "\n".join(parts) + "\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.apple.mpegurl")
            self.send_header("Content-Length", str(len(playlist)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(playlist)
            return
        super().do_GET()

    def log_message(self, *_):
        pass


def prepare_media(directory):
    movie = directory / "trailer.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=c=0x14e943:s=320x180:r=24", "-f", "lavfi", "-i",
                    "sine=frequency=640", "-t", "35", "-c:v", "libx264", "-threads", "2",
                    "-pix_fmt", "yuv420p", "-g", "24", "-c:a", "aac", "-movflags", "+faststart",
                    str(movie)], check=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(movie), "-c", "copy",
                    "-f", "hls", "-hls_time", "2", "-hls_list_size", "0", str(directory / "live.m3u8")],
                   check=True)


def prepare_kodi(directory):
    addon = directory / ADDON
    addon.mkdir()
    (addon / "addon.xml").write_text(
        f'<addon id="{ADDON}" version="1.0.0" name="Cinema QA" provider-name="QA">'
        '<requires><import addon="xbmc.python" version="3.0.0"/></requires>'
        '<extension point="xbmc.python.pluginsource" library="default.py">'
        '<provides>video</provides></extension></addon>')
    (addon / "default.py").write_text("""
import sys, xbmcgui, xbmcplugin
h = int(sys.argv[1])
base = 'http://127.0.0.1:18773/'
xbmcplugin.setContent(h, 'movies')
for title, target in [('A - Filme', 'trailer.mp4?feature'), ('B - Canal', 'live.m3u8'),
                      ('C - Pasta', None)]:
    item = xbmcgui.ListItem(title)
    item.getVideoInfoTag().setTitle(title)
    item.getVideoInfoTag().setPlot('Sinopse de ' + title)
    img = 'special://skin/extras/home-images/movie.jpg'
    item.setArt({'fanart': img, 'poster': img})
    if title.startswith('A'):
        item.getVideoInfoTag().setTrailer(base + 'trailer.mp4?preview')
    if title.startswith('B'):
        item.setProperty('inputstream', 'inputstream.adaptive')
    if target:
        item.setProperty('IsPlayable', 'true')
        item.setContentLookup(False)
        item.setMimeType('application/vnd.apple.mpegurl' if 'm3u8' in target else 'video/mp4')
    xbmcplugin.addDirectoryItem(h, base + target if target else sys.argv[0] + '?folder', item, not target)
xbmcplugin.endOfDirectory(h)
""")
    userdata = directory / "userdata"
    userdata.mkdir()
    (userdata / "advancedsettings.xml").write_text(
        '<advancedsettings><services><esenabled>true</esenabled></services></advancedsettings>')
    adb("shell", "mkdir", "-p", PROFILE + "/addons", PROFILE + "/userdata")
    # Use Kodi's supported external profile setting on the disposable emulator.
    environment = directory / "xbmc_env.properties"
    environment.write_text(f"xbmc.data={DATA_DIR}\n")
    adb("push", str(environment), "/sdcard/xbmc_env.properties")
    adb("push", str(addon), PROFILE + "/addons/")
    adb("push", str(userdata / "advancedsettings.xml"), PROFILE + "/userdata/")
    adb("forward", "tcp:19090", "tcp:9090")


def run_test():
    adb("shell", "am", "start", "-n", "org.xbmc.kodi/.Splash")
    launched = time.monotonic()
    def ready():
        if time.monotonic() - launched > 18 and not subprocess.run(
                ["adb", "shell", "pidof", "org.xbmc.kodi"], capture_output=True).stdout.strip():
            raise RuntimeError("Android closed Kodi before the gallery opened")
        return rpc("JSONRPC.Ping") == "pong"
    until(ready, "Kodi ready", 100)
    rpc("Addons.SetAddonEnabled", addonid=ADDON, enabled=True)
    rpc("GUI.ActivateWindow", window="videos", parameters=[f"plugin://{ADDON}/", "return"])
    until(lambda: label("System.CurrentControlID") == "59", "Gallery is the default view")
    if label("ListItem.Label") == "..":
        rpc("Input.Right")
    until(lambda: label("ListItem.Label") == "A - Filme", "Film focused")
    audio = rpc("Application.GetProperties", properties=["volume", "muted"])
    time.sleep(3)
    rpc("Input.Right")
    until(lambda: label("ListItem.Label") == "B - Canal", "Live item focused")
    time.sleep(2)
    rpc("Input.Left")
    until(lambda: label("ListItem.Label") == "A - Filme", "Focus returned to the film")
    start = time.monotonic()
    time.sleep(8.5)
    assert not REQUESTS, f"Media requested before dwell: {REQUESTS}"
    assert not green_preview(screenshot("01-before-preview"))
    until(lambda: green_preview(screenshot("02-film-preview")), "Silent trailer visible", 14)
    (OUTPUT / "audio-preview.txt").write_bytes(adb("shell", "dumpsys", "media.audio_flinger"))
    assert REQUESTS[0][0] - start >= 9.5 and "?preview" in REQUESTS[0][1], REQUESTS
    assert rpc("Player.GetActivePlayers") == []
    assert rpc("Application.GetProperties", properties=["volume", "muted"]) == audio
    rpc("Input.Right")
    until(lambda: not green_preview(screenshot("03-focus-changed")), "Trailer removed on focus change", 3)
    until(lambda: label("ListItem.Label") == "B - Canal", "Kodi stays open on the selected channel", 4)
    until(lambda: green_preview(screenshot("04-hls-preview")), "Direct HLS preview visible", 23)
    assert any("live.m3u8" in path for _, path in REQUESTS)
    rpc("Input.Select")
    until(lambda: rpc("GUI.GetProperties", properties=["currentwindow"])["currentwindow"]["id"] == 12005,
          "OK opens the normal Kodi player", 25)
    until(lambda: any(player["type"] == "video" for player in rpc("Player.GetActivePlayers")),
          "Kodi owns the full-screen video session")
    (OUTPUT / "audio-fullscreen.txt").write_bytes(adb("shell", "dumpsys", "media.audio_flinger"))
    assert rpc("Application.GetProperties", properties=["volume", "muted"]) == audio
    rpc("Player.Stop", playerid=1)
    until(lambda: label("System.CurrentControlID") == "59", "Normal playback returned to gallery", 12)
    rpc("Input.Right")
    until(lambda: label("ListItem.Label") == "C - Pasta", "Folder selected")
    before = len(REQUESTS)
    time.sleep(12)
    assert len(REQUESTS) == before and not green_preview(screenshot("05-no-source"))


def test_preview_surface():
    activity = "org.xbmc.kodi.previewqa/org.xbmc.kodi.PreviewSurfaceTest"
    def select(source=None):
        args = ["shell", "am", "start", "-W", "-n", activity]
        if source is not None:
            args += ["--es", "source", "http://127.0.0.1:18773/" + source]
        adb(*args)

    select()
    def landscape():
        width, height = screenshot("00-surface").size
        return width > height
    until(landscape, "Test activity is in landscape")
    select("trailer.mp4")
    until(lambda: green_preview(screenshot("01-trailer")), "Packaged player rendered the MP4 over the surface")
    assert any(path == "/trailer.mp4" for _, path in REQUESTS)
    select()
    until(lambda: not green_preview(screenshot("02-stopped")), "Dismiss restored the background", 4)
    select("live.m3u8")
    until(lambda: green_preview(screenshot("03-live")), "Packaged player rendered the live HLS", 18)
    assert any(path.endswith(".ts") for _, path in REQUESTS)
    until(lambda: not green_preview(screenshot("04-expired")), "A continuous live preview expires", 25)
    select("trailer.mp4")
    until(lambda: green_preview(screenshot("05-reopened")), "The decoder is reusable")
    adb("shell", "input", "keyevent", "3")
    until(lambda: not green_preview(screenshot("06-background")), "Backgrounding removes the preview", 4)


if __name__ == "__main__":
    surface_only = sys.argv[1:] == ["--surface-only"]
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        prepare_media(directory)
        adb("reverse", "tcp:18773", "tcp:18773")
        if not surface_only:
            prepare_kodi(directory)
        server = ThreadingHTTPServer(("127.0.0.1", 18773), partial(FixtureServer, directory=tmp))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            if surface_only:
                test_preview_surface()
            else:
                run_test()
        finally:
            (OUTPUT / "media-requests.json").write_text(json.dumps(REQUESTS))
            screenshot("last-screen")
            (OUTPUT / "logcat.txt").write_bytes(adb("logcat", "-b", "all", "-d"))
            (OUTPUT / "exit-info.txt").write_bytes(adb("shell", "dumpsys", "activity", "exit-info", "org.xbmc.kodi"))
            if not surface_only:
                subprocess.run(["adb", "pull", PROFILE + "/temp/kodi.log", str(OUTPUT / "kodi.log")])
            server.shutdown()
