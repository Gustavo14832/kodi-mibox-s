"""Exercise the TV skin with an isolated Kodi Omega profile under Xvfb."""

import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import time


PROFILE = Path.home() / ".kodi"
OUTPUT = Path("/tmp/cinema-qa")
CONTROL = "System.CurrentControlID"
MENU = "Container(9000).ListItem.Property(id)"
LINK = "Container(18250).ListItem.Label"
MOVIE = "Container(18210).ListItem.Label"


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
            else:
                wait_label(CONTROL, "18250")
                rpc("Input.Right")
                wait_label(LINK, "Fontes de vídeo")
                rpc("Input.Select")
                deadline = time.monotonic() + 10
                while rpc("GUI.GetProperties", properties=["currentwindow"])["currentwindow"]["id"] != 10025:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Video sources did not open")
                    time.sleep(0.1)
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
    exercise(populated=True)
