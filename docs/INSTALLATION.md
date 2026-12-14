# Installing MarsExplorer

[Overview](../README.md) · [Manual](USER_MANUAL.md) · [Data and credits](DATA_SOURCES.md)

## Install the application

For most users, start with [GitHub Releases](https://github.com/EdLlewellin/MarsExplorer/releases). Download the application archive for your system in **Assets**. The two automatically generated source archives are for advanced installation. No Python environment or terminal is required to run the packaged application.

1. On Windows 11, check **Settings → System → About → System type** for an x64 processor. Download **MarsExplorer-v4.8d.2-Windows-x86_64.zip** and the release checksums.
2. Check the download against its SHA-256 entry with a trusted checksum utility. An optional PowerShell command in Downloads is `Get-FileHash .\MarsExplorer-v4.8d.2-Windows-x86_64.zip -Algorithm SHA256`. A mismatch means you should discard the download. A hash checks integrity and cannot establish authorship.
3. In Explorer, right-click the ZIP, choose **Extract All** into a new application folder and open **MarsExplorer.exe** inside it. Leave the accompanying files together. You can create a desktop shortcut to the executable. Do not run it from the ZIP.
4. Wait for the world map. The bundled catalogue contains 1,062 entries. Search for **APC075** and double-click Jeanne. **Help → Workspace guide** opens the [user manual](MarsExplorer_User_Manual.pdf). Internet access is required for new searches and imagery. See [storage](#where-the-files-go) and [optional Bern data](#optional-bern-inventory).

The executable is unsigned. [Windows security controls](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation) or local policy can prevent launch. Keep those protections enabled. Ask your administrator to assess the release or use an approved source environment. An unsigned or ad-hoc signed Mac build lacks Developer ID notarisation and may be blocked by [Gatekeeper](https://support.apple.com/en-us/102445). Use only packages listed for your platform. See the release notes for the exact test status.

When updating, close the program, [back up working data](#updating-backup-and-recovery) and extract the new release to a separate folder. The data directory is independent of the installed files. Keep the previous application and backup until verification is complete.

## Other desktop systems

Check the release notes and the **Assets** list for your operating system and processor. Only use an archive that has passed the listed checks. Automated checks on a hosted runner cannot establish compatibility with every desktop.

- On macOS, use **Apple menu → About This Mac**. For an Apple chip choose `MarsExplorer-v4.8d.2-macOS-arm64.zip`. For an Intel processor choose `MarsExplorer-v4.8d.2-macOS-x86_64.zip`. Double-click the ZIP in Finder, move **MarsExplorer.app** to Applications and open it there if permitted. There is no Developer ID signature or Apple notarisation. If blocked, use an approved source installation.
- On 64-bit Intel or AMD Linux, extract `MarsExplorer-v4.8d.2-Linux-x86_64.tar.gz` with an archive manager that preserves permissions and symbolic links. In the extracted folder launch **MarsExplorer**. Keep the folder intact. The optional launcher helper is described in [the build guide](BUILD.md). A graphical session with compatible Qt system libraries is required. On a minimal Ubuntu 24.04 system, ask your administrator to install the desktop dependencies listed in the [platform workflow](../.github/workflows/platform.yml), including `libegl1`, `libgl1`, `libxkbcommon-x11-0` and `libxcb-cursor0`. The virtual display used in automated testing cannot verify your desktop integration.

## Advanced installation from source

Use 64-bit Windows and **64-bit Python 3.13**. The reference machine runs Windows 11 build 22631 and CPython 3.13.0. Other operating systems and Python versions have not been validated. Use a normal account and a local NTFS folder you can write to. Avoid a synchronised folder for active databases. You will need an internet connection for installation and online archives.

Allow several GB for installation and practice. A single CaSSIS package and its expanded cube can together exceed 750 MiB. Multiple sources, temporary validation copies, exports and backups can fill a small drive. Check free space before large requests. Use a separate disk for backups.

## Get the files

1. Install [Python for Windows](https://www.python.org/downloads/windows/) with the 3.13 runtime and Python launcher. Open **PowerShell** from Start. Type `py -3.13 --version`. Expect `Python 3.13.x`.
2. From [MarsExplorer on GitHub](https://github.com/EdLlewellin/MarsExplorer) choose **Code → Download ZIP**. Right-click the ZIP in Explorer, choose **Extract All**, and open the extracted folder containing `launch.ps1` and `pyproject.toml`. A ZIP preview is insufficient.
3. In that folder right-click the background and choose **Open in Terminal**. Select PowerShell if prompted. Verify `Get-Location` shows your extracted source folder.

If you already use Git, the alternative is:

```powershell
git clone https://github.com/EdLlewellin/MarsExplorer.git
Set-Location MarsExplorer
```

## Install once

Run each line from the source folder. Stop if a command reports an error. The first creates a private Python environment. The next commands install ready-built packages and connect the application to this folder. The version in the dependency filename refers to the earlier release that established the still-used environment.

```powershell
py -3.13 -m venv .venv
$p = '.\.venv\Scripts\python.exe'
& $p -m pip install --only-binary=:all: -r docs/environments/requirements-v4.8b.2-win-py313.txt
& $p -m pip install --no-deps -e .
& $p -m pip check
& $p -m marsexplorer --version
```

Expect **No broken requirements found** and **MarsExplorer v4.8d.2**. No activation or separate GIS installation is needed. Keep the source folder in place because the editable package uses it. Recreate the environment if you move the code.

## First launch

For a practice investigation, give the application its own data folder. Run these two lines from the source folder each time you want to return to it.

```powershell
$work = Join-Path $HOME 'MarsExplorer-Practice'
.\launch.ps1 --workspace $work --candidate APC075
```

If PowerShell blocks scripts, use the interpreter directly. This avoids changing security settings.

```powershell
.\.venv\Scripts\python.exe -m marsexplorer --workspace "$HOME\MarsExplorer-Practice" --candidate APC075
```

The window should display **APC075 — Jeanne** and the catalogue should be available immediately. There is no initial scientific image download. Context tiles or Viking may load when enabled. A plain background can appear until data arrive. See [Find Jeanne](USER_MANUAL.md#1-find-jeanne-and-retrieve-a-hirise-image). For a network-free session add `--offline`. A fresh offline workspace can use the catalogue, coordinates, notes and imported archives. It has no saved remote searches or context tiles. Source-page commands can still open a browser.

## Where the files go

| Location | Contents |
|---|---|
| Explicit `--workspace` folder | History database, notes, layer settings, layout, Bern indexes, cropped images and managed optical data. Also private `ctx` tiles and `individual_sources\ctx` strips unless overridden. |
| `$HOME\code\MarsExplorer-data\workspace` | Default working data when no explicit path or environment override is supplied. |
| `$env:LOCALAPPDATA\MarsCaveExplorer` | Ordinary default `cache\ctx` tiles and `individual_sources\ctx` strips when using default storage. |
| Folder you select | Export ZIPs, portable saves and any externally referenced originals. |

`--workspace` takes priority over the absolute `MARSEXPLORER_WORKSPACE` environment variable. Prefer the explicit flag for isolation. Setting the environment variable alone can still use the ordinary tile and source folders. A saved CTX folder choice can override the default. To specify all locations, use separate writable directories, for example on an existing D drive:

```powershell
.\launch.ps1 --workspace "D:\Mars\Studies" --ctx-source-dir "D:\Mars\Strips" --ctx-cache-dir "D:\Mars\Tiles"
```

Use **Imagery → Choose CTX source folder** to point to a directory containing strips. It does not move files. Wait for jobs and close inspectors first. Record your choices. A different workspace can look like lost data.

## Optional Bern inventory

The catalogue needs no download. To retrieve CaSSIS stacks, install the University of Bern observation index once per workspace.

1. Download the [observation CSV](https://observations.cassis.unibe.ch/stage3/shapefiles/CaSSIS_acquired_observations_log.csv) and [footprints TAR](https://observations.cassis.unibe.ch/stage3/shapefiles/CaSSIS_acquired_footprints_coverage.tar) as a pair from Bern. Keep their names together in one folder. Keep the TAR packed. Avoid resaving the CSV in a spreadsheet.
2. Record the provider modification date. The pair checked for this release was dated **2025-03-28**, about 37 and 76 MiB respectively. A later pair needs its own date. This date is distinct from the latest acquisition.
3. Choose **Imagery → Bern inventory**. If there are existing snapshots, choose **Import CSV and matching footprint TAR**. Browse to the CSV, select the TAR if prompted, then enter the provider date in `YYYY-MM-DD` format. The initial folder is Downloads.
4. Watch **Activity**. Check the completion summary and date range. The tested pair yielded 45,439 records. Use the same menu to select another snapshot. The index lives under `bern` in the workspace. Keep the original pair if you need to rebuild it.

The inventory is metadata only. A cube requires a separate decision. If the server is unavailable you can still use the other instruments. [CaSSIS tutorial](USER_MANUAL.md#3-explore-different-illumination-and-colour)

## Updating, backup and recovery

1. Finish or cancel jobs and close every copy of the application. Note the version, workspace, CTX source folder and external references. Keep the old installation.
2. Copy the **entire closed workspace**, including hidden files and any SQLite sidecars, and every separately stored original to another disk. Keep the copies together with their directory layout. Context tiles can be obtained again while the service is available. A portable save covers only one investigation.
3. Verify your copy. The example below assumes your backup is at `D:\Backups\MarsExplorer-Practice`. Substitute your actual folders. Both lists include hidden files. **No output** from Compare-Object means the relative names and hashes agree. Check separately stored originals too.

```powershell
function Get-MarsFileInventory([string]$Folder) {
    $base = (Resolve-Path -LiteralPath $Folder).Path
    Get-ChildItem -LiteralPath $base -File -Recurse -Force | ForEach-Object {
        [PSCustomObject]@{
            Name = $_.FullName.Substring($base.Length)
            SHA256 = (Get-FileHash -LiteralPath $_.FullName).Hash
        }
    }
}
$original = Get-MarsFileInventory "$HOME\MarsExplorer-Practice"
$backup = Get-MarsFileInventory "D:\Backups\MarsExplorer-Practice"
Compare-Object $original $backup -Property Name,SHA256
```

4. Install updated code in a **new** folder with its own environment. Test using `--offline --workspace` on another copy of the backup. Verify saved history, notes, imagery and associations. Check external paths before using management commands. A copied workspace may still point at originals. Keep the verified backup untouched.
5. Only after testing, use the new program with your chosen working folder. For rollback use the matching old version and a fresh copy of its backup. Reconcile newer work separately. A legacy database warning needs a planned migration. Do not delete the old index to bypass it.

## Installation problems

- **No py or 3.13 runtime** — Install the Python launcher and 64-bit runtime, reopen PowerShell and check `py -0p`.
- **Missing launch.ps1 or requirements** — Open the folder containing the project files, not its parent. Check `Get-ChildItem`.
- **No matching distribution** — Check 64-bit Python 3.13, package-index access and the failing package version. Ask support before substituting compiled GIS libraries. The build also needs access to setuptools.
- **No module named marsexplorer** — Repeat the editable installation using this folder’s `.venv` interpreter. Check `.\.venv\Scripts\python.exe -m pip check`.
- **Blank map or failed query** — Check offline mode, context switches, provider availability and institutional proxy rules for outbound HTTPS. Review **Activity** and **Tools → CTX diagnostics**. Do not disable certificate checking.
- **Missing history** — Check workspace arguments before creating new investigations. For other symptoms see the [manual](USER_MANUAL.md#d-troubleshooting).
