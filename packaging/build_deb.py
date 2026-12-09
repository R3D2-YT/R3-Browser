#!/usr/bin/env python3
"""build_deb.py STAGE_DIR OUT_DIR — build an _all.deb from a staged install
(DESTDIR=STAGE PREFIX=/usr ./install.sh) without needing dpkg."""
import hashlib
import io
import json
import os
import sys
import tarfile
import time

stage, out = sys.argv[1], sys.argv[2]
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
meta = json.load(open(os.path.join(root, "src", "app.json")))
version = open(os.path.join(root, "src", "VERSION")).read().strip()
now = int(os.environ.get("SOURCE_DATE_EPOCH", time.time()))


def norm(ti: tarfile.TarInfo) -> tarfile.TarInfo:
    ti.uid = ti.gid = 0
    ti.uname = ti.gname = "root"
    ti.mtime = now
    return ti


size = 0
md5 = []
for d, _dirs, files in os.walk(stage):
    for f in sorted(files):
        p = os.path.join(d, f)
        rel = os.path.relpath(p, stage)
        if os.path.islink(p):
            continue
        size += os.path.getsize(p)
        md5.append(f"{hashlib.md5(open(p, 'rb').read()).hexdigest()}  {rel}\n")

control = (
    f"Package: {meta['id']}\n"
    f"Version: {version}\n"
    "Architecture: all\n"
    "Maintainer: R3D2-YT <https://github.com/R3D2-YT>\n"
    f"Installed-Size: {max(1, size // 1024)}\n"
    f"Depends: {meta['deb_depends']}\n"
    "Section: utils\n"
    "Priority: optional\n"
    f"Homepage: https://github.com/{meta['repo']}\n"
    f"Description: {meta['summary']}\n"
    f" {meta['description']}\n"
)


def tar_bytes(add) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.GNU_FORMAT) as tf:
        add(tf)
    return buf.getvalue()


def add_control(tf):
    for name, text, mode in (("control", control, 0o644), ("md5sums", "".join(md5), 0o644),
                             ("postinst", "#!/bin/sh\nset -e\ncommand -v update-desktop-database >/dev/null && update-desktop-database -q || true\ncommand -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t /usr/share/icons/hicolor || true\n", 0o755)):
        data = text.encode()
        ti = norm(tarfile.TarInfo("./" + name))
        ti.size, ti.mode = len(data), mode
        tf.addfile(ti, io.BytesIO(data))


def add_data(tf):
    tf.add(stage, arcname=".", filter=norm)


members = [("debian-binary", b"2.0\n"),
           ("control.tar.gz", tar_bytes(add_control)),
           ("data.tar.gz", tar_bytes(add_data))]

path = os.path.join(out, f"{meta['id']}_{version}_all.deb")
with open(path, "wb") as f:
    f.write(b"!<arch>\n")
    for name, data in members:
        f.write(f"{name:<16}{now:<12}{0:<6}{0:<6}{'100644':<8}{len(data):<10}`\n".encode())
        f.write(data)
        if len(data) % 2:
            f.write(b"\n")
print(path)
