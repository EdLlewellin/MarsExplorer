# Scientific data and credits

[Manual](USER_MANUAL.md) · [Installation](INSTALLATION.md) · [Project](../README.md)

A search asks **what was observed**. A retrieval asks **which processed file can supply this window**. Background maps answer **where am I**. These services have different release schedules, footprints and terms. Save the query date, product ID and source version alongside the file.

## Catalogue and discovery

**Original catalogue** — G. E. Cushing (2015). *Mars Global Cave Candidate Catalog PDS4 Archive Bundle*. PDS Cartography and Imaging Sciences Node (IMG). [doi:10.17189/1519222](https://doi.org/10.17189/1519222). This is the recommended citation in the [USGS Astrogeology catalogue record](https://astrogeology.usgs.gov/search/map/mars_global_cave_candidate_catalog_v1_cushing).

**MarsExplorer derivative** — The bundled CSV contains 1,062 candidate records derived from the Cushing catalogue. The local correction aligns a mislabelled header with the rows, supplies signed longitude and adds geographic box labels. Box membership is approximate. Retain the original ID, comments and position separately from your assessment. Published diameter or depth fields are inherited information. MarsExplorer has not measured them. Cite [Glen Cushing’s Mars Global Cave Candidate Catalog v1](https://astrogeology.usgs.gov/search/map/mars_global_cave_candidate_catalog_v1_cushing) and identify the local derivative. Consult the [PDS record](https://doi.org/10.17189/1519222) and [USGS credit guidance](https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits). The local table is not a certified republication of the archive version.

[PDS Mars Orbital Data Explorer](https://ode.rsl.wustl.edu/mars/) at Washington University in St Louis supplies product identifiers, dates, outlines, links and available archive geometry. The application queries selected collections via [ODE REST](https://oderest.rsl.wustl.edu/live2/). Archives can lag acquisitions. An empty, clipped or incomplete search cannot establish absence. Cite the mission, instrument team, product and archive for each observation. Check individual record terms before sharing metadata compilations.

| Instrument and mission | Approximate scale used for orientation | What the search represents |
|---|---|---|
| HiRISE, Mars Reconnaissance Orbiter (MRO) | 0.25–1 m | Reduced Data Records. RED and COLOR can share a viewing event. |
| CTX, MRO | 5–6 m | Experiment Data Record. The local projected product comes from a separate service. |
| CaSSIS, ExoMars Trace Gas Orbiter | 4–5 m | Calibrated and derived scene records. The Bern index adds independent footprint information. |
| HRSC, Mars Express | 10–20 m, variable | RDRV4 records for discovery. No local retrieval here. |
| THEMIS, Mars Odyssey | About 18 m, variable | Visible georeferenced VGEO1, VGEO2 and VGEO4 records only. No thermal analysis. |

These ranges are the application's nominal instrument hints. Verify actual grid spacing in Properties. For mission context see [NASA’s MRO instruments](https://science.nasa.gov/mission/mars-reconnaissance-orbiter/science-instruments/) and the [ESA Planetary Science Archive](https://www.cosmos.esa.int/web/psa). PSA provides access to mission products and documentation. This release does not automatically process arbitrary PSA downloads.

## HiRISE from USGS Astrogeology

Use the [USGS uncontrolled observations collection](https://stac.astrogeology.usgs.gov/docs/data/mars/uncontrolled_hirise/). STAC is a searchable asset catalogue. Cloud-optimised GeoTIFFs (COGs) let the reader request parts of a file. Coverage is targeted. ODE and USGS holdings may differ. A matching observation ID does not guarantee identical processing.

- **RED** supplies fine monochrome structure. Preserve the DN, NoData, scale, offset and mask of the distributed projected raster. A decimated overview averages samples.
- **COLOR** covers a narrower strip. The examined Jeanne grid is about 0.2501 m per pixel. Its near-infrared, red and blue-green channels support enhanced false colour. These processed numbers are unsuitable for assuming natural colour or calibrated reflectance. Examine validity by band. Stored overview levels are resampled.

The morning RED and enhanced false-colour CaSSIS illustrations show MY34_001925_187_0, ESA/Roscosmos/CaSSIS via the University of Bern, in the original unregistered geometry. MarsExplorer applies the displayed stretches. See the Bern terms below.

The guide’s HiRISE screenshots use [PSP_004847_1745](https://www.uahirise.org/PSP_004847_1745), RED, credited to **NASA/JPL/University of Arizona** with USGS Astrogeology processing and local display stretches and markers. [HiRISE usage guidance](https://www.uahirise.org/media/usage.php) covers image credit. The [USGS data listing](https://registry.opendata.aws/nasa-usgs-mars-hirise/) identifies CC0 for the collection. This does not license unrelated material on linked sites. Preserve processing history and consult the product record when republishing.

## CTX from Arizona State University

For individual acquisitions use the [ASU Mars data portal](https://global-data.mars.asu.edu/) and select CTX. The application connects the full acquisition identifier to a projected full-resolution representation. It can use verified local strips, bounded native PNG windows and, where supported, TIFF byte ranges. For a native subset the objective is exact scalar values and placement on the ASU processed grid. Do not treat these bytes as raw detector measurements. Check actual spacing and version per strip. The Jeanne example P10_004847_1721_XI_07S118W has 4.99171 m stored pixels.

Remote subsets cannot establish an original validity mask from visible zeros. The map option for row-edge zeros can suppress real dark terrain. Inspect the file with that assumption removed. A TIFF length and prefix match provide limited identity evidence. Preserve full digests when possible. Credit **NASA/JPL/MSSS** for MRO CTX and identify ASU’s processing and service. Check permission for the particular derived product before redistributing it. Avoid repeated large requests.

## Context from Mars Trek

The [Murray Lab CTX mosaic](https://murray-lab.caltech.edu/CTX/) is served here as the beta01 layer through [NASA Mars Trek](https://trek.nasa.gov/mars/). Its nominal 5 m global grid combines observations taken at different times. The map requests scale-dependent tiles and caches them. Zooming cannot restore original acquisition geometry or remove seams. Distinguish this service version from newer mosaic releases.

The cover and Figures 2 and 3 show the Viking background or CTX mosaic served through NASA Mars Trek. The Viking MDIM2.1 colour background provides broad regional orientation. The source layer name describes about 232 m sampling, while the assembled low-zoom background is much coarser, about 10 km per pixel. Neither background enters scientific exports. Credit the respective missions and map producers, including Murray Lab/Caltech for the CTX mosaic, and NASA Trek for distribution. Check layer-specific terms before reproducing tiles.

## CaSSIS from Bern

[University of Bern CaSSIS](https://www.cassis.unibe.ch/) provides an acquisition log, matching footprint archive and projected stage3 products. The local [inventory procedure](INSTALLATION.md#optional-bern-inventory) was checked with the 28 March 2025 snapshot, covering 4 April 2018 to 3 August 2024. This is a dated subset of mission time. Overlap with a colour polygon does not validate every channel. Newer or differently packaged data can be unsupported.

The application works with supported attached ISIS3 cubes on a 4 m grid. It can retain the package and cube and derive multiband GeoTIFFs. The complete transfer can be required even for a small crop. Check the actual filters, order, masks and special values. Reject nonfinite Float32 values and the ISIS special bit patterns described in the export README. Keep units unverified unless the applicable label and calibration documentation establish them. Framelet assembly, projection, calibration and illumination can all influence comparisons. See [Thomas et al. (2017), CaSSIS instrument description](https://doi.org/10.1007/s11214-017-0421-1).

Bern specifies **ESA/Roscosmos/CaSSIS** and CC BY-SA 3.0 IGO for CaSSIS images released on its [public website](https://www.cassis.unibe.ch/). Verify separate terms for scientific packages, indexes and derived crops before passing them on. A website credit alone does not establish those permissions.

## Geometry and reproducibility

The map uses planetocentric latitude and east longitude. Inspect each product’s body definition, projection, affine grid and geodetic control. A native crop preserves the provider's processed grid. Overviews are resampled. Adjacent projected pixels need not represent the same ground distance everywhere. Display intensity is affected by stretch. A composite can hide valid samples from an individual band.

Distinguish archive angles from estimates at the search point. Solar azimuth runs clockwise from north. Local true solar time is longitude-dependent. See the [NASA Mars24 algorithm notes](https://www.giss.nasa.gov/tools/mars24/help/algorithm.html). Local relief can change the actual lighting of a wall.

At Jeanne, corresponding surrounding terrain in MY34_001925_187_0 and MY35_014165_353_0 differed from the [PSP_005770_1745](https://www.uahirise.org/PSP_005770_1745) comparison by about 1.4 and 0.9 km respectively in the north–south direction, with opposite signs. These site-specific comparisons provide context for the [tutorial](USER_MANUAL.md#3-explore-different-illumination-and-colour). They give neither an absolute position error nor a reusable correction. Preserve separate picks and report how correspondence was judged.

Record query date, observation time, provider, grid, masks, crop window, source digest where known, software version and all later processing. A light archive can describe an exact request whose original inputs are no longer available. Retain full evidence when permitted. Software terms do not replace provider terms.
