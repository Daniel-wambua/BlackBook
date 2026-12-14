# Kali Linux Desktop Integration

BlackBook's desktop integration is optional. It adds a menu entry that opens a
terminal running the existing management CLI; it is not a second GUI
application and it is not required on headless Debian or server installs.

## Identity

| Field | Value |
|---|---|
| Name | BlackBook |
| Application id | `blackbook` |
| Desktop file | `packaging/linux/blackbook.desktop` |
| Comment | Source-Grounded Cybersecurity Knowledge and Research MCP |
| Categories | `Development;Security;Utility;` |
| Terminal | `true` |
| Exec (template) | `blackbook launcher` |

## Official logo

The single source of truth is:

```
assets/blackbook-mcp-final-refined.png
```

It is a 1920×1920 RGBA PNG and is never modified. `scripts/generate-icons.py`
derives the launcher sizes with Lanczos resampling, preserving transparency and
aspect ratio:

```
assets/icons/
  blackbook-16.png    blackbook-24.png    blackbook-32.png
  blackbook-48.png    blackbook-64.png    blackbook-128.png
  blackbook-256.png   blackbook-512.png
  blackbook.png       (256 px convenience copy)
  blackbook.svg       (raster wrapper around blackbook-256.png)
```

The 16 px and 32 px results were inspected and remain recognisable as the
official red book mark. No element was cropped, stretched, recoloured or
redrawn. `blackbook.svg` references the PNG and is explicitly **not** a vector
redraw.

## Install

```bash
# user-level, no root
scripts/install-desktop.sh

# system-wide
sudo scripts/install-desktop.sh --system

# explicit executable (virtualenv, pipx, custom prefix)
scripts/install-desktop.sh --exec "$VIRTUAL_ENV/bin/blackbook"
```

The installer:

1. Resolves the real `blackbook` executable (`--exec`, `PATH`, `VIRTUAL_ENV`,
   then the repository `.venv`).
2. Installs the desktop entry to `~/.local/share/applications` or
   `/usr/share/applications`.
3. Rewrites `Exec=` to the resolved absolute path.
4. Installs every PNG size under
   `icons/hicolor/<size>x<size>/apps/blackbook.png` and the SVG under
   `icons/hicolor/scalable/apps/blackbook.svg`.
5. Runs `desktop-file-validate` when available.
6. Refreshes `update-desktop-database` and `gtk-update-icon-cache` when
   available.
7. Refuses a system install without root; never asks for root for a user
   install.

## Uninstall

```bash
scripts/uninstall-desktop.sh            # user-level
sudo scripts/uninstall-desktop.sh --system
```

It removes only:

- `applications/blackbook.desktop`
- `icons/hicolor/*/apps/blackbook.png`
- `icons/hicolor/scalable/apps/blackbook.svg`

It never deletes the SQLite database, user documents, caches, configuration or
the Python installation.

## Launcher menu

`blackbook launcher` is a small terminal menu over the existing CLI:

1. Start MCP server (stdio)
2. Start MCP server (HTTP)
3. Ingest a document
4. Search the knowledge base
5. Corpus statistics
6. Diagnostics
7. List sources
8. Open documentation (prints the README path)
0. Quit

Each action invokes `python -m blackbook.cli.main` with the matching existing
command. Server processes stay in the foreground; quitting the server returns to
the shell.

## Desktop environments

- **Kali XFCE** — reads `~/.local/share/applications` and the hicolor icon
  theme; `Terminal=true` opens `xfce4-terminal`.
- **GNOME** — reads the same paths; the entry appears in the application grid
  and launches the default terminal.
- **Other freedesktop environments** — the entry and icon locations follow the
  freedesktop specification.

`desktop-file-validate` accepts the entry. It emits two non-fatal hints:
`Security` should be paired with `Settings`/`System`, and the entry names more
than one main category, so it may appear in more than one menu. The categories
are kept as specified (`Development;Security;Utility`).

## Headless deployments

Do not run the installer. Nothing in the Python package, MCP server, CLI or
database depends on desktop files, a display server or a terminal emulator.
`blackbook serve`, `blackbook ingest` and all MCP tools work unchanged over SSH.

## Troubleshooting

| Symptom | Check |
|---|---|
| Entry missing after install | `update-desktop-database ~/.local/share/applications`; log out/in |
| Generic icon shown | confirm `~/.local/share/icons/hicolor/256x256/apps/blackbook.png` exists |
| Launcher exits immediately | run the resolved `Exec` path manually; check `blackbook --help` |
| Wrong virtualenv | reinstall with `--exec /path/to/venv/bin/blackbook` |
| No terminal opens | install a terminal emulator and ensure `Terminal=true` is honoured |
| System install denied | use `sudo` or the default user-level install |
