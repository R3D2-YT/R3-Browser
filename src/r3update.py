#!/usr/bin/env python3
"""r3update: self-updates for the R3 apps (R3 Browser, R3 Archive, R3 Mail).

The newest version is the latest GitHub release of the app's repository
(tags such as v1.2.0; pre-releases are ignored). How an update is applied
depends on how the app was installed:

* package (pacman / apt / dnf): if the package manager already offers the
  new version, the app says so. Otherwise the release's .pkg.tar.zst or .deb
  is downloaded, checked against GitHub's SHA-256 and installed with
  `pkexec <package manager>`. The package manager asks for a password.
* user (./install.sh into ~/.local): the release tarball is checked,
  unpacked and its install.sh is run again for the same prefix.
* system (sudo ./install.sh --system): as for "user", with pkexec.
* source (a git checkout): the app tells you to run `git pull`.

This file is identical in every R3 app. Each app has an app.json next to it:
    {"id": "r3-archive", "name": "R3 Archive", "repo": "R3D2-YT/R3-Archive",
     "package": "r3-archive"}
and a VERSION file.

Command line:
    r3update.py [--app-dir DIR] check     print what is available
    r3update.py [--app-dir DIR] apply     install the update (asks first on a tty)
    r3update.py [--app-dir DIR] notify    background check; GTK prompt if newer
    r3update.py [--app-dir DIR] deps      list missing dependencies (exit 1 if any)

app.json may also list "requires": [{"import": "libarchive"} or
{"gi": "WebKit", "version": "6.0"}, plus package names per package manager:
"pacman", "apt", "dnf", and "optional": true for features that degrade
gracefully]. install.sh and the apps use it to explain what is missing.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

API = os.environ.get("R3_UPDATE_API") or "https://api.github.com"  # tests point this elsewhere
CHECK_INTERVAL = 24 * 3600
HERE = os.path.dirname(os.path.abspath(__file__))

KIND = {  # package manager -> (asset suffix, magic bytes, description)
    "pacman": ("-any.pkg.tar.zst", (b"\x28\xb5\x2f\xfd",), "pacman package"),
    "apt": ("_all.deb", (b"!<arch>\n",), "Debian package"),
    "tarball": (".tar.gz", (b"\x1f\x8b",), "source archive"),
}


def version_tuple(tag: str):
    m = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?", str(tag).strip())
    return tuple(int(x or 0) for x in m.groups()) if m else None


def _run(cmd, **kw):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=kw.pop("timeout", 30), **kw)
    except (OSError, subprocess.SubprocessError):
        return None


def package_manager() -> str:
    for pm, probe in (("pacman", "pacman"), ("apt", "dpkg-query"), ("dnf", "rpm")):
        if shutil.which(probe):
            return pm
    return ""


# ---------------------------------------------------------------- dependencies

INSTALL_CMD = {"pacman": "sudo pacman -S --needed", "apt": "sudo apt install", "dnf": "sudo dnf install"}


def _dep_present(dep: dict) -> bool:
    import importlib
    if "gi" in dep:
        try:
            import gi
            if dep.get("version"):
                gi.require_version(dep["gi"], dep["version"])
            importlib.import_module("gi.repository." + dep["gi"])
            return True
        except (ImportError, ValueError):
            return False
    try:
        importlib.import_module(dep["import"])
        return True
    except ImportError:
        return False


def missing_deps(app_dir: str = HERE, optional: bool = True) -> list:
    """Dependencies from app.json's "requires" that cannot be imported."""
    try:
        with open(os.path.join(app_dir, "app.json")) as f:
            reqs = json.load(f).get("requires", [])
    except (OSError, ValueError):
        return []
    return [d for d in reqs if (optional or not d.get("optional")) and not _dep_present(d)]


def deps_message(missing: list) -> str:
    """Human-readable explanation with the install command for this system."""
    if not missing:
        return ""
    pm = package_manager()
    names = [d.get(pm) for d in missing]
    lines = []
    for d in missing:
        what = d.get("gi") and f"{d['gi']} {d.get('version', '')}".strip() or d.get("import")
        note = f" ({d['why']})" if d.get("why") else ""
        lines.append(f"  - {what}{note}")
    msg = "Missing dependencies:\n" + "\n".join(lines)
    if pm in INSTALL_CMD and all(names):
        msg += "\n\nInstall them with:\n  " + INSTALL_CMD[pm] + " " + " ".join(dict.fromkeys(names))
    else:
        alt = sorted({d.get("pacman", "") for d in missing} - {""})
        if alt:
            msg += "\n\nOn Arch Linux the packages are: " + " ".join(alt)
    return msg


def require_deps(app_dir: str = HERE, app_name: str = "") -> None:
    """Exit with a clear message (a dialog when GTK works) if a required dependency is missing."""
    missing = missing_deps(app_dir, optional=False)
    if not missing:
        return
    msg = deps_message(missing)
    print(f"{app_name}: {msg}", file=sys.stderr)
    try:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw
        app = Adw.Application(application_id=None)

        def activate(app):
            app.hold()  # no main window; keep running while the dialog is open
            dlg = Adw.AlertDialog(heading=f"{app_name or 'This app'} cannot start", body=msg)
            dlg.add_response("close", "Close")
            dlg.connect("response", lambda *_: app.quit())
            dlg.connect("closed", lambda *_: app.quit())
            dlg.present(None)

        app.connect("activate", activate)
        app.run([])
    except (ImportError, ValueError):
        if shutil.which("notify-send"):
            subprocess.run(["notify-send", "-u", "critical", f"{app_name} cannot start", msg])
    sys.exit(1)


@dataclass
class UpdateInfo:
    current: str
    latest: str = ""
    newer: bool = False
    can_apply: bool = False
    why: str = ""
    notes: str = ""
    url: str = ""
    how: str = ""
    kind: str = ""
    asset: dict = field(default_factory=dict)


class Updater:
    def __init__(self, app_dir: str = HERE):
        self.app_dir = os.path.realpath(app_dir)
        with open(os.path.join(self.app_dir, "app.json")) as f:
            meta = json.load(f)
        self.id = meta["id"]
        self.name = meta["name"]
        self.repo = meta["repo"]
        self.package = meta.get("package", self.id)
        with open(os.path.join(self.app_dir, "VERSION")) as f:
            self.version = f.read().strip()
        cache = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
        conf = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        self.cache_dir = os.path.join(cache, self.id, "update")
        self.state_file = os.path.join(self.cache_dir, "state.json")
        self.settings_file = os.path.join(conf, self.id, "updates.json")

    # ------------------------------------------------------------ settings
    @property
    def auto_check(self) -> bool:
        if os.environ.get("R3_NO_UPDATE_CHECK") == "1":
            return False
        try:
            with open(self.settings_file) as f:
                return bool(json.load(f).get("auto_check", True))
        except (OSError, ValueError):
            return True

    @auto_check.setter
    def auto_check(self, on: bool):
        os.makedirs(os.path.dirname(self.settings_file), exist_ok=True)
        with open(self.settings_file, "w") as f:
            json.dump({"auto_check": bool(on)}, f)

    def due(self) -> bool:
        """True if an automatic check should run now (at most once a day)."""
        if not self.auto_check:
            return False
        try:
            with open(self.state_file) as f:
                return time.time() - json.load(f).get("checked", 0) > CHECK_INTERVAL
        except (OSError, ValueError):
            return True

    def _mark_checked(self, latest: str):
        os.makedirs(self.cache_dir, exist_ok=True)
        with open(self.state_file, "w") as f:
            json.dump({"checked": time.time(), "latest": latest}, f)

    # ------------------------------------------------------------ install method
    def owner(self) -> str:
        path = os.path.join(self.app_dir, "VERSION")
        pm = package_manager()
        cmd = {"pacman": ["pacman", "-Qqo", path], "apt": ["dpkg-query", "-S", path],
               "dnf": ["rpm", "-qf", "--qf", "%{NAME}\n", path]}.get(pm)
        r = _run(cmd) if cmd else None
        if not r or r.returncode != 0:
            return ""
        name = r.stdout.split(":")[0].strip() if pm == "apt" else r.stdout.strip()
        return name if re.fullmatch(r"[\w.+\-]+", name) else ""

    def how(self) -> str:
        """package | source | user | system"""
        if os.path.isdir(os.path.join(os.path.dirname(self.app_dir), ".git")):
            return "source"
        if self.owner():
            return "package"
        home = os.path.realpath(os.path.expanduser("~")) + os.sep
        if self.app_dir.startswith(home) and os.access(self.app_dir, os.W_OK):
            return "user"
        return "system"

    def prefix(self) -> str:
        # app_dir is PREFIX/lib/<id>
        return os.path.dirname(os.path.dirname(self.app_dir))

    def _repo_has(self, latest: tuple) -> bool:
        """Does the package manager's own repo already offer this version?"""
        pm = package_manager()
        if pm == "pacman":
            r = _run(["pacman", "-Si", self.package])
            m = re.search(r"^Version\s*:\s*([\d.]+)", r.stdout, re.M) if r and r.returncode == 0 else None
        elif pm == "apt":
            r = _run(["apt-cache", "policy", self.package])
            m = re.search(r"Candidate:\s*([\d.]+)", r.stdout) if r and r.returncode == 0 else None
        else:
            return False
        v = version_tuple(m.group(1)) if m else None
        return bool(v and v >= latest)

    # ------------------------------------------------------------ check
    def latest_release(self):
        req = urllib.request.Request(
            f"{API}/repos/{self.repo}/releases/latest",
            headers={"User-Agent": f"{self.id}/{self.version}", "Accept": "application/vnd.github+json"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise RuntimeError(f"GitHub answered with an error ({e.code}).") from e
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise RuntimeError(f"Could not reach GitHub ({getattr(e, 'reason', e)}).") from e

    def check(self) -> UpdateInfo:
        """Look for a newer release. Never raises: problems end up in .why"""
        info = UpdateInfo(current=self.version, how=self.how())
        try:
            rel = self.latest_release()
        except RuntimeError as e:
            info.why = str(e)
            return info
        if not rel or not version_tuple(rel.get("tag_name", "")):
            info.why = f"No version of {self.name} has been published yet."
            return info
        new = version_tuple(rel["tag_name"])
        info.latest = "%d.%d.%d" % new
        info.notes = str(rel.get("body") or "")[:2000]
        info.url = str(rel.get("html_url") or "")
        self._mark_checked(info.latest)
        if new <= (version_tuple(self.version) or (0, 0, 0)):
            return info
        info.newer = True

        if info.how == "source":
            info.why = f"This copy runs from a git checkout. Run `git pull` in {os.path.dirname(self.app_dir)}."
            return info
        if info.how == "package":
            if self._repo_has(new):
                info.why = "Your package manager already offers this update. Update your system to get it."
                return info
            kind = package_manager()
            if kind not in ("pacman", "apt"):
                info.why = f"Download the new version from {info.url}"
                return info
        else:
            kind = "tarball"
        suffix = KIND[kind][0]
        asset = next((a for a in rel.get("assets") or []
                      if a.get("name", "").startswith(self.id) and a["name"].endswith(suffix)), None)
        if not asset:
            info.why = f"This release has no {KIND[kind][2]} for this computer. See {info.url}"
            return info
        if (info.how == "system" or kind != "tarball") and not shutil.which("pkexec"):
            info.why = "Installing needs administrator rights, but pkexec (polkit) is missing."
            return info
        info.kind = kind
        info.asset = {"name": asset["name"], "url": asset["browser_download_url"],
                      "size": int(asset.get("size") or 0), "digest": str(asset.get("digest") or "")}
        info.can_apply = True
        return info

    # ------------------------------------------------------------ apply
    def _download(self, asset: dict, magic: tuple, log) -> str:
        os.makedirs(self.cache_dir, exist_ok=True)
        path = os.path.join(self.cache_dir, re.sub(r"[^\w.+\-]", "_", asset["name"]))
        log(f"Downloading {asset['url']}\n")
        req = urllib.request.Request(asset["url"], headers={"User-Agent": f"{self.id}/{self.version}"})
        h = hashlib.sha256()
        size = 0
        with urllib.request.urlopen(req, timeout=60) as r, open(path + ".part", "wb") as f:
            while chunk := r.read(1 << 16):
                f.write(chunk)
                h.update(chunk)
                size += len(chunk)
                if size > 512 * 1024 * 1024:
                    raise RuntimeError("The download is unexpectedly large.")
        if asset["size"] and size != asset["size"]:
            raise RuntimeError("The download is incomplete.")
        want = asset["digest"].removeprefix("sha256:").lower()
        if not want:
            raise RuntimeError("GitHub did not publish a checksum for this file, so it cannot be verified.")
        if h.hexdigest() != want:
            raise RuntimeError("The download failed its checksum check.")
        with open(path + ".part", "rb") as f:
            if not any(f.read(8).startswith(m) for m in magic):
                raise RuntimeError("The download is not the expected kind of file.")
        os.replace(path + ".part", path)
        os.chmod(path, 0o644)
        log("Checksum OK.\n")
        return path

    @staticmethod
    def _safe_extract(tf: tarfile.TarFile, dest: str):
        root = os.path.realpath(dest)
        for m in tf.getmembers():
            p = os.path.realpath(os.path.join(dest, m.name))
            if not (m.isfile() or m.isdir()) or not (p == root or p.startswith(root + os.sep)):
                raise RuntimeError(f"The archive holds an unexpected entry ({m.name[:80]}).")
        for m in tf.getmembers():
            try:
                tf.extract(m, dest, set_attrs=False, filter="data")
            except TypeError:  # Python without extraction filters
                tf.extract(m, dest, set_attrs=False)

    def apply(self, info: UpdateInfo, log=lambda s: sys.stderr.write(s)) -> bool:
        if not info.can_apply:
            raise RuntimeError(info.why or "There is no update to install.")
        path = self._download(info.asset, KIND[info.kind][1], log)
        if info.kind == "tarball":
            tmp = tempfile.mkdtemp(prefix=f"{self.id}-update-")
            try:
                with tarfile.open(path) as tf:
                    self._safe_extract(tf, tmp)
                src = next((os.path.join(tmp, d) for d in os.listdir(tmp)
                            if os.path.isfile(os.path.join(tmp, d, "install.sh"))), None)
                if not src:
                    raise RuntimeError("The archive has no install.sh.")
                cmd = ["env", f"PREFIX={self.prefix()}", "sh", "install.sh"]
                if info.how == "system":
                    cmd = ["pkexec"] + cmd
                r = subprocess.run(cmd, cwd=src, capture_output=True, text=True)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        else:
            cmd = {"pacman": ["pkexec", "pacman", "-U", "--noconfirm", path],
                   "apt": ["pkexec", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", path]}[info.kind]
            r = subprocess.run(cmd, capture_output=True, text=True)
        log(r.stdout + r.stderr)
        if r.returncode != 0:
            raise RuntimeError("Installing the update failed or was cancelled.")
        log(f"{self.name} {info.latest} is installed. Restart {self.name} to use it.\n")
        return True


# ===================================================================== GTK helpers
def install_window_actions(window, toast_overlay, app_dir: str = HERE):
    """Add update support to an Adw.ApplicationWindow:

    * win.check-updates      menu action: "Check for Updates"
    * win.auto-update        stateful toggle: "Check for updates automatically"
    * an automatic check at start-up (at most once a day) that shows a toast
      with an "Update" button when a new release is out.
    Returns the Updater.
    """
    import threading

    import gi
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gio, GLib

    up = Updater(app_dir)

    def toast(text, button=None, cb=None, timeout=5):
        t = Adw.Toast(title=text, timeout=timeout)
        if button:
            t.set_button_label(button)
            t.connect("button-clicked", lambda *_: cb())
        toast_overlay.add_toast(t)

    def apply(info):
        toast(f"Downloading {up.name} {info.latest}…", timeout=3)

        def work():
            try:
                up.apply(info, log=lambda s: None)
                GLib.idle_add(toast, f"{up.name} {info.latest} is installed. Restart to use it.", None, None, 0)
            except Exception as e:  # noqa: BLE001
                GLib.idle_add(toast, f"Update failed: {e}", None, None, 8)

        threading.Thread(target=work, daemon=True).start()

    def checked(info, manual):
        if info.newer and info.can_apply:
            toast(f"{up.name} {info.latest} is available", "Update", lambda: apply(info), 0)
        elif info.newer:
            toast(f"{up.name} {info.latest} is available. {info.why}", timeout=10)
        elif manual:
            toast(info.why or f"{up.name} is up to date ({info.current}).")

    def check(manual):
        def work():
            info = up.check()
            GLib.idle_add(checked, info, manual)
        threading.Thread(target=work, daemon=True).start()

    act = Gio.SimpleAction.new("check-updates", None)
    act.connect("activate", lambda *_: check(True))
    window.add_action(act)

    auto = Gio.SimpleAction.new_stateful("auto-update", None, GLib.Variant.new_boolean(up.auto_check))

    def toggle(a, _p):
        on = not a.get_state().get_boolean()
        a.set_state(GLib.Variant.new_boolean(on))
        up.auto_check = on

    auto.connect("activate", toggle)
    window.add_action(auto)

    if up.due():
        GLib.timeout_add_seconds(3, lambda: check(False) or False)
    return up


def gtk_prompt(up: Updater, info: UpdateInfo):
    """Small stand-alone window offering the update (used by R3 Browser)."""
    import threading

    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, GLib

    app = Adw.Application(application_id=f"org.r3os.{up.id.replace('-', '_')}.Updater")

    def activate(a):
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        dlg = Adw.AlertDialog(heading=f"{up.name} {info.latest} is available",
                              body=(f"You have version {info.current}.\n\n{info.notes[:600]}" if info.can_apply
                                    else f"You have version {info.current}.\n\n{info.why}"))
        dlg.add_response("later", "Later")
        dlg.add_response("never", "Don't check automatically")
        if info.can_apply:
            dlg.add_response("update", "Update")
            dlg.set_response_appearance("update", Adw.ResponseAppearance.SUGGESTED)
            dlg.set_default_response("update")
        a.hold()

        def done(_d, resp):
            if resp == "never":
                up.auto_check = False
            if resp != "update":
                a.release()
                return

            def work():
                try:
                    up.apply(info, log=lambda s: None)
                    msg = (f"{up.name} {info.latest} is installed.", f"Restart {up.name} to use it.")
                except Exception as e:  # noqa: BLE001
                    msg = ("Update failed", str(e))
                GLib.idle_add(show_result, *msg)

            threading.Thread(target=work, daemon=True).start()

        def show_result(head, body):
            res = Adw.AlertDialog(heading=head, body=body)
            res.add_response("ok", "OK")
            res.connect("response", lambda *_: a.release())
            res.present(None)

        dlg.connect("response", done)
        dlg.present(None)

    app.connect("activate", activate)
    app.run([])


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(description="Check for and install updates of an R3 app.")
    p.add_argument("--app-dir", default=HERE)
    p.add_argument("command", choices=["check", "apply", "notify", "deps"])
    p.add_argument("--force", action="store_true", help="check even if a check ran recently")
    a = p.parse_args(argv)
    if a.command == "deps":
        missing = missing_deps(a.app_dir)
        print(deps_message(missing) or "All dependencies are installed.")
        return 1 if any(not d.get("optional") for d in missing) else 0
    up = Updater(a.app_dir)

    if a.command == "notify":
        if not (a.force or up.due()):
            return 0
        info = up.check()
        if info.newer:
            try:
                gtk_prompt(up, info)
            except (ImportError, ValueError):
                if shutil.which("notify-send"):
                    subprocess.run(["notify-send", "-a", up.name, "-i", up.id,
                                    f"{up.name} {info.latest} is available", info.url])
        return 0

    info = up.check()
    print(f"{up.name}: installed {info.current}, latest {info.latest or 'unknown'} (installed {info.how})")
    if info.why:
        print(info.why)
    if a.command == "check" or not info.newer:
        return 0
    if not info.can_apply:
        return 1
    if sys.stdin.isatty() and input(f"Install {info.latest}? [y/N] ").strip().lower() not in ("y", "yes"):
        return 1
    try:
        up.apply(info, log=lambda s: print(s, end=""))
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
