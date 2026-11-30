"""Exercise the TV skin with an isolated Kodi Omega profile under Xvfb."""

import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import time
import xml.etree.ElementTree as ET


PROFILE = Path.home() / ".kodi"
OUTPUT = Path("/tmp/cinema-qa")
CONTROL = "System.CurrentControlID"
MENU = "Container(9000).ListItem.Property(id)"
LINK = "Container(18250).ListItem.Label"
MOVIE = "Container(18210).ListItem.Label"
MEDIA = Path("/tmp/cinema-fixture")
TEST_ADDON = "plugin.video.cinema.fixture"


def rpc(method, **params):
    request = {"jsonrpc": "2.0", "id": 7, "method": method, "params": params}
    with socket.create_connection(("127.0.0.1", 9090), timeout=4) as channel:
        channel.sendall(json.dumps(request).encode() + b"\n")
        data = b""
        while True:
            chunk = channel.recv(16384)
            if not chunk:
                raise ConnectionError("Kodi closed its response")
            data += chunk
            try:
                reply, consumed = json.JSONDecoder().raw_decode(data.decode().lstrip())
            except (ValueError, UnicodeDecodeError):
                continue
            if reply.get("id") == 7:
                if "error" in reply:
                    raise RuntimeError(reply["error"])
                return reply["result"]
            data = data.decode().lstrip()[consumed:].encode()


def wait_label(label, expected, timeout=15):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            last = rpc("XBMC.GetInfoLabels", labels=[label])[label]
        except OSError as error:
            last = str(error)
        if last == expected:
            print(label, "=", last, flush=True)
            return
        time.sleep(0.25)
    raise RuntimeError(f"{label}: expected {expected!r}, last value {last!r}")


def capture(name):
    time.sleep(0.6)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "x11grab", "-draw_mouse", "0", "-video_size", "1280x720",
                    "-i", os.environ["DISPLAY"], "-frames:v", "1", "-q:v", "2",
                    "-update", "1", str(OUTPUT / (name + ".jpg"))], check=True)


def wait_window(window_id):
    deadline = time.monotonic() + 12
    while rpc("GUI.GetProperties", properties=["currentwindow"])["currentwindow"]["id"] != window_id:
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Window {window_id} did not open")
        time.sleep(0.1)


def test_addon_and_player():
    wait_label("Container(18260).ListItem.Label", "Cinema de teste")
    rpc("Input.Down")
    wait_label(CONTROL, "18250")
    rpc("Input.Down")
    wait_label(CONTROL, "18260")
    rpc("Input.Select")
    wait_window(10025)
    wait_label("Container.FolderPath", f"plugin://{TEST_ADDON}/")
    wait_label(CONTROL, "59")
    if rpc("XBMC.GetInfoLabels", labels=["ListItem.Label"])["ListItem.Label"] == "..":
        rpc("Input.Right")
    wait_label("ListItem.Label", "Sessão 01")
    wait_label("Control.GetLabel(18401)", "Sinopse da sessão 01.")
    rpc("Input.Down")
    wait_label("ListItem.Label", "Sessão 09")
    wait_label("Control.GetLabel(18401)", "Sinopse da sessão 09.")
    capture("video-addon")
    rpc("Player.Open", item={"file": str(MEDIA / "Depois da última sessão.mkv")})
    wait_window(12005)
    rpc("Input.ShowOSD")
    wait_window(12901)
    capture("player-controls")
    # The time readout is drawn by DialogSeekBar underneath the OSD buttons.
    # Catch a foreground background image obscuring the time during playback.
    time_label = subprocess.check_output([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(OUTPUT / "player-controls.jpg"),
        "-vf", "crop=220:35:530:662,format=gray", "-f", "rawvideo", "-"])
    assert sum(pixel > 150 for pixel in time_label) >= 80, "Playback time is obscured"
    rpc("Input.Back")
    wait_window(12005)
    rpc("Player.Stop", playerid=1)


def exercise(populated):
    label = "library" if populated else "empty"
    with (OUTPUT / (label + "-launcher.log")).open("w") as log:
        kodi = subprocess.Popen(["kodi", "--windowing=x11", "-fs"], stdout=log, stderr=log)
        try:
            wait_label(MENU, "cinema", 75)
            wait_label("Container(9000).ListItem.Label", "Início")
            wait_label(CONTROL, "9000")
            if populated:
                wait_label(MOVIE, "Depois da última sessão")
            rpc("Input.Down")
            wait_label(CONTROL, "18100")
            capture(label + "-home")
            rpc("Input.Down")
            if populated:
                wait_label(CONTROL, "18210")
                rpc("Input.Down")
                wait_label(CONTROL, "18230")
                rpc("Input.Right")
                wait_label("Container(18230).ListItem.Label", "Depois da última sessão")
                capture("library-catalogue")
                rpc("Input.Up")
                wait_label(CONTROL, "18210")
                rpc("Input.Up")
                wait_label(CONTROL, "18100")
                rpc("Input.Select")
                wait_label(CONTROL, "18210")
                rpc("Input.Down")
                wait_label(CONTROL, "18230")
                test_addon_and_player()
            else:
                wait_label(CONTROL, "18250")
                rpc("Input.Right")
                wait_label(LINK, "Fontes de vídeo")
                rpc("Input.Select")
                wait_window(10025)
                rpc("Input.Back")
                wait_label(MENU, "cinema")
        except Exception:
            capture(label + "-failure")
            raise
        finally:
            try:
                rpc("Application.Quit")
            except OSError:
                pass
            try:
                kodi.wait(timeout=15)
            except subprocess.TimeoutExpired:
                kodi.terminate()
                kodi.wait(timeout=5)
            logfile = PROFILE / "temp" / "kodi.log"
            if logfile.exists():
                shutil.copy2(logfile, OUTPUT / (label + "-kodi.log"))


def seed_test_library():
    database = next((PROFILE / "userdata" / "Database").glob("MyVideos*.db"))
    artwork = Path("/usr/share/kodi/addons/skin.estuary/extras/home-images")
    MEDIA.mkdir()
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-loop", "1",
                    "-framerate", "24", "-i", str(artwork / "movie.jpg"), "-t", "16",
                    "-vf", "scale=640:-2", "-c:v", "mpeg4", "-q:v", "5", "-threads", "2",
                    str(MEDIA / "Depois da última sessão.mkv")], check=True)
    with sqlite3.connect(database) as db:
        folder = db.execute("INSERT INTO path(strPath) VALUES('/tmp/cinema-fixture/')").lastrowid
        for index, (title, image, plot) in enumerate([
            ("Depois da última sessão", "movie.jpg", "A última sessão traz vida nova a um antigo cinema de bairro."),
            ("Ensaio de domingo", "music.jpg", "Um palco vazio, uma guitarra e a primeira nota de uma noite de ensaio."),
        ], start=1):
            file_id = db.execute("INSERT INTO files(idPath,strFilename,dateAdded) VALUES(?,?,?)",
                                 (folder, title + ".mkv", f"2025-03-0{index} 12:00:00")).lastrowid
            movie = db.execute("INSERT INTO movie(idFile,c00,c01,c11,premiered) VALUES(?,?,?,?,?)",
                               (file_id, title, plot, "5400", "2025-01-01")).lastrowid
            db.execute("INSERT INTO videoversion VALUES(?,?,'movie',0,40400)", (file_id, movie))
            for kind in ("fanart", "thumb"):
                db.execute("INSERT INTO art(media_id,media_type,type,url) VALUES(?,'movie',?,?)",
                           (movie, kind, str(artwork / image)))
            if index == 1:
                db.execute("INSERT INTO bookmark(idFile,timeInSeconds,totalTimeInSeconds,type) "
                           "VALUES(?,1200,5400,1)", (file_id,))


def install_fixture_addon():
    # The disposable runner treats this offline video plugin as a bundled add-on.
    addon = Path("/usr/share/kodi/addons") / TEST_ADDON
    addon.mkdir()
    (addon / "addon.xml").write_text(
        f'<addon id="{TEST_ADDON}" version="1.0.0" name="Cinema de teste" provider-name="Test">'
        '<requires><import addon="xbmc.python" version="3.0.0"/></requires>'
        '<extension point="xbmc.python.pluginsource" library="default.py">'
        '<provides>video</provides></extension></addon>')
    (addon / "default.py").write_text(
        'import sys\nimport xbmcgui\nimport xbmcplugin\n'
        'handle = int(sys.argv[1])\n'
        'xbmcplugin.setContent(handle, "movies")\n'
        'for index in range(1, 20):\n'
        '    number = f"{index:02}"\n'
        '    item = xbmcgui.ListItem("Sessão " + number)\n'
        '    item.getVideoInfoTag().setTitle("Sessão " + number)\n'
        '    item.getVideoInfoTag().setPlot("Sinopse da sessão " + number + ".")\n'
        '    image = "movie.jpg" if index % 2 else "music.jpg"\n'
        '    art = "/usr/share/kodi/addons/skin.estuary/extras/home-images/" + image\n'
        '    item.setArt({"poster": art, "fanart": art})\n'
        '    item.setProperty("IsPlayable", "true")\n'
        f'    xbmcplugin.addDirectoryItem(handle, {str(MEDIA / "Depois da última sessão.mkv")!r}, item, False)\n'
        'xbmcplugin.endOfDirectory(handle)\n')
    manifest = Path("/usr/share/kodi/system/addon-manifest.xml")
    tree = ET.parse(manifest)
    ET.SubElement(tree.getroot(), "addon").text = TEST_ADDON
    tree.write(manifest, encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    # Never seed or open a developer's existing profile.
    if Path.home() != Path("/tmp/cinema-home") or PROFILE.exists():
        raise RuntimeError("Use a fresh /tmp/cinema-home under Xvfb")
    userdata = PROFILE / "userdata"
    userdata.mkdir(parents=True)
    (userdata / "guisettings.xml").write_text(
        '<settings version="2"><setting id="locale.language">resource.language.pt_br</setting></settings>')
    (userdata / "advancedsettings.xml").write_text(
        "<advancedsettings><services><esenabled>true</esenabled></services>"
        "<screensaver><mode></mode></screensaver></advancedsettings>")
    exercise(populated=False)
    seed_test_library()
    install_fixture_addon()
    exercise(populated=True)
