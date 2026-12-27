<p align="center">
  <img src="docs/assets/banner.svg" alt="zzoClean — system cleaner, disk analyzer and app uninstaller for macOS and Windows" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/platform-macOS%20%7C%20Windows-6c6c70?style=flat-square" alt="macOS, Windows">
  <img src="https://img.shields.io/badge/tests-104%20passing-28c840?style=flat-square" alt="104 tests passing">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-28c840?style=flat-square" alt="MIT license"></a>
</p>

<p align="center">
  <a href="#-features"><b>Features</b></a> &nbsp;|&nbsp;
  <a href="#-quick-start"><b>Quick start</b></a> &nbsp;|&nbsp;
  <a href="#-command-line"><b>CLI</b></a> &nbsp;|&nbsp;
  <a href="#-safety"><b>Safety</b></a> &nbsp;|&nbsp;
  <a href="#-architecture"><b>Architecture</b></a> &nbsp;|&nbsp;
  <a href="#-فارسی"><b>فارسی</b></a>
</p>

**zzoClean** is a cross-platform (macOS + Windows) system cleaner, disk analyzer and app uninstaller — the third
member of the **zzo** family, sharing the same macOS-style local web interface as [zzoDrive](https://github.com/pwoyam/zzodrive).
It is inspired by [tw93/Mole](https://github.com/tw93/Mole): every cleanup is previewed first, system and personal
files are protected by strict guardrails, and the analyzer never deletes anything permanently by itself.

It runs entirely on your own computer (binds to `127.0.0.1`), has no accounts and no telemetry, and gives you
both a native-looking app window in the browser and a scriptable command line (`zzoclean`).

---

## ✨ Features

<table>
<tr>
<td width="50%" valign="top">

### 🧹 Smart System & Dev Cleaner
Scan first, delete later. Every target shows the **exact bytes, files and item counts** before anything happens:

- macOS: `~/Library/Caches`, `~/Library/Logs`, DiagnosticReports, Saved Application State, Trash
- Windows: `%TEMP%`, CrashDumps, INetCache, thumbnail cache, per-user WER reports, Recycle Bin
- Browsers: Safari, Chrome, Edge, Firefox, Brave, Arc, Opera, Vivaldi, Chromium
- Dev caches: npm, pnpm, Yarn, pip, uv, Cargo, Homebrew, Go, Gradle, NuGet, CocoaPods, Xcode DerivedData,
  Docker Desktop logs
- Stale project artifacts: `node_modules`, `.venv`, `__pycache__`, `target`, `dist`, `build`, `.next` … found in
  your project folders and untouched for 7+ days (configurable)

</td>
<td width="50%" valign="top">

### 📊 Disk Space Analyzer
- Folder-by-folder size breakdown with percentages and bars
- Drill into any folder, jump back up, type any path (`~`, `~/Downloads`, `D:\Games` …)
- **Largest files** view (≥ 5 MB) with one-click Reveal
- Multi-select and clean with **Move to Trash by default**
- Personal folders (Documents, Desktop, Downloads) can **never** be permanently deleted from the analyzer

</td>
</tr>
<tr>
<td valign="top">

### 🗑️ App Uninstaller & Leftovers
- Lists installed apps with icon, version, bundle ID / publisher and size
  (macOS `.app` bundles read `Info.plist`; Windows reads the **Uninstall registry keys** + `%LOCALAPPDATA%\Programs`)
- Finds each app's leftovers in `~/Library/*` (Caches, Preferences, Containers, Group Containers, Logs, WebKit,
  HTTPStorages, Saved Application State, LaunchAgents) or `AppData` / ProgramData / Start Menu
- **Orphaned leftovers**: Library/AppData folders whose bundle ID doesn't belong to any installed app
- Windows registry entries whose install folder no longer exists are listed too

</td>
<td valign="top">

### 🩺 System Health & Utilities
- Live CPU, memory, disk and uptime cards with a 0–100 health score
- **Flush DNS cache** (macOS `dscacheutil`/`mDNSResponder`, Windows `ipconfig /flushdns`, Linux `resolvectl`)
- **Startup items** (read-only): LaunchAgents / LaunchDaemons, Registry `Run` keys + Startup folders,
  `.desktop` autostart files
- **Clean history** (`~/.zzoclean/history.jsonl`) with every clean and uninstall recorded

</td>
</tr>
</table>

Also included: **macOS-style UI matching zzoDrive** (traffic lights, glass sidebar, cards, blue accent, light/dark/auto
themes, English + فارسی RTL), a **whitelist** for paths you never want touched, and a **Linux fallback** platform so
the UI and tests run anywhere.

<p align="center">
  <b>Strict safety guardrails</b> · <b>Dry-run preview before every clean</b> · <b>Symlink-safe traversal</b> · <b>Trash or permanent</b>
</p>

---

## 🚀 Quick start

### macOS (MacBook Air and any Intel / Apple Silicon Mac)

```bash
git clone https://github.com/pwoyam/zzoclean.git
cd zzoclean
bash install.sh      # creates .venv and installs dependencies
./start.sh           # starts the local UI and opens your browser
```

or manually:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python3 run.py
```

### Windows

```bat
git clone https://github.com/pwoyam/zzoclean.git
cd zzoclean
install.bat
start.bat
```

or manually:

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

The app starts on `http://127.0.0.1:8787` (the next free port is picked automatically) and opens in your default
browser. Keep the terminal window open while you use it. Only local access is allowed (`127.0.0.1`).

### First steps on your Mac

1. **Overview** → see disk, memory, CPU and health score.
2. **Clean** → wait for the scan, review each target (bytes / items), untick anything you want to keep, then
   **Clean selected** → preview → **Yes, clean now**. Default mode moves items to the Trash.
3. **Analyze** → open `~/Library` or `~/Downloads`, drill into the biggest folders, select huge files and move them
   to the Trash.
4. **Apps** → pick an app, review its leftover files, **Uninstall…**.
5. If macOS asks for permission to access `~/Library` folders (TCC prompt), allow it — zzoClean only reads sizes
   and cleans the cache folders you selected.

> Tip: use **Settings → Protected paths (whitelist)** to pin folders that should never be touched, and adjust
> **project scan folders** to where your code lives (`~/Developer`, `~/Projects`, …).

---

## 🖥️ Command line

The same engine is available from the terminal (use `python3 run.py …` if you didn't install the package, or
`.venv/bin/python run.py …`):

```bash
zzoclean scan                      # preview everything that can be cleaned (table)
zzoclean scan --json               # machine-readable report (bytes / files / items per target)
zzoclean scan --group developer    # only one group (system, app_cache, logs, trash, browser, developer, projects)

zzoclean clean --dry-run           # preview only — nothing is deleted
zzoclean clean --target mac_user_caches --dry-run
zzoclean clean --yes               # move selected non-empty targets to Trash (asks first unless --yes)
zzoclean clean --permanent --yes --target mac_dev_npm

zzoclean analyze                   # analyze your home folder
zzoclean analyze ~/Downloads --large 15
zzoclean analyze /Volumes/Backup --json

zzoclean uninstall --list          # installed applications
zzoclean uninstall --leftovers     # orphaned leftover folders
zzoclean uninstall --app "Figma" --dry-run
zzoclean uninstall --app "Figma" --yes

zzoclean status                    # CPU / memory / disk / uptime + health score
zzoclean flush-dns                 # clear the DNS cache
zzoclean startup                   # startup items (read-only)
zzoclean history                   # clean history log
zzoclean ui                        # start the macOS-style web UI (--port 8787 --no-browser)
```

`scan` on macOS looks like this:

```text
  zzoClean — Disk Cleanup Preview  (macOS · /Users/pouya)

  GROUP          TARGET                        ITEMS   SIZE
  ------------   ---------------------------   -----   -------
  browser        Safari cache                   24     642 MB
  developer      npm cache                     182     1.2 GB
  developer      Xcode DerivedData               8     3.4 GB
  app_cache      User app caches               310     2.4 GB
  projects       node_modules (my-website)       1     186 MB

  Total: 7.8 GB  ·  525 items  ·  98,412 files
  Preview only — nothing was deleted. Run `zzoclean clean --dry-run` or `zzoclean ui`.
```

`--json` is available on `scan`, `clean`, `analyze`, `uninstall`, `status`, `flush-dns`, `startup` and `history`.

---

## 🛡️ Safety

zzoClean can delete files, so safety is the first-class feature ([`zzoclean/safety.py`](zzoclean/zzoclean/safety.py)):

- **Never touched (hard-protected):** system folders (`/System`, `/usr`, `/bin`, `/etc`, `/var`, `/Library`,
  `/Applications`, `C:\Windows`, `C:\Program Files*`, `C:\ProgramData`), personal data (`~/Documents`, `~/Desktop`,
  `~/Downloads`, `~/Pictures`, `~/Music`, `~/Movies`, `~/Library/Mail`, `~/Library/Messages`, `~/Library/Safari`,
  `~/Library/Photos`, `~/Library/Keychains`, `~/Library/Mobile Documents`, OneDrive, Documents/Desktop on Windows)
  and credential stores (`~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.kube`, `~/.config`, `~/.password-store`,
  `AppData\Roaming\Microsoft\Credentials` …).
- **Protected roots:** folders whose *contents* may be cleaned but which can never be removed themselves
  (home, `~/Library/Caches`, `%TEMP%`, `%LOCALAPPDATA%`, drive roots, …). Deleting an ancestor of a protected path is
  refused too.
- **Analyzer policy:** moving personal files to the Trash is allowed; deleting them permanently is refused.
  Credentials and system files are refused in both modes.
- **Uninstaller policy:** app bundles must live inside `/Applications`, `~/Applications` or the Windows program
  folders; leftovers must live inside the Library / AppData folders. Anything else is rejected.
- **Symlink-safe:** scanning and deletion never follow symlinks; a symlink inside a target is removed as a link only.
  A real-path check refuses any path that escapes its allowed root through a symlink.
- **Whitelist:** user-defined paths (Settings → Protected paths) are hard-protected for the cleaner, analyzer and
  uninstaller.
- **Dry-run preview:** the clean API and CLI always show exact bytes and item counts first; real deletion requires
  `confirm: true` (UI) or `--yes`/confirmation (CLI).
- **Project artifacts:** stale `node_modules` / `.venv` folders are skipped when they contain `.git` or deployment
  key files (`id_rsa`, `*.pem`, `*.key`, `*.p12`, …), and only searched inside your configured project roots.
- **Local only:** the server binds to `127.0.0.1`, rejects foreign `Host` headers and cross-origin POSTs, and marks
  every API response `no-store`.

Trash vs permanent:
- **Move to Trash** (default) — macOS moves items into `~/.Trash`; Windows uses the Recycle Bin (`send2trash` or
  `SHFileOperationW`); the Linux fallback uses `~/.local/share/Trash/files`.
- **Delete permanently** — frees space immediately, cannot be undone (still subject to the guardrails above).
- The **Trash / Recycle Bin** targets are always emptied permanently.

---

## 🏗️ Architecture

```text
zzoclean/
├── run.py                     # launcher: starts the web UI (or forwards CLI commands)
├── pyproject.toml             # package + `zzoclean` console script
├── requirements.txt
├── zzoclean.spec              # PyInstaller spec (macOS .app + Windows .exe)
├── install.sh / install.bat   # create .venv + install deps
├── start.sh / start.bat       # install if needed, then launch
├── zzoclean/
│   ├── safety.py              # SafetyPolicy: protected paths, whitelist, symlink checks
│   ├── platform_base.py       # BasePlatform + CleanTarget + overlap subtraction + status()
│   ├── platform_mac.py        # macOS targets, .app scan, Library leftovers, LaunchAgents, DNS flush
│   ├── platform_win.py        # Windows targets, registry uninstall entries, AppData leftovers, Run keys
│   ├── platform_linux.py      # bonus Linux fallback (so UI/tests run anywhere)
│   ├── platforms.py           # get_platform() factory (darwin / win32 / linux)
│   ├── scanner.py             # dry-run size/item scanning + project artifact discovery
│   ├── cleaner.py             # safe Trash/permanent removal + history logging
│   ├── analyzer.py            # disk analyzer (folder breakdown, largest files) + safe clean
│   ├── uninstaller.py         # app leftovers, orphan finder, uninstall + leftover clean
│   ├── server.py              # Flask local server: UI + JSON API (host/CSRF checks, confirm gates)
│   ├── cli.py                 # argparse CLI: scan, clean, analyze, uninstall, status, ui …
│   ├── config.py              # ~/.zzoclean/config.json + history.jsonl
│   ├── i18n.py                # English + فارسی strings
│   ├── about.py / version.py
│   └── web/                   # templates + static (macOS-style UI, same design language as zzoDrive)
│       ├── templates/base.html
│       └── static/css/style.css · static/js/app.js
└── tests/                     # 104 unittest tests (safety, platforms, cleaner, analyzer, uninstaller, server, CLI)
```

### Web API (all local, JSON)

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/overview` | health score, CPU / memory / disk, last clean |
| `GET` | `/api/scan` | scan all targets (dry run) — `?group=` `?projects=0` |
| `POST` | `/api/clean` | `{targets, dry_run, mode, confirm}` — preview or real clean |
| `GET` | `/api/analyze` | `?path=` folder breakdown + largest files |
| `POST` | `/api/analyze/clean` | `{root, paths, dry_run, mode, confirm}` |
| `GET` | `/api/apps` | installed apps |
| `POST` | `/api/apps/leftovers` | `{app_id}` leftover files for an app |
| `POST` | `/api/uninstall` | `{app_id, leftovers, dry_run, mode, confirm}` |
| `GET` | `/api/leftovers` | orphaned leftovers + registry orphans |
| `POST` | `/api/leftovers/clean` | `{paths, dry_run, mode, confirm}` |
| `POST` | `/api/flush-dns` | flush DNS cache |
| `GET` | `/api/startup` | startup items (read-only) |
| `GET` | `/api/history` · `POST /api/history/clear` | clean history |
| `GET/POST` | `/api/settings` | whitelist, project roots, stale age |
| `POST` | `/api/reveal` | reveal a path in Finder / Explorer |

Every destructive endpoint requires `confirm: true` with `dry_run: false`, accepts only targets/paths that were
scanned or discovered by the server, and re-validates everything through `SafetyPolicy`.

---

## 🧪 Tests

```bash
python3 -m unittest            # 104 tests, all unittest (no extra deps)
python3 -m unittest -v
# pytest also works if you have it: pytest -q
```

What is covered:

- **Safety guardrails** (`test_safety.py`): protected macOS/Windows paths, ancestors, whitelist, analyzer
  Trash-only rule, symlink escapes, relative/traversal paths, app/leftover validation.
- **Cross-platform path resolution** (`test_platforms.py`): mocked `darwin` / `win32` / `linux` factories, macOS
  targets & overlap exclusion (no double counting), Windows `%LOCALAPPDATA%` / browser globs / registry entries,
  `.app` Info.plist reading, leftovers, orphan detection, startup items.
- **Scanner & cleaner** (`test_scanner_cleaner.py`): exact bytes/items, dry-run vs permanent vs Trash, symlink
  safety, refused protected targets, whitelist, min-age filter, project artifacts (stale, fresh, `.git`/keys).
- **Disk analyzer** (`test_analyzer.py`): aggregation, percentages, largest files, symlink loops, Trash-only for
  personal data, blocked credentials/outside-root, history.
- **Uninstaller** (`test_uninstaller.py`): preview, Trash uninstall, tampered leftovers refused, orphan cleaner.
- **Server/API** (`test_server.py`): UI render, RTL language switch, host/CSRF protection, every endpoint,
  confirmation gates, tampered paths, settings validation.
- **CLI** (`test_cli.py`): all subcommands, JSON output, confirmation behaviour, exit codes.

---

## 📦 Packaging (standalone app)

```bash
pip install pyinstaller
pyinstaller zzoclean.spec --noconfirm
```

- **macOS:** `dist/zzoclean/zzoclean` and `dist/zzoClean.app` (double-click to launch)
- **Windows:** `dist\zzoclean\zzoclean.exe`

The spec bundles the Flask templates/static files and hidden imports (`flask`, `jinja2`, `werkzeug`, `waitress`,
`psutil`, `send2trash`). CI workflow files for GitHub Actions are intentionally kept outside this repository
(the GitHub App token used for the initial push has no `workflows` permission); add them from the
`zzoclean-workflows/` folder if you want automated builds.

---

## ⚙️ Configuration

Everything zzoClean stores lives in `~/.zzoclean` (override with `ZZOCLEAN_HOME`):

- `config.json` — `whitelist`, `project_roots`, `project_min_age_days`, `include_projects`
- `history.jsonl` — one JSON record per clean / uninstall (time, mode, bytes, items, targets, errors)

Environment variables: `ZZOCLEAN_HOME`, `ZZOCLEAN_PORT` (default `8787`), `ZZOCLEAN_SECRET`, `NO_COLOR`.

---

## 🇮🇷 فارسی

**zzoClean** یک پاک‌ساز سیستم، تحلیل‌گر دیسک و حذف‌کنندهٔ برنامه‌ها برای **مک و ویندوز** است — عضو جدید خانوادهٔ
**zzo** با همون رابط کاربری مک‌مانند [zzoDrive](https://github.com/pwoyam/zzodrive) و الهام‌گرفته از
[tw93/Mole](https://github.com/tw93/Mole).

### امکانات

- **تمیز کردن هوشمند:** کش‌ها و لاگ‌های سیستم، سطل بازیافت، کش مرورگرها (Safari، Chrome، Edge، Firefox، Brave، Arc،
  Opera، Vivaldi)، کش ابزارهای توسعه (npm، pnpm، Yarn، pip، uv، Cargo، Homebrew، Go، Gradle، NuGet، CocoaPods،
  Xcode DerivedData، لاگ‌های Docker) و پوشه‌های قدیمی پروژه‌ها (`node_modules`، `.venv`، `__pycache__`، `target`،
  `dist`، `build`، `.next` و… که ۷ روز یا بیشتر دست‌نخورده مانده‌اند).
- **تحلیل‌گر دیسک:** تفکیک حجم پوشه‌ها با درصد، بزرگ‌ترین فایل‌ها، رفتن داخل پوشه‌ها و انتقال فایل‌های بزرگ به سطل
  بازیافت (فایل‌های شخصی مثل Documents و Desktop هرگز دائمی حذف نمی‌شوند).
- **حذف برنامه‌ها و باقی‌مانده‌ها:** فهرست برنامه‌ها با حجم و نسخه، پیدا کردن فایل‌های باقی‌مانده در `~/Library` یا
  `AppData`، پیدا کردن باقی‌مانده‌های سرگردان (Orphan) و ورودی‌های رجیستری ویندوز که پوشه‌شان وجود ندارد.
- **سلامت سیستم:** نمایش زندهٔ CPU، حافظه، دیسک و امتیاز سلامت، پاک کردن کش DNS، فهرست موارد استارتاپ و تاریخچهٔ
  پاکسازی‌ها.
- **ایمنی سخت‌گیرانه:** مسیرهای سیستمی، اسناد شخصی و پوشه‌های اعتبارنامه (`~/.ssh`، Keychain و…) هرگز لمس نمی‌شوند؛
  پیش‌نمایش دقیق (حجم و تعداد) قبل از هر پاکسازی؛ لینک‌های نمادین هرگز دنبال نمی‌شوند؛ پیش‌فرض انتقال به سطل بازیافت
  است؛ لیست سفید (Whitelist) هم در تنظیمات وجود دارد.

### اجرا روی مک

```bash
git clone https://github.com/pwoyam/zzoclean.git
cd zzoclean
bash install.sh
./start.sh
```

یا از خط فرمان:

```bash
.venv/bin/python run.py scan                 # پیش‌نمایش
.venv/bin/python run.py clean --dry-run      # پیش‌نمایش پاکسازی (چیزی حذف نمی‌شود)
.venv/bin/python run.py clean --yes          # انتقال موارد انتخابی به سطل بازیافت
.venv/bin/python run.py analyze ~/Downloads  # تحلیل دیسک
.venv/bin/python run.py status               # وضعیت سیستم
.venv/bin/python run.py ui                   # رابط کاربری مک‌مانند در مرورگر
```

رابط کاربری روی `http://127.0.0.1:8787` بالا می‌آید و انگلیسی/فارسی است (در تنظیمات → زبان).

---

## 📄 License

MIT © 2026 Pouya — see [LICENSE](LICENSE).
