# R3 Browser

> **AI Disclosure!**
>
> This program was created with the help of AI (Anthropic's Claude). I know not
> everyone is OK with AI-written programs, and I have no problem with that.
> Please read the code before you trust it with anything important, and report
> anything that looks wrong.

A web browser built on **Mozilla Firefox**. R3 Browser runs the Firefox
your distribution provides with:

- a **black, grey and electric green** theme for the toolbar, tabs, menus and `about:` pages
- a matching start page
- **privacy defaults:** no telemetry, no studies, no sponsored tiles or stories
- **its own profile** (`~/.local/share/r3-browser/default`), so your normal
  Firefox profile is never touched

Because it *is* Firefox, **every Firefox add-on, extension and theme works**,
and Firefox gets its security updates from your distribution as usual. R3
Browser updates only its own launcher and theme.

The defaults are written once, when the profile is first created. Anything
you change afterwards in Settings stays changed.

```text
r3-browser [firefox options] [URL]
r3-browser --reset-theme    put the R3 theme files back into the profile
r3-browser --check-update   check for a new R3 Browser release
r3-browser --update         install it
r3-browser --version
```

## Requirements

- **Firefox** from your distribution, or Mozilla's own .deb/tarball. The
  **Snap** version can't be used: it can't open a profile outside `~/snap`.
  To point R3 Browser at a specific Firefox, set `R3_FIREFOX=/path/to/firefox`.
- **Python 3** for the update check. With PyGObject and libadwaita installed,
  updates are offered in a small window. Without them, you get a desktop
  notification.

## Install

### Arch Linux and derivatives (R3OS, EndeavourOS, CachyOS, Manjaro, …)

Download `r3-browser-<version>-1-any.pkg.tar.zst` from the [latest release](https://github.com/R3D2-YT/R3-Browser/releases/latest), then:

```bash
sudo pacman -U r3-browser-*-any.pkg.tar.zst
```

### Debian, Ubuntu and derivatives

Download `r3-browser_<version>_all.deb` from the [latest release](https://github.com/R3D2-YT/R3-Browser/releases/latest), then:

```bash
sudo apt install ./r3-browser_*_all.deb
```

### Any other distribution

Download `r3-browser-<version>.tar.gz`, unpack it and run the installer:

```bash
tar xf r3-browser-*.tar.gz && cd r3-browser-*/
./install.sh                 # for your account (~/.local)
sudo ./install.sh --system   # or for everyone (/usr/local)
./uninstall.sh               # remove it again (--purge also deletes your data)
```

If you have deleted the download folder, the uninstaller is also installed
with the app: `~/.local/lib/r3-browser/uninstall.sh` (or
`sudo /usr/local/lib/r3-browser/uninstall.sh` for `--system`). Installed with
pacman or apt? Remove it with `sudo pacman -R r3-browser` or `sudo apt remove r3-browser`.

### From source

```bash
git clone https://github.com/R3D2-YT/R3-Browser.git
cd R3-Browser && ./install.sh
```

## Updates

R3 Browser checks this repository's GitHub releases for a new version, at most once
a day. How it updates depends on how you installed it:

| Installed with | What happens |
|---|---|
| pacman / apt package | Downloads the release's package, verifies GitHub's SHA-256 checksum and installs it with your package manager. You're asked for your password. If your package manager already offers the new version, R3 Browser tells you to update your system instead. |
| `./install.sh` | Downloads the release tarball, verifies it and runs its `install.sh` again |
| `sudo ./install.sh --system` | Same as above, using `pkexec` (asks for your password) |
| git checkout | Tells you to run `git pull` |

To turn automatic checks off, use the app's setting, or set `R3_NO_UPDATE_CHECK=1`.

## Building release files

```bash
packaging/build-release.sh   # writes dist/: .tar.gz, .pkg.tar.zst (needs makepkg), .deb, SHA256SUMS
```

Release tags look like `v1.2.0`. The updater only looks at the latest
non-pre-release. It only installs files whose name starts with `r3-browser`, and it
checks them against the SHA-256 checksum GitHub publishes for every release
file.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).

R3 Browser is part of [R3OS](https://github.com/R3D2-YT), but it works on any Linux distribution.
