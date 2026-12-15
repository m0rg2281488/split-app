"""Build Сплит.exe: small launcher + zip of the folder build at the end.

The launcher packs the program once into %LOCALAPPDATA%\\Split\\app-<version>
and then starts that copy in about a second.

Usage: python build_wrapper.py
Needs: dist-fast/Сплит/ from "Сплит-папка.spec", launcher.cs, csc.exe.
"""
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.abspath(__file__))
CSC = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
TMP = tempfile.gettempdir()


def version():
    text = open(os.path.join(ROOT, "server.py"), encoding="utf-8").read()
    return re.search(r'VERSION = "([^"]+)"', text).group(1)


def main():
    ver = version()
    launcher = os.path.join(TMP, "split_launcher.exe")
    subprocess.run([
        CSC, "/nologo", "/codepage:65001", "/target:exe", "/optimize+",
        "/out:" + launcher,
        "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
        os.path.join(ROOT, "launcher.cs"),
    ], check=True)

    payload = os.path.join(TMP, "split_payload.zip")
    if "--reuse" in sys.argv and os.path.exists(payload):
        pass
    else:
        if os.path.exists(payload):
            os.remove(payload)
        shutil.make_archive(os.path.splitext(payload)[0], "zip", os.path.join(ROOT, "dist-fast"))

    os.makedirs(os.path.join(ROOT, "dist"), exist_ok=True)
    out = os.path.join(ROOT, "dist", "Сплит.exe")
    vb = ver.encode("utf-8")
    with open(out, "wb") as dst:
        with open(launcher, "rb") as f:
            shutil.copyfileobj(f, dst)
        start = dst.tell()
        with open(payload, "rb") as f:
            shutil.copyfileobj(f, dst, 1 << 20)
        size = dst.tell() - start
        dst.write(struct.pack("<q", size))
        dst.write(vb)
        dst.write(struct.pack("<i", len(vb)))
        dst.write(b"SPLITPAY")
    print("built", out, os.path.getsize(out), "bytes, version", ver)


if __name__ == "__main__":
    main()
