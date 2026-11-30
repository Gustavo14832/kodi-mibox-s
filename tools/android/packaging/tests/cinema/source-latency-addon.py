"""Controlled provider for two remote-control clicks, on a disposable Kodi profile."""
import json
import sys
from urllib.parse import parse_qs, urlencode
from urllib.request import urlopen

import xbmcgui
import xbmcplugin

base = sys.argv[0]
handle = int(sys.argv[1])
args = parse_qs(sys.argv[2].lstrip("?"))
case = args.get("case", ["startup"])[0]
route = args.get("route", ["home"])[0]
service = "http://127.0.0.1:18773/"


def path(route, **kwargs):
    return base + "?" + urlencode(dict(route=route, case=case, **kwargs))


if route == "play":
    with urlopen(service + "resolve?case=" + case, timeout=5) as response:
        video = json.load(response)["file"]
    chosen = xbmcgui.ListItem(path=video)
    chosen.setMimeType("video/mp4")
    chosen.setContentLookup(False)
    xbmcplugin.setResolvedUrl(handle, True, chosen)
elif route == "sources":
    with urlopen(service + "sources?case=" + case, timeout=5) as response:
        choices = json.load(response)
    items = []
    for i, name in enumerate(choices):
        source = xbmcgui.ListItem(label=name)
        source.getVideoInfoTag().setTitle(name)
        source.setProperty("IsPlayable", "true")
        items.append((path("play", source=i), source, False))
    xbmcplugin.addDirectoryItems(handle, items)
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)
else:
    title = xbmcgui.ListItem(label="Filme de teste")
    title.getVideoInfoTag().setTitle("Filme de teste")
    xbmcplugin.addDirectoryItem(handle, path("sources"), title, True)
    xbmcplugin.endOfDirectory(handle, cacheToDisc=False)
