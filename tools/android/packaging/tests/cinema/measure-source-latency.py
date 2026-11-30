"""Compare list publication, stream resolution and visible video on the same Android emulator."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

from PIL import Image

here = Path(__file__).resolve().parent
helpers = runpy.run_path(str(here.parent.parent / "test-preview-android.py"))
adb, rpc = helpers["adb"], helpers["rpc"]
addon = "plugin.video.cinema.sourcetest"
base = f"plugin://{addon}/"
out = Path("/tmp/cinema-sources")
media = out / "media"
clock = time.monotonic
requests = []
origins = {}


def poll(check, timeout=20, interval=.025):
    end = clock() + timeout
    while clock() < end:
        try:
            result = check()
            if result:
                return result
        except OSError:
            pass
        time.sleep(interval)
    raise RuntimeError(f"Timed out in {check!r}")


class Provider(SimpleHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        case = parse_qs(url.query).get("case", [""])[0]
        requests.append((clock(), case, url.path))
        if url.path == "/sources":
            time.sleep(.060)
            data = json.dumps([f"Fonte {i:02d} - 1080p" for i in range(1, 9)]).encode()
            content = "application/json"
        elif url.path == "/resolve":
            time.sleep(.080)
            data = json.dumps({"file": f"http://127.0.0.1:18773/green.mp4?case={case}"}).encode()
            content = "application/json"
        elif url.path == "/blue.m3u8":
            origin = origins.setdefault(case, clock())
            seq = min(35, int((clock() - origin) / 2))
            segments = "".join(f"#EXTINF:2.000,\nblue{i}.ts?case={case}\n" for i in range(seq, seq + 5))
            data = (f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n"
                    f"#EXT-X-MEDIA-SEQUENCE:{seq}\n" + segments).encode()
            content = "application/vnd.apple.mpegurl"
        else:
            return super().do_GET()
        self.send_response(200)
        self.send_header("Content-Type", content)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


def assets():
    media.mkdir(parents=True, exist_ok=True)
    if (media / "green.mp4").exists() and (media / "blue39.ts").exists():
        return
    for color, target in [("0x11ee22", "green.mp4"), ("0x182eed", "blue.m3u8")]:
        v = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
             f"color=c={color}:s=1920x1080:r=24", "-f", "lavfi", "-i", "sine=frequency=440",
             "-t", "84" if target.endswith("m3u8") else "16", "-c:v", "libx264", "-threads", "2",
             "-preset", "ultrafast", "-g", "48", "-sc_threshold", "0", "-pix_fmt", "yuv420p", "-c:a", "aac"]
        v += (["-f", "hls", "-hls_time", "2", "-hls_list_size", "0"] if target.endswith("m3u8")
              else ["-movflags", "+faststart"])
        subprocess.run(v + [str(media / target)], check=True)


def labels(*keys):
    return rpc("XBMC.GetInfoLabels", labels=list(keys))


def gallery(route):
    state = labels("System.CurrentControlID", "Container.FolderPath", "Container.NumItems")
    return (state["System.CurrentControlID"] == "59" and f"route={route}" in state["Container.FolderPath"]
            and int(state["Container.NumItems"] or 0) > 0)


def select_first(name):
    current = labels("ListItem.Label")["ListItem.Label"]
    if current == "..":
        rpc("Input.Right")
    poll(lambda: labels("ListItem.Label")["ListItem.Label"] == name)


def shows(color):
    image = Image.open(io.BytesIO(adb("exec-out", "screencap", "-p"))).convert("RGB")
    w, h = image.size
    if w < h:
        return False
    samples = image.crop((w // 4, h // 4, w * 3 // 4, h * 3 // 4)).resize((12, 10))
    return sum((g > 140 and g > 2 * r and g > 2 * b) if color == "green" else
               (b > 140 and b > 2 * r and b > 2 * g) for r, g, b in samples.getdata()) > 92


def active():
    return rpc("Player.GetActivePlayers")


def stop():
    for player in active():
        rpc("Player.Stop", playerid=player["playerid"])
    poll(lambda: not active())


def prepare(block):
    local = out / block
    local.mkdir(parents=True, exist_ok=True)
    profile = f"/sdcard/Download/cinema-sources-{block}"
    directory = local / addon
    directory.mkdir(exist_ok=True)
    (directory / "addon.xml").write_text(
        f'<addon id="{addon}" version="1.0.0" name="Sources QA" provider-name="QA">'
        '<requires><import addon="xbmc.python" version="3.0.0"/></requires>'
        '<extension point="xbmc.python.pluginsource" library="default.py"><provides>video</provides>'
        '</extension></addon>')
    shutil.copyfile(here / "source-latency-addon.py", directory / "default.py")
    settings = local / "advancedsettings.xml"
    settings.write_text('<advancedsettings><services><esenabled>true</esenabled></services>'
                        '<screensaver><mode></mode></screensaver></advancedsettings>')
    envfile = local / "xbmc_env.properties"
    envfile.write_text(f"xbmc.data={profile}\n")
    adb("shell", "mkdir", "-p", profile + "/.kodi/addons", profile + "/.kodi/userdata")
    adb("push", str(envfile), "/sdcard/xbmc_env.properties")
    adb("push", str(directory), profile + "/.kodi/addons/")
    adb("push", str(settings), profile + "/.kodi/userdata/")
    adb("reverse", "tcp:18773", "tcp:18773")
    adb("forward", "tcp:19090", "tcp:9090")
    adb("shell", "am", "start", "-n", "org.xbmc.kodi/.Splash")
    poll(lambda: rpc("JSONRPC.Ping") == "pong", timeout=100, interval=.25)
    rpc("Addons.SetAddonEnabled", addonid=addon, enabled=True)
    return profile


def measure(case, background):
    stop()
    if background:
        rpc("Player.Open", item={"file": f"http://127.0.0.1:18773/blue.m3u8?case={case}"})
        poll(lambda: shows("blue"), timeout=30)
    rpc("GUI.ActivateWindow", window="videos", parameters=[base + "?route=home&case=" + case, "return"])
    poll(lambda: gallery("home"))
    select_first("Filme de teste")
    assert bool(active()) == background
    start = clock()
    rpc("Input.Select")
    poll(lambda: gallery("sources"))
    listed = clock()
    select_first("Fonte 01 - 1080p")
    assert bool(active()) == background
    select = clock()
    rpc("Input.Select")
    poll(lambda: shows("green"), timeout=30)
    visible = clock()
    assert active()
    def first(path):
        return next(t for t, name, p in requests if name == case and p == path)
    def ms(val):
        return round(val * 1000, 1)
    return {"case": case, "background": background, "list_ms": ms(listed - start),
            "click_to_providers_ms": ms(first("/sources") - start),
            "choose_to_resolver_ms": ms(first("/resolve") - select),
            "choose_to_media_ms": ms(first("/green.mp4") - select), "choose_to_screen_ms": ms(visible - select)}


if __name__ == "__main__":
    block = sys.argv[1]
    assets()
    server = ThreadingHTTPServer(("127.0.0.1", 18773), partial(Provider, directory=str(media)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    result = []
    try:
        profile = prepare(block)
        for iteration in range(4):
            for background in ((False, True) if iteration % 2 == 0 else (True, False)):
                case = f"{block}-{iteration}-{int(background)}"
                sample = measure(case, background)
                sample["warmup"] = iteration == 0
                result.append(sample)
                (out / block / "timings.json").write_text(json.dumps(result, indent=2))
                print(json.dumps(sample), flush=True)
    finally:
        folder = out / block
        folder.mkdir(exist_ok=True)
        (folder / "last.png").write_bytes(adb("exec-out", "screencap", "-p"))
        (folder / "requests.json").write_text(json.dumps(requests))
        adb("pull", f"/sdcard/Download/cinema-sources-{block}/.kodi/temp/kodi.log", str(folder / "kodi.log"))
        server.shutdown()
