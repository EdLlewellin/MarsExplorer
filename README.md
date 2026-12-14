# MarsExplorer

Investigate a place on Mars across multiple orbital observations. Start from a catalogue of possible cave entrances or choose your own coordinates. Compare how a feature looks under different lighting, inspect the scientific pixels and keep the images, questions and evidence together.

[Find Jeanne in the quick start](docs/USER_MANUAL.md#1-find-jeanne-and-retrieve-a-hirise-image) Â· [User manual](docs/USER_MANUAL.md) Â· [Download PDF](docs/MarsExplorer_User_Manual.pdf) Â· [Installation](docs/INSTALLATION.md) Â· [Data and credits](docs/DATA_SOURCES.md)

![Whole Mars with catalogue entries on the Viking basemap](docs/figures/guide-overview.png)

*First launch with the Viking MDIM2.1 background via NASA Mars Trek.*

## What you can do

- Search for HiRISE, CTX, CaSSIS, HRSC and visible THEMIS observations. Review dates, footprints and Sun angles.
- Retrieve native crops and overviews from supported HiRISE, individual CTX and Bern CaSSIS products. Choose whether to obtain large complete sources.
- Inspect stored samples, masks and colour bands. Record apparent positions separately for each image.
- Reopen a study, share a [portable investigation](docs/PORTABLE.md) or [export selected scientific rasters](docs/USER_MANUAL.md#17-exporting-scientific-imagery) for other software.

![Jeanne in a 500 m HiRISE RED crop](docs/figures/guide-red.png)

*HiRISE PSP_004847_1745_RED centred on the feature picked in the CTX mosaic. NASA/JPL/University of Arizona, USGS Astrogeology processing. Local display stretch and marker.*

## Download and open MarsExplorer

1. Go to [GitHub Releases](https://github.com/EdLlewellin/MarsExplorer/releases). For Windows x86-64 choose **MarsExplorer-v4.8d.2-Windows-x86_64.zip** under Assets.
2. Choose **Extract All**. Keep the extracted folder together and double-click **MarsExplorer.exe**. No Python, Git or terminal is needed. The build is unsigned. Check [installation and verification](docs/INSTALLATION.md) before running it.
3. Search the Catalogue for **APC075**, double-click Jeanne and follow the [illustrated tutorial](docs/USER_MANUAL.md#1-find-jeanne-and-retrieve-a-hirise-image).

Windows 11 x86-64 is the reference platform. For other platforms check the actual published assets and validation notes before choosing a download. Advanced users can [install from source](docs/INSTALLATION.md#advanced-installation-from-source) or [build a distribution](docs/BUILD.md).

Keep working data outside the source folder. Back up the closed workspace and any separate sources. Internet access is needed for fresh searches and downloads. Use `--offline` with saved data.

## Interpreting and sharing results

Footprints can contain invalid pixels. Images can disagree geographically even when nearby landforms correspond. MarsExplorer does not register images, confirm caves, estimate reliable cavity geometry or determine exploration safety. False colour and contrast adjustments change the view. Use the stored data for analysis.

MarsExplorer software is available under the [MIT License](LICENSE). See [third-party notices](THIRD_PARTY.md). Catalogue, imagery and provider metadata have separate [sources and terms](docs/DATA_SOURCES.md).

When acknowledging the software, give **Ed Llewellin, MarsExplorer v4.8d.2**, the [project URL](https://github.com/EdLlewellin/MarsExplorer), the exact revision if known and your access date. Cite each scientific product separately.

Use [GitHub Issues](https://github.com/EdLlewellin/MarsExplorer/issues) for problems and suggestions. Include the version, steps, expected result and what happened. Remove private paths, research notes and sensitive locations before attaching anything.
