#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Check the player and bundled inputstream library in the assembled APK."""

import argparse
import struct
import xml.etree.ElementTree as ET
from zipfile import ZipFile


def verify(apk, abi, app):
    architectures = {"armeabi-v7a": (1, 40), "arm64-v8a": (2, 183),
                     "x86": (1, 3), "x86_64": (2, 62)}
    elf_class, machine = architectures[abi]
    with ZipFile(apk) as archive:
        manifest = ET.fromstring(archive.read("assets/addons/inputstream.adaptive/addon.xml"))
        extension = manifest.find("extension[@point='kodi.inputstream']")
        if manifest.get("id") != "inputstream.adaptive" or extension is None:
            raise ValueError("InputStream Adaptive manifest is missing its playback extension")
        library = extension.get("library_android")
        if not library or "/" in library or not library.endswith(".so"):
            raise ValueError("Invalid Android library in InputStream Adaptive manifest")
        for name in (f"lib{app}.so", library):
            path = f"lib/{abi}/{name}"
            with archive.open(path) as source:
                header = source.read(20)
            if (len(header) != 20 or header[:4] != b"\x7fELF" or
                    header[4:6] != bytes([elf_class, 1]) or
                    struct.unpack_from("<HH", header, 16) != (3, machine)):
                raise ValueError(f"Wrong Android shared library for {abi}: {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk")
    parser.add_argument("abi")
    parser.add_argument("app")
    args = parser.parse_args()
    verify(args.apk, args.abi, args.app)
