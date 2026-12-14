# Maintaining MarsExplorer

## Source and data boundaries

The Qt entry point lives in `src/marsexplorer/gui/main_window.py`. The version comes from `src/marsexplorer/__init__.py`. The application label v4.8d.2 corresponds to Python distribution 4.8.4.2. The packaged launcher in `tools/distribution/desktop.py` uses the same window. Scientific storage remains external. See the [installation guide](INSTALLATION.md) for backup and location rules.

The archives package resolves acquisition and product metadata. The imagery package handles native windows, masks and contextual display. Core records keep search history, investigation identity, resource links, portable archives and exports separate. Never bundle a working directory or validate removal on original data.

## Rebuild the documentation

Edit [the Markdown manual](USER_MANUAL.md). It is the only manual source. Keep each logical paragraph on one line. The HTML page comments preserve the approved 37-page organisation. Keep each table on one page, repeating headers across page breaks. Headings supply navigation targets. Use the same styles for additional pages, renumber the page comments and review the rendered result. The PDF is built with ReportLab and uses the DejaVu fonts shipped in the specified Matplotlib wheel.

```powershell
py -3.13 -m venv .docs-env
.\.docs-env\Scripts\python.exe -m pip install reportlab==4.4.9 matplotlib==3.10.8
.\.docs-env\Scripts\python.exe tools\validation\build_manual.py
```

Close any viewer locking the existing PDF first. An optional last argument selects another destination. Inspect every page and follow the contents links before committing. Keep [source credits](DATA_SOURCES.md) with the figures. The reference edition retains the approved order, narrative, illustrations and page boundaries. Small differences include line wrapping, the concept diagram rendered with tables, the Windows download name and the packaged Help command.

## Build a native package

Use a fresh Python 3.13 installation on the target architecture. [PyInstaller](https://pyinstaller.org/en/stable/operating-mode.html) creates a native folder distribution. Separate libraries allow replacement and avoid unpacking on each launch. The build uses the existing pinned application requirements plus pinned packaging tools. On Windows run the following from the project root.

```powershell
py -3.13 -m venv .build-env
$p = '.\.build-env\Scripts\python.exe'
& $p -m pip install --only-binary=:all: -r tools/distribution/requirements.txt
& $p -m pip install --no-deps -e .
& $p -m pip check
& $p -m unittest discover -s tests -v
& $p tools/distribution/build.py
& $p tools/distribution/verify.py dist/MarsExplorer --online
& $p tools/distribution/archive.py
```

Use a fresh output directory. PyInstaller replaces its own previous build. For macOS and Linux substitute a native environment and interpreter. Pass `dist/MarsExplorer.app` for the macOS verification. Linux has an optional `desktop-entry.py` helper for users with Python who want a desktop launcher in a permanent location. The program itself runs directly from the extracted folder. The original vector drawing is the `site` branch of `icon` in `gui/panels.py`. Run `python tools/distribution/icons.py` with the build environment to regenerate PNG, ICO and ICNS assets. No artwork service is needed.

The public tests include synthetic and loopback subset tests. Replay tests skip without their independent archive captures. The separate bundle check uses temporary data. It renders Qt, opens Jeanne, checks the manual and icon, creates and reads masked rasters and an ISIS3 cube, transforms Mars coordinates and exercises portable investigations and ordinary ZIP export. The optional `--online` adds one USGS metadata request. Unpack the actual archive and repeat verification outside the checkout. Check the default launch, icon, display scaling and security prompts on a representative desktop. Retain the relevant licence and corresponding source links when updating dependencies.

## Release process

1. Review the proposed version, licensing, provider credits, screenshots, database boundaries, test results and documentation. Review the actual Git tree and history for private information. Keep developer environments, research inputs and runtime files out of the distribution.
2. In GitHub **Actions → Native packages → Run workflow**, select the reviewed branch. This manual workflow uses standard GitHub-hosted runners for Windows x64, Apple Silicon, Intel Mac and Linux x64. The second job for each architecture downloads the archive on another runner without checking out the repository. It verifies the checksum and runs the bundled smoke test. Ubuntu uses a virtual X desktop with the Qt system libraries listed in the [platform workflow](../.github/workflows/platform.yml). Choose a single platform in the workflow form to repeat an individual build. A failed or skipped platform is not validated.
3. Download successful package artefacts, unwrap the outer Actions container, check the archive against its SHA-256 and inspect contents and metadata. Identify exact OS and architecture, limitations and whether a physical machine has been tested. Do not publish unsuccessful candidates.
4. If signing is available, sign before archiving and test the final signed files. Windows distribution signing needs a trusted code-signing identity. For a Mac release outside the App Store use Developer ID, hardened runtime, Apple notarisation and stapling. See [Microsoft guidance](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation) and [Apple guidance](https://support.apple.com/en-us/102445). The automated builds do not install paid certificates.
5. In **Releases → Draft a new release**, choose a new approved tag at the verified commit. Check existing refs first. Attach validated application archives, their checksums and the PDF. Include installation steps and accurate support status. Verify the draft before publishing. Check release downloads, hashes, links and images as an unauthenticated user. Preserve published tags and files.
