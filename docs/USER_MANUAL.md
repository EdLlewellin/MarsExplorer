<!-- page 1 -->

SCIENTIFIC DESKTOP APPLICATION · VERSION 4.8D.2

# MarsExplorer

User manual

Discover, examine and share orbital observations of the Martian surface.

![MarsExplorer on first launch](figures/guide-overview.png)

*On first launch, the catalogue provides a starting point for exploring Mars. Global background: Viking MDIM2.1 via NASA Mars Trek.*

**Windows reference edition · 14 December 2026**

Includes a step-by-step investigation of Jeanne (APC075), a complete reference to the application’s controls, and guidance on the use and interpretation of scientific imagery.

<!-- page 2 -->

## Contents

Start with the introduction and the Jeanne tutorial if you are new to MarsExplorer. The reference sections are intended for use alongside the application.

### Introduction

- [About MarsExplorer](#about-marsexplorer)
- [How an investigation is organised](#how-an-investigation-is-organised)

### Part I · Quick start

- [1. Find Jeanne and retrieve a HiRISE image](#1-find-jeanne-and-retrieve-a-hirise-image)
- [2. Examine independent CTX observations](#2-examine-independent-ctx-observations)
- [3. Explore different illumination and colour](#3-explore-different-illumination-and-colour)
- [4. Build a record of your investigation](#4-build-a-record-of-your-investigation)
- [5. Save, share and export your work](#5-save-share-and-export-your-work)

### Part II · Reference

- [6. Workspace and map navigation](#6-workspace-and-map-navigation)
- [7. Catalogue, investigations and history](#7-catalogue-investigations-and-history)
- [8. Discovering observations](#8-discovering-observations)
- [9. Footprints and observing geometry](#9-footprints-and-observing-geometry)
- [10. Retrieving scientific imagery](#10-retrieving-scientific-imagery)
- [11. HiRISE RED and COLOR](#11-hirise-red-and-color)
- [12. Individual CTX imagery](#12-individual-ctx-imagery)
- [13. CaSSIS imagery](#13-cassis-imagery)
- [14. Layers, contrast and raster inspection](#14-layers-contrast-and-raster-inspection)
- [15. Managing scientific files](#15-managing-scientific-files)
- [16. Portable investigations](#16-portable-investigations)
- [17. Exporting scientific imagery](#17-exporting-scientific-imagery)
- [18. Background activity and diagnostics](#18-background-activity-and-diagnostics)

### Appendices

- [A. Data sources and scientific limitations](#a-data-sources-and-scientific-limitations)
- [B. Keyboard and mouse controls](#b-keyboard-and-mouse-controls)
- [C. Optional command-line options](#c-optional-command-line-options)
- [D. Troubleshooting](#d-troubleshooting)
- [E. Glossary](#e-glossary)

<!-- page 3 -->

## About MarsExplorer

MarsExplorer is a scientific desktop application for the investigation of features on the Martian surface. It brings together observations from different orbital instruments and provides a means of obtaining, examining and organising the imagery associated with a particular site.

The software was developed initially to support research into possible Martian cave entrances. An opening that appears dark in one image may look quite different when illuminated from another direction, or when viewed from a different angle. Establishing whether a feature is a genuine cave entrance, constraining the geometry of the cavity beneath it, and assessing its potential suitability for robotic exploration all require evidence from more than a single observation. MarsExplorer is intended to make that evidence easier to acquire and evaluate. The same approach can be applied to craters, lava flows, fractures and other Martian landforms.

### The investigation as a scientific record

The application is organised around **investigations** rather than simply around a map. An investigation is a persistent record of a site: it retains the observations you discover, the imagery you choose to examine, the feature positions you identify and the notes you make. You can move around the planet or visit other investigations without losing that record. Imagery can belong to more than one investigation without requiring duplicate files.

A central design principle is that the scientific data should be preserved independently of their display. Changing the brightness of an image, for example, does not change the original pixel values. Similarly, the apparent position of a feature in one image is recorded without changing its published catalogue coordinates. This separation is particularly important when comparing images from different instruments, which may not agree geographically.

MarsExplorer is not intended to replace a general-purpose GIS or a planetary image-processing package. This release provides the tools for discovering, retrieving, examining, curating and sharing observations. It does not register images, reconstruct cavities, determine their depths or establish whether they are suitable for exploration. You can export selected imagery for more specialised analysis in other software.

### Before you begin

This manual describes MarsExplorer v4.8d.2, using the tested Windows application. The interface is the same starting point whether you run a packaged release or launch from source.

**Choose how to install MarsExplorer**

Visit the [GitHub Releases page](https://github.com/EdLlewellin/MarsExplorer/releases) and look for a packaged application for your operating system and processor. If one is available, download the appropriate release asset (rather than GitHub’s automatically generated source-code ZIP), follow the release-specific installation or extraction instructions, and open MarsExplorer as you would any other desktop application. A packaged distribution is the simplest route for most researchers and students.

For Windows x86-64, extract all of `MarsExplorer-v4.8d.2-Windows-x86_64.zip` and double-click `MarsExplorer.exe` inside the extracted folder. Keep the entire folder together. If no suitable package is listed, or if you want to inspect or modify the code, follow the source-installation instructions in the [repository](https://github.com/EdLlewellin/MarsExplorer) and its companion [docs/INSTALLATION.md](INSTALLATION.md). These explain the Python environment, launch procedure, optional CaSSIS inventory and storage configuration. Windows is the established test platform; check the release notes for support on other systems.

<!-- page 4 -->

Further data-source references and credits are in [docs/DATA_SOURCES.md](DATA_SOURCES.md); the portable investigation format is described in [docs/PORTABLE.md](PORTABLE.md).

You will need an internet connection to discover new archive records and retrieve new imagery. Once the relevant records and files are stored locally, much of the work can be undertaken offline. For a first installation, the default workspace is suitable for Part I. If you already have research data, consider using a separate practice workspace (Appendix C) so you can experiment without affecting your existing investigations. Some screenshots were taken offline using previously retrieved data; an **Offline** indicator or **Saved windows only** message in an illustration refers to that session, not to the recommended mode for a first retrieval.

### How an investigation is organised

Understanding the relationship between the observations and the files makes most of the application easier to use.

| Catalogue entry | → Investigation |
|---|---|
| Published location and ID | Reference, notes, picks and evidence; can also begin at independent coordinates |

↓ discover observations

| Acquisition | → Archive products |
|---|---|
| One instrument view at a particular time | e.g. HiRISE RED and COLOR |

↓ retrieve resources

| Complete source | Native crop | Overview |
|---|---|---|
| Whole distributed image | Selected part of its stored grid | Resampled for context |

*Figure 1. An investigation links scientific resources to a research site. Several products can originate from the same acquisition, and several files can be retrieved from the same product. A local file can be associated with more than one investigation.*

You can start an investigation from a catalogue entry or at a location of your own choosing. Each investigation has a **working reference**: the geographic anchor used for many searches and retrievals. It initially corresponds to the catalogue position, but you can change it without changing the original entry. A temporary map point lets you choose a different location for an individual operation.

An **acquisition**, or observation, is an instrument view obtained at a particular time. An archive **product** is a distributed representation of that observation. For instance, the RED and COLOR products from a HiRISE acquisition share the same observing event. They should not be counted as two independent lighting conditions. Each product can give rise to several local **resources**, such as a complete source image, native-resolution crops and a reduced-resolution overview.

Finally, an **apparent feature position** records where a feature appears in a particular raster. It is not necessarily the true position on the ground. The catalogue position, working reference and apparent positions remain distinct throughout an investigation.

<!-- page 5 -->

PART I

## Quick start

Follow a complete investigation of Jeanne, from discovery to sharing.

## 1. Find Jeanne and retrieve a HiRISE image

Jeanne (catalogue ID APC075) is a dark, approximately circular pit on the Martian surface. It is a good example for learning to use MarsExplorer because it has observations from several instruments and its appearance can be examined under different illumination conditions. One of the first things you will notice is that the feature is not exactly at the catalogue position.

### Launch and find the candidate

1. Open MarsExplorer using the application supplied with your release, or launch it from source as described in the installation guide. On a fresh installation there is no active investigation. Allow the Viking background to load. Press **Ctrl+1** to arrange the panels in the Discovery layout and **Home** to fit the planet in the map.

If you already use MarsExplorer and want to keep the exercises separate, see Appendix C for an optional practice workspace.

2. In the **Catalogue** panel, type APC075 into the search field. Double-click the matching row (or click **Open investigation**). The investigation header should show APC075 and the original position, 5.53320° S, 241.39310° E. Leave the working reference at this position for the first three tutorials.

3. In the **Layers** panel, make sure **CTX mosaic** and **Scale** are enabled. Press **T** to centre the map on the reference, then zoom in with the mouse wheel until the scale bar is around 500 m. Allow the background tiles to sharpen. The dark circular feature is southwest of the yellow catalogue marker. Drag it towards the centre of the map.

![Jeanne in the CTX mosaic](figures/guide-jeanne.png)

*Figure 2. Jeanne in the CTX contextual mosaic before retrieving a high-resolution image. The dark feature and the catalogue marker are visibly separated. MRO CTX: NASA/JPL/MSSS; Murray Lab/ Caltech mosaic via NASA Mars Trek.*

<!-- page 6 -->

### Find the observations

4. In **Observations**, tick **HiRISE** and **CTX**, leaving the other instruments unticked for this first search. Set the search half-width to ±1 km and click **Find observations**. The search is centred on the investigation reference, not the current map centre. When Activity finishes, review the returned products and footprints.

5. Expand the HiRISE acquisition PSP_004847_1745, and select its PSP_004847_1745_RED product. Press **Ctrl+I** to see its metadata in Properties. Click **Sun** to display the illumination geometry of the returned observations. If needed, zoom out to view the selected footprint, then return to Jeanne.

### Retrieve the high-resolution crop

6. With the RED product still selected, right-click the dark feature in the CTX mosaic and choose **Crop selected product here**. In the retrieval dialogue, select **Native crop at map point** and enter a width of 500 m. For a reproducible starting position instead of picking with the mouse, press **Ctrl+G**, enter -5.5365165, 241.3859000 (latitude, east longitude), press **Ctrl+R**, and choose **Native crop at map centre** with the same width.

7. Confirm the request. Once the crop has arrived, select it in Layers and choose **Imagery → Zoom to extent**. You should see the pit in much finer detail, with the contextual mosaic beneath the crop. In Properties, untick **Automatic stretch** and try setting Black to 190 and White to 1023. These values illustrate a useful stretch for this particular image; other images may need quite different settings.

![Jeanne in a 500 m HiRISE RED crop](figures/guide-hi-rise.png)

*Figure 3. The result of the first retrieval, shown in the full MarsExplorer workspace. The 500 m HiRISE RED crop (yellow outline) is selected in Layers at left. The Observations panel below the map links the file to its archive product; Properties at right shows its scientific metadata and contrast controls. The green map point is the crop centre. The yellow APC075 marker is outside the crop, to the northeast. The Sun plot at lower right shows the available observing geometries. PSP_004847_1745_RED: NASA/JPL/University of Arizona, USGS Astrogeology; contextual CTX as in Figure 2.*

<!-- page 7 -->

### Inspect the stored pixels

8. With the crop selected, press **Ctrl+E** to open the native raster inspector, then **1** to view at native scale. Pan to the rim of the pit and note a stored pixel value in the status line. Restore automatic contrast and examine the same pixel again. Its appearance may change, but the stored value should not.

At this point you have a scientific image associated with an investigation, rather than just a view of the map. You can return to the Map tab whenever you wish. Notice also that a small crop centred on the original catalogue coordinates would have missed the pit. This is a common reason to examine a wider context before selecting a small region of interest.

## 2. Examine independent CTX observations

The contextual mosaic is useful for finding a feature, but it is assembled from many observations. To compare lighting and morphology scientifically, retrieve imagery from individual acquisitions. In this exercise, you will obtain two CTX crops of the same area without routinely downloading entire strips.

1. Return to the Map tab. In Observations select P10_004847_1721_XI_07S118W, checking the full CTX acquisition ID. Turn off **CTX mosaic** in Layers so that the individual scientific images are easier to distinguish from the background.

2. Press **Ctrl+R** and choose **Native crop at reference**. Set the width to 1500 m and tick **Remember this area for subsequent observations**. Confirm the request. If asked to accept a new source grid, review the reported origin and scale first. For this exercise, decline a complete-strip download if the subset is unavailable.

<!-- page 8 -->

![Individual CTX retrieval](figures/guide-ctx.png)

*Figure 4. Individual CTX retrieval options. Set the size to 1500 m for this exercise (the illustrated dialogue shows 5000 m). The remembered-area option lets you repeat the geographical request for another acquisition.*

3. If the crop is not already available locally, MarsExplorer attempts to retrieve a small lossless subset from ASU’s projected CTX image. A small request avoids the need for a whole-strip transfer in most supported cases. Watch the Activity panel for progress.

4. Select a different acquisition, such as P12_005770_1722_XI_07S118W if it appears in the results. Press **Ctrl+Shift+R** to retrieve imagery at the remembered area. Compare the acquisition dates and Sun positions. When finished with this sequence, choose **Imagery → Clear retrieval area and restore layers**.

5. Use the layer checkboxes to alternate the images, or bring the selected layer to the top using **Alt+Up**. Open an inspector with **Ctrl+E** and press **1** to examine its native pixels. Remember that different resolutions imply different ground widths at the same pixel magnification.

6. Identify a distinctive small crater, ridge or bend visible in both acquisitions. Right-click it in one image and select **Save apparent feature position**, checking the supplying source before confirming. Repeat the pick in the other image. Record the landmark and any uncertainty in Notes.

The two crops nominally represent the same area, but the images may be displaced relative to one another. A remembered retrieval area does not register the images, and neither does changing their layer order. Comparing persistent features in the surrounding terrain is a better way of establishing correspondence than relying on geographic coordinates or shadow boundaries alone.

<!-- page 9 -->

## 3. Explore different illumination and colour

CaSSIS is particularly useful for investigations in which observations taken at different times of the Martian day are needed. At Jeanne, its morning view provides a markedly different illumination direction to the more usual afternoon MRO observations. This part of the tutorial is optional: the first retrieval of an individual CaSSIS scientific source can require considerably more storage than a CTX or HiRISE crop. You can proceed directly to the HiRISE colour exercise if you prefer.

### Discover the CaSSIS views

1. Obtain and import the optional University of Bern inventory as described in the installation guide. Keep the original investigation reference at APC075. Choose **Imagery → Find Bern CaSSIS** and search at the reference. This search uses a local footprint index and can run offline once the inventory is installed.

2. With the March 2025 snapshot, the following two views are returned. Select each in turn and examine the **Sun** plot. The first view was illuminated from the east-northeast; the second from the west. The values are approximate estimates at the investigation site.

| Observation | Earth date | Local solar time | Sun azimuth | Sun elevation |
|---|---|---|---|---|
| MY34_001925_187_0 | 29 Apr 2018 | 09:30 | 74° | 51° |
| MY35_014165_353_0 | 25 Jan 2021 | 13:34 | 276° | 66° |

![Bern search and Sun plot](figures/guide-discovery.png)

*Figure 5. The local Bern search at Jeanne. The observation table and footprint are linked to the Sun plot, which shows the contrasting illumination directions. This screenshot illustrates discovery before adding a CaSSIS scientific image to the map.*

<!-- page 10 -->

### Retrieve the morning image and locate the pit

3. Select MY34_001925_187_0. Press **Ctrl+R**, choose a native crop at the investigation reference and set the width to 5000 m. Use a relatively wide window for the first retrieval: the feature may be a considerable distance from the catalogue point in this product.

4. Review the complete-source prompt. In the tested examples the morning package was about 132 MiB, plus 376 MiB expanded; the afternoon package was about 159 MiB, plus 594 MiB expanded. Allow additional temporary space. If you accept the transfer and storage requirements, proceed with the download. A verified local cube can instead supply new crops offline. Reducing the initial crop width does not avoid the need for the source package.

5. Zoom to the extent of the resulting 5 km crop. In Properties select the RED band. Use persistent small craters and the ridge to the southeast to orient yourself. Check the pattern of surrounding features against your earlier imagery before identifying the dark pit. The following apparent positions provide useful visual starting points; they are not revised catalogue coordinates.

| CaSSIS image | Latitude (°) | East longitude (°) |
|---|---|---|
| Morning | −5.515823 | 241.384019 |
| Afternoon | −5.554695 | 241.383883 |

Use **Ctrl+G** to navigate to one of these locations, entering latitude first. If you obtain the afternoon view as well, examine it in the same way. Prior comparisons with HiRISE at Jeanne found northward shifts of opposite signs, approximately 1.4 km and 0.9 km in magnitude. These are relative image differences, not absolute position corrections to be applied to other data.

![Morning CaSSIS RED and original APC075 marker](figures/guide-morning-red.png)

*Figure 6. Jeanne in the morning CaSSIS observation MY34_001925_187_0, displayed in the RED band. The dark pit lies northwest of the yellow APC075 marker; the map retains the original source coordinates. The Sun plot shows the two available illumination directions, and Properties identifies the selected band and its display limits. CaSSIS: ESA/ ExoMars TGO, University of Bern.*

<!-- page 11 -->

### Examine the spectral bands

6. In Properties, alternate between individual bands and **Enhanced false colour**. You can also choose **Custom RGB** and assign bands to the three display channels. Observe the differences in appearance, remembering that display stretches and wavelength ranges differ. No absolute reflectance calibration has been established here for the CaSSIS stored values.

![Jeanne in enhanced false colour](figures/guide-morning-colour.png)

*Figure 7. A closer view of the same morning observation in enhanced false colour. In Properties, NIR drives screen red, RED drives screen green and BLU drives screen blue. Each channel has its own display limits. This is a display of the stored multiband data, not natural colour. CaSSIS: ESA/ExoMars TGO, University of Bern.*

### Try HiRISE colour

7. Press **T** to return to the original reference. Repeat the HiRISE search if necessary, then select PSP_004847_1745_COLOR. For a small demonstration, request a 100 m native crop at the reference. This crop is intended to demonstrate the colour controls and band validity, rather than to centre the pit itself.

8. Examine NIR, RED and BLUE-GREEN separately, then view the false-colour composite. Where all three channels are not valid, a gap may appear in the composite even though some of the individual bands contain useful data.

You now have the means of comparing views obtained under different lighting and in different spectral bands. Changes in rim brightness or apparent shadow extent are useful observations, but neither a difference in brightness nor a difference in position establishes that the terrain has changed.

<!-- page 12 -->

## 4. Build a record of your investigation

So far you have retrieved files and examined them. The next step is to record which observations are useful and why. This is what allows you, or another researcher, to return to the site and understand the basis of your interpretation.

### Record names, notes and positions

1. Confirm that APC075 is active, then choose **Investigation → Rename investigation**. Enter a descriptive name such as Jeanne – illumination comparison. The underlying catalogue ID remains unchanged.

2. Press **Ctrl+N** to open Notes. Describe your question, the product IDs and bands you examined, and your evidence for matching particular landmarks. Record plausible alternative explanations as well as your preferred interpretation. Tick **Assessed by me** when you have finished the review. The assessment tick records that you have reviewed the investigation; it does not classify the feature as a confirmed cave.

3. On the map, enable only the scientific image you intend to document. Right-click an identifiable feature, check the supplying raster and choose **Save apparent feature position**. Confirm the pick, and repeat in a second image if appropriate. Open **Investigation → Investigation record** to see the evidence retained for the site.

4. If a different location would be a more convenient centre for future searches, right-click it and choose **Set investigation reference here**. Press **T** to centre on the new reference. The purple working reference may now lie apart from the yellow catalogue marker. To revert, choose **Investigation → Use original position**. Neither action changes the coordinates of any image or the positions of previously saved picks.

### Organise the associated files

5. Switch the Layers filter to **All imagery**, select a useful local resource and use **Imagery → Associate with investigation** if necessary. Examine its **Associated investigations** list. One file may support several investigations without being duplicated.

6. Untick a layer to hide it. To practise removing an association, choose **Remove from current investigation** on a practice resource. Find the same file in All imagery and associate it again. Do not choose **Delete local imagery** for this exercise: that operation may permanently remove a file used in other studies.

7. Open another catalogue entry. Press **Ctrl+H**, find Jeanne in History by name or ID and double-click the saved entry. Confirm that your notes, reference and investigation record are still available.

## 5. Save, share and export your work

MarsExplorer supports two quite different ways of sharing work. A portable investigation is intended for somebody who will continue the study in MarsExplorer. A scientific imagery export is intended for analysis of the selected rasters in other software. Both are useful, and neither replaces a backup of your entire workspace.

<!-- page 13 -->

### Save a portable investigation

1. Open Jeanne, review the associated imagery (including hidden layers) and remove anything private that you do not wish to share. Choose **Investigation → Save portable investigation**.

2. Choose **Light**, review the inventory and save Jeanne-light.marsinvestigation. The file contains the investigation record, expected resource identities, available retrieval recipes and display settings, without the scientific imagery.

3. Repeat using **Full** and a different filename, such as Jeanne-full.marsinvestigation. Review the archive size. Include additional retained originals and packages only if they are useful, available and permitted for redistribution.

![Portable save options](figures/guide-portable.png)

*Figure 8. A light save is suitable for sharing the investigation record before the recipient decides which imagery to restore.*

### Try reopening the saved investigation

4. Choose **Investigation → Import portable investigation**, select the light file and review its preview. For a test in your current workspace, choose an independent imported copy if an identity conflict is reported; do not overwrite your original investigation. Open **Portable investigation report** after importing.

To reproduce a recipient’s experience more closely, use a separate empty workspace in offline mode (see Appendix C). Missing raster files are expected when importing a light file there.

5. Use **Restore portable imagery** to check for eligible local files. If testing in a separate empty workspace, import the full file into another fresh workspace and check that its included rasters can be inspected offline. Otherwise, you can review the full file’s import preview in the current workspace; cancel if you do not want an additional copy. Return to the original Jeanne investigation to continue. See Section 16 for restoration and identity conflicts.

### Export a selection of images

6. Hide one associated layer, then choose **Investigation → Export imagery**. Try **All visible images** and **All images in investigation** to see the difference. Adjust the checkboxes until only two useful crops remain selected. Check the total size and click **Save ZIP**.

7. Extract the archive. There should be two resource rows in imagery_inventory.csv, alongside the scientific imagery, provenance.json, a README and the checksum list. You can open the images in appropriate external software without importing them into MarsExplorer. The exported imagery retains the original stored values and geographical positioning, rather than the appearance on the screen.

You have now completed the principal workflow: discovering and retrieving observations, examining the data, curating an investigation and preserving or exporting the results. Part II provides a reference to the individual commands and their behaviour.

<!-- page 14 -->

PART II

## Reference

Consult these sections for individual commands, retrieval options and scientific data handling.

## 6. Workspace and map navigation

### Arrange the workspace

The investigation header at the top identifies the active study, its position and assessment status. The toolbar provides access to navigation, discovery, retrieval, Sun, History, Properties and Map mode. Hover over a toolbar icon for its command name. The status line at the bottom displays information about the pixel or location beneath the pointer and provides access to Activity.

Drag a panel by its title bar to dock it elsewhere or float it; drag the dividers to change its size. Panels may be arranged as tabs. If you close one, restore it through the **View** menu. There are two workspace presets and a map-only view:

| Command | Effect |
|---|---|
| Discovery (Ctrl+1) | Makes Catalogue, History, Layers and Observations readily accessible. |
| Examination (Ctrl+2) | Gives more room to Layers and Properties while examining imagery. |
| Map mode (F10) | Temporarily hides the panels. Toggle it again to recover the previous arrangement. |
| Reset workspace layout | Restores the Discovery arrangement. |

Window layout and display preferences can persist between sessions. Resetting the arrangement is not the same as resetting scientific working data.

### Navigate the map

Use the wheel or the toolbar magnifiers to zoom and drag with the left mouse button to pan. **Home** fits the whole planet in the map, or the current raster in an inspector. The **1:1** control (shortcut **1**) sets native scale where a scientific raster is selected or being inspected. Map scale is approximate; the native inspector provides the direct source-grid view (Section 14).

**Go to** accepts planetocentric latitude followed by longitude east, in decimal degrees. For example, Jeanne’s catalogue position can be entered as -5.5332, 241.3931. South is negative. A negative signed longitude can be converted to 0–360° east by adding 360°. Right-click a location to set the temporary green map point; press **G** to centre on it, or choose **Copy coordinates** to record its position. Accepting an unchanged Go to entry also centres that point. Press **T** to return to the working reference.

Panning, zooming, coordinate navigation and the temporary map point do not change the active investigation. Click a catalogue marker for its candidate actions, select a footprint edge to examine a product, or click local imagery to select the supplying layer. Check the selection before using a toolbar command, particularly before requesting a crop.

<!-- page 15 -->

### Context and map overlays

The switches below Layers control **CTX mosaic**, **Viking**, **Local imagery**, **Outlines**, **Catalogue**, **Labels**, **Grid** and **Scale**. The contextual backgrounds can load progressively. Use **Imagery → Get Viking basemap** to obtain the global background. The streamed CTX mosaic uses cached tiles where possible; **Tools → CTX diagnostics** and **Retry CTX** relate to that stream, not to individual CTX scientific products.

## 7. Catalogue, investigations and history

### Find a catalogue entry

The catalogue contains possible cave-related features. A catalogue record is a published or derived candidate, not confirmation of the nature of the feature. Search by a fragment of its ID, displayed name, type or comment; the search is case insensitive. Combine the search with filters for feature type, priority (0–3), review state or 2012 box A–I. The box filter indicates membership of a geographical bounding box, not a confirmed match to a feature in the earlier publication. Clear the text and reset the filters to return to the complete list.

Catalogue entries follow record order; the sortable product table is in Observations. Hover over a row for a comment, or right-click for **Catalogue details**, **Open investigation** and **Open and find observations**.

| Status | Meaning |
|---|---|
| Unsearched | No search is recorded. |
| Empty | The recorded search returned no products for the selected collections and area. |
| Products | Search results are available; scientific imagery availability must be checked separately. |
| Incomplete | Some results or refreshes failed. Inspect Query diagnostics. |
| Local | Imagery is linked to the investigation. |
| Assessed | The investigator marked the study as reviewed in Notes. |

### Investigate a location outside the catalogue

Choose **File → Start investigation at coordinates** (also available in Investigation), or right-click the map and choose **Start new investigation here**. Enter a descriptive name and the location as latitude followed by east longitude. Independent investigations are retained just as catalogue-based investigations are. To rename an existing investigation use **Investigation → Rename investigation** or the corresponding History action. Renaming does not change its underlying identity.

### Revisit a study

Open **History** (Ctrl+H) and search by ID or name. Its entries retain saved search times in UTC, product counts, status, local-resource counts, positions, radius and instruments. Double-click an entry or choose **Reopen selected investigation**. An older query can have a different centre from the current reference; its recorded parameters should be checked before interpretation.

<!-- page 16 -->

Use **Notes** (Ctrl+N) to record observations, interpretations and uncertainties; confirm your changes before switching studies. Avoid competing edits in different application windows. **Investigation record** displays recorded evidence, including retrievals and feature positions. To preserve a particular state of the study for future reference, save a dated portable investigation (Section 16).

### Manage geographic anchors and picks

The published catalogue position is not edited by changing the working reference. Use **Set investigation reference here** at a temporary map point to move the working anchor, and **Investigation → Use original position** to restore it. The new reference is used for subsequent reference-centred searches and requests. Previously saved queries and picks retain their own coordinates.

To save an apparent feature position, right-click a location on visible scientific imagery and choose **Save apparent feature position**. Verify the supplying image and recorded information. The selected layer and the visible pixel’s source can differ if several images overlap or a mask reveals an underlying layer. A pick records the source raster position and its apparent geography; it neither registers the images nor establishes the true ground position.

## 8. Discovering observations

### Choose where and what to search

**Find observations** (Ctrl+F) searches at the investigation reference. To explore another location without changing that reference, right-click the map and choose **Find observations near this point**.

The search half-width can be set from 0 to 50 km. For example, ±1 km defines a local search box approximately 2 km across, while a point search tests the centre. This setting controls discovery, not the size of imagery that will subsequently be retrieved. A larger search can include nearby observations that do not contain the target itself.

Tick the desired instruments and start the search. The summary beneath the results identifies the search coordinates, instruments, provider and date. A matching saved query may be available immediately; use **Refresh query** to request current results online. Failed or incomplete responses do not establish that imagery is absent. Open **Investigation → Query diagnostics** for individual collection responses, errors and incompleteness; reducing the region or selecting fewer instruments can help isolate a problem.

### Discovery and imagery are separate operations

The configured discovery routes and scientific retrieval options in this release are summarised below. Instrument selection searches the indicated collections, not all holdings of the respective archives.

| Instrument | Discovery | Scientific imagery retrieval |
|---|---|---|
| HiRISE | ODE RDRV11 and RDR4 | USGS RED and COLOR |
| CTX | ODE EDR | ASU projected strips and subsets |
| CaSSIS | ODE CALSC and DERSC; local Bern inventory | Supported Bern stage3 stacks |
| HRSC | ODE RDRV4 | Discovery only |

<!-- page 17 -->

| Instrument | Discovery | Scientific imagery retrieval |
|---|---|---|
| THEMIS | ODE visible VGEO collections | Discovery only |

ODE is the PDS Orbital Data Explorer. When the Bern inventory is installed and CaSSIS is ticked, the ordinary Find observations command also adds local Bern point matches. An offline search can show these even if there is no saved ODE query. Unresolved ODE CaSSIS records remain metadata-only results.

### Work with the results

Expand an acquisition to inspect its individual products and linked local resources. Different filters or processing representations may belong to the same observing event. Click a column heading to sort the results. Interpret the local status, coverage, nominal metres per pixel, UTC and geometry together; a grouped value of **Varies** indicates that you should inspect the children. Select one specific supported product before requesting imagery. **Imagery → Source page** opens the corresponding provider record in a browser where available.

## 9. Footprints and observing geometry

### Geographical coverage

The coverage selector offers **All coverage**, **Contains target**, **Nearby only** and **Unknown**. These options filter results already returned, rather than perform another search. Use **Selected footprints**, **All footprints** or **No footprints** to control the map outlines.

A footprint represents the provider’s geographical outline of an observation or product, while a local layer outline represents the extent of a stored raster. Neither necessarily describes usable samples. Colour coverage can be narrower than the parent acquisition, and clipped image edges, detector gaps or invalid samples can leave a point without data. Conversely, an observation that falls near the target may be useful for locating the feature in context. Check which query position the coverage classification refers to; this may not be today’s working reference.

### Read the Sun plot

Select **Sun** to open the solar-geometry panel. The plot represents the sky with north at the top and east at the right. Azimuth is measured clockwise from north. A point at the centre represents the overhead Sun; the outer circle represents the horizon. Points farther from the centre correspond to lower solar elevations. Click a point to select its product, or click again to cycle through coincident points.

<!-- page 18 -->

![Sun geometry](figures/guide-sun.png)

*Figure 9. The Sun directions of the observations at Jeanne. Several views cluster towards the west, while one is illuminated from the east. The plot helps identify complementary views.*

| Quantity | Interpretation |
|---|---|
| Solar azimuth | Horizontal direction towards the Sun, clockwise from north. |
| Solar elevation | Height of the Sun above the reference horizon. |
| Incidence angle | Angle between the reference normal and the direction towards the Sun. For the same reference surface, elevation equals 90° minus incidence. |
| Emission angle | Angle between the reference normal and the direction towards the observer. Larger angles may change which surfaces are visible. |
| Phase angle | Sun–target–observer angle. |
| UTC / local solar time | Earth-based acquisition timestamp / position in the local Martian solar day. |

The underlying archive geometry is available in Properties. Some reported angles refer to the image centre; Bern target estimates use the acquisition time and search position. Missing geometry can mean that no point appears on the plot. All derived crops from an observation refer to the same observing event. The plot does not account for the local slope or simulate shadows in the terrain.

For a possible cave entrance, views acquired under markedly different solar directions may provide more useful constraints than several views obtained under nearly identical lighting. A view at high solar elevation may illuminate areas that remain dark when the Sun is low. Neither persistent darkness nor a change in brightness is, in itself, a proof of a laterally extensive cavity.

## 10. Retrieving scientific imagery

### Choose the product and representation

Select a supported product in Observations and click **Retrieve imagery** (Ctrl+R). The dialogue identifies the active investigation, requested product, archive and availability. Check these before proceeding; discovery of an archive record does not establish that a scientific image is available through the supported retrieval route.

<!-- page 19 -->

Choose the appropriate representation from the options offered for that product:

| Representation | When to use it |
|---|---|
| Native crop | For close inspection and quantitative work on the distributed source grid. |
| Decimated overview | To locate a feature or understand its wider context. Values have been resampled. |
| Complete source | For extensive exploration and repeated local cropping, where supported. |

Native crop widths are given in metres across an approximately square region. The requested extent is rounded to source pixels and may be clipped at raster boundaries. Some overview controls instead specify a maximum image side in pixels. Neither setting is a transfer-size quota. A verified local source or an exact existing request can avoid further downloading.

### Choose the centre of the request

| Centre | Location used |
|---|---|
| Reference | Current working reference of the investigation. |
| Map centre | Centre of the map viewport at the time of the request. |
| Map point | Most recent temporary point set by right-clicking. |
| Saved pick (where offered) | A recorded apparent feature position identified by product and time. |

The **Crop selected product here** context command offers the clicked point as the centre for the selected archive product. It does not necessarily retrieve the raster already visible beneath the cursor. Confirm both the selected product and location. For an unfamiliar observation, begin with a wide enough context to find the feature; a narrow crop at the catalogue point may contain valid data but miss the feature entirely.

### Repeat an area across observations

Tick **Remember this area for subsequent observations** in a native request to reuse the centre and width for later acquisitions. Check these settings in subsequent dialogues, since the provider may impose different limits. **Keep current map position and scale** is useful when alternating between images without navigating to each new extent. During a comparison, the result can temporarily take display priority. Choose **Imagery → Clear retrieval area and restore layers** when finished. Changing investigations clears the temporary area.

For CTX, **Retrieve CTX at remembered area** (Ctrl+Shift+R) is a shortcut to the same scientific retrieval operation; it does not produce a separate, lower-quality screening image. Repeating a geographical request is not equivalent to aligning the terrain between observations.

### Monitor retrieval

Confirm a request only after reviewing its size, source identity and storage requirements. Watch Activity for progress or errors. A retrieval submitted for one investigation remains associated with that investigation even if you subsequently switch sites; the resulting resource need not take over the new map view. Sections 11–13 describe the specific pathways and limits for the supported scientific products.

<!-- page 20 -->

## 11. HiRISE RED and COLOR

The High Resolution Imaging Science Experiment (HiRISE) provides the finest-resolution imagery currently available through MarsExplorer. RED is particularly useful for morphology at the scale of an individual pit rim. COLOR adds spectral information over a narrower portion of the acquisition. Both are retrieved from USGS analysis-ready projected products, rather than the original detector arrays.

### HiRISE RED

Select a RED product and choose a native crop at the reference or another offered centre. Native widths range from 10 to 5000 m; a 100 m request is a useful starting point when the feature has already been located. **Decimated full overview** supports a maximum side of 10–8000 pixels and uses averaging. Increasing the native crop width tenfold can increase the number of pixels approximately a hundredfold.

If a matching saved window is available, it can be reused offline. Otherwise MarsExplorer searches the USGS catalogue and obtains the required window from a remote cloud-optimised GeoTIFF (COG). For a known product, or if an ODE match is missing, use **Imagery → Independent USGS RED search** while online. Enter an acquisition ID such as PSP_004847_1745, or leave the field blank to search near the reference. Select an item and confirm the product and centre before retrieval.

![HiRISE RED inspector](figures/guide-red.png)

*Figure 10. A 500 m HiRISE RED crop in the native raster inspector. Unlike the map, this tab allows examination on the stored raster grid. Press 1 for native scale. PSP_004847_1745_RED: NASA/JPL/University of Arizona, USGS Astrogeology.*

### HiRISE COLOR

Select a COLOR child in the observation tree, or choose **Imagery → USGS COLOR by product ID** and enter an exact identifier, for example PSP_004847_1745_COLOR. Native crop widths range from 10 to 2000 m (initially 250 m); a stored reduced overview may also be available. A 100 m native crop is a useful initial test of band validity. The COLOR strip is narrower than the corresponding RED image and may not contain the feature of interest.

<!-- page 21 -->

The remote range reader checks the product metadata, grid and source consistency. Each request must fit the five-million-pixel bound and a limit of 48 ranges totalling 32 MiB, in addition to metadata checks. A permitted width can still exceed a transfer or range limit. Reduce the width or try an overview if necessary. Complete COLOR downloads are not offered through the application.

The three stored bands in the tested USGS colour products are NIR, RED and blue-green. The default enhanced false-colour display maps them to the screen’s red, green and blue channels respectively. This is not a natural-colour image. Inspect individual band validity before interpreting colours or apparent dark areas. The stored COG values, including scale and offset information where available, are preserved in scientific crops; they should not be assumed identical to the original detector samples.

## 12. Individual CTX imagery

CTX observations are especially useful for repeat imaging and local geological context. The global CTX mosaic serves a different purpose: it is a contextual background assembled from many acquisitions and does not have a single observing geometry. Use an individual image when the date, lighting or pixel values matter.

### Native subsets

Select a CTX archive row with an unambiguous acquisition ID, including its complete suffix. ODE describes the raw acquisition; MarsExplorer uses that identity to locate ASU’s projected representation. Choose between representations if prompted.

Native crop widths range from 10 to 30,000 m; start with approximately 1500 m for a small site. MarsExplorer first tries a matching stored derivative, then a verified local full strip, then the remote native subset pathway. The latter retrieves lossless PNG pieces of the projected image and places the samples on the source grid, producing a local scientific crop without downloading the entire TIFF. Requests are bounded by 16 tiles, 16 megapixels, 32 MiB and 240 seconds. If a large remote request exceeds a safeguard, reduce the area first.

The native subset pathway preserves the source values in validated examples, but PNG does not independently communicate the original TIFF’s complete scientific validity-mask semantics. Zero values are retained and are not automatically interpreted as NoData. The optional margin suppression is for display only (Section 14).

### Source information and complete strips

The CTX retrieval and inventory commands provide further options when the ordinary subset request is unavailable, or when a complete strip would be useful.

| Command | Purpose |
|---|---|
| Open acquisition in ASU Viewer | Open the provider’s individual-observation page. |
| Source information and diagnostics | Inspect the available source representation and retrieval information. |
| Check native grid / accept current ASU version | Check projected grid metadata and review a change before accepting the current version. A revised source may affect reproducibility. |

<!-- page 22 -->

| Command | Purpose |
|---|---|
| Check ASU ranges / full size | Test byte-range access and obtain the full source size. Where supported, a versioned range crop at the reference may be offered. This is distinct from the PNG subset mechanism. |
| Verify an existing TIFF in the source folder | Verify a local projected TIFF against the matching acquisition, when offered. A matching length and prefix are weaker evidence than a trusted full digest. |
| Download and retain full source | Explicitly approve a complete transfer, subject to the 512 MiB limit. Allow storage for both the source and any derivatives. |

An eligible local full strip can be displayed and associated directly, or used to make exact native crops. **Decimated overview**, where offered, accepts a maximum side of 10–6000 pixels. The **Imagery → CTX source inventory** command lists source locations, sizes, types, status and shared uses. Merely appearing in the inventory does not make a resource part of the active investigation. To change the source folder, use the corresponding Imagery command (see Section 15).

## 13. CaSSIS imagery

The Colour and Stereo Surface Imaging System (CaSSIS) on the ExoMars Trace Gas Orbiter can observe sites at a range of local times. Its spectral bands and contrasting illumination directions complement HiRISE and CTX. MarsExplorer supports a specific scientific product route through the University of Bern; not every CaSSIS product discovered through other archives is directly retrievable.

### Install and search the Bern inventory

The Bern paired observation log and footprint archive are imported into a local geographical index. Follow the optional Bern inventory instructions in [docs/INSTALLATION.md](INSTALLATION.md) to obtain and import the files. Record the snapshot date. The March 2025 inventory contains observations acquired from April 2018 to August 2024; an absence of coverage in that snapshot does not rule out a later acquisition.

**Imagery → Find Bern CaSSIS** offers a point search at the reference, at a temporary point when present, or at the displayed query centre with saved ODE results. The last option lets you view the corresponding ODE and Bern records together. Choose the reference alone to reproduce the two Jeanne results in Figure 5. The Bern lookup can work offline. It tests geographical footprint coverage, not band-specific pixel validity. Check the provider and coverage of the selected row.

### Choose a scientific representation

The available product options include **Full projected cube**, **Native crop** and **Decimated overview**. A verified local cube can supply new native windows offline. If a local source is not available, the online availability check is followed by an explicit complete-source decision. Limits for these packages are 192 MiB compressed and 950 MiB expanded. Reducing the crop size does not help if the complete source exceeds either limit; another observation may be more suitable.

Native crop width starts at 10 m. The sample-data ceiling of 64 MiB yields maximum widths of 9456 m for three bands and 8192 m for four bands in the tested 4 m grids. Smaller requests can help with this separate crop limit. Overviews use nearest-neighbour sampling.

<!-- page 23 -->

![CaSSIS native crop control](figures/guide-request.png)

*Figure 11. A CaSSIS native crop request. The dialogue gives the source type, centre, proposed width and sample-size estimate. Three bands at 4 m spacing give roughly 1250 pixels across for a 5 km request before clipping.*

**Register retained ARP cube**, and the similar retained COLOR-window option, recognise specific previously fingerprinted research files. These are specialised references to existing files, not general import commands. They keep the files in place; a new user can ignore these options.

### Interpretation

The supported Bern stage3 stacks are distributed projected Float32 products. The stored sampling of 4 m in the tested examples is not the original detector resolution. Different products can use different projection parameters; the actual stored raster grid is preserved. The physical units of the stored CaSSIS values have not been established for quantitative reflectance analysis. Use the multiband controls to examine morphology and spectral appearance, and retain individual masks and band identities. A stereo classification is useful metadata, but it does not demonstrate that a given site has a usable stereo reconstruction.

<!-- page 24 -->

## 14. Layers, contrast and raster inspection

### Select, filter and order layers

Select a row in Layers to work with that resource; its checkbox controls its visibility independently of selection. Double-click the row to zoom to its extent. The context menu provides the appropriate Properties, Source page, inspection, movement, association and file-management commands. **Show linked layers** from an observation and **Reveal observation** from a layer follow the relationship in either direction when the matching query is present.

| Layers filter | Resources shown in the list |
|---|---|
| All imagery | Local inventory, including resources associated with other investigations. |
| Investigation | Resources associated with the active investigation. |
| Map view | Resources in the current map area. |
| Linked layers | Resources matching the observation selection. |

These filters affect the list, not the displayed imagery. To change the map, use the layer checkboxes and the global **Local imagery** switch. Drag rows or use the arrows (Alt+Up/Alt+Down) to move layers. The top row has display priority. **Finest first** reorders the entire stack by pixel spacing, even with a filter active. Order persists between sessions. A temporary retrieval comparison may take priority until cleared.

### Inspect the original scientific samples

An enabled layer may be covered by another or may have invalid pixels through which a lower layer is visible. The status line identifies the actual source beneath the pointer; it is not necessarily the selected layer. Hide competing imagery and inspect the supplying raster before attributing a feature pick or pixel value.

Choose **Inspect raster** (Ctrl+E) for a separate tab in which you can pan and zoom without moving the map. **Home** fits the raster in its tab; **1** requests one stored pixel per physical display pixel. On the geographical map, the native-scale control is approximate because the display involves a geographic view and logical pixels. Viewing an overview at 1:1 does not restore its original native resolution.

Under View, **Show compatible crops in overview inspectors** lets compatible finer crops contribute detail to an overview inspector. Turn this option off when you need to examine the overview alone. Check source ownership in the status line. Close an inspector using the cross on its tab.

### Adjust a single-band image

Select a raster and press **Ctrl+I** to open Properties. The **Automatic stretch** provides initial display limits. For close examination of dark regions, untick it and reduce the White limit gradually, keeping Black below White. Click a numeric value beside a slider to enter an exact stored DN (digital number). Values outside the displayed interval can appear saturated even though the underlying image retains their full numerical range.

<!-- page 25 -->

![Black and white controls](figures/guide-redcontrast.png)

*Figure 12. The single-band controls map a chosen interval of stored values to screen brightness. Changing these limits does not truncate or modify the scientific file.*

### Display and compare spectral bands

The Properties panel provides additional controls for multiband images (Figure 7). **Single band** displays one channel and its own validity information; it is a useful starting point when checking a dark region. **Enhanced false colour** uses the product’s supported default combination. **Custom RGB** lets you choose which stored band drives each of the three display channels.

**Auto** chooses the display limits. Disable it to edit the paired low and high values; **Linked** applies a common edit across channels. **Reset** restores the default settings. Recheck the limits after changing bands, particularly when comparing instruments or products with different stored numerical ranges. The display RGB values are not scientific source values.

Validity can vary between bands. In a tested window of PSP_005770_1745_COLOR, one pixel contained the stored values 0, 689 and 176: the NIR sample was invalid, while the other bands were usable. A three-channel composite requires the selected bands to be valid together. The same pixel can therefore disappear from the composite and remain visible in a RED-only view. Do not assume that a missing sample is simply a very dark surface. The independent validity information and all stored bands are preserved in the scientific resource.

### Estimated CTX margins

**Hide estimated CTX margins** suppresses runs of zero-valued pixels extending inward from CTX row edges in the map display, so underlying images can show through. It is a heuristic: it may hide genuine darkness or fail to remove some margins. Disable it and examine the native raster when the interpretation of a dark region matters. It does not change the stored values, inspection data or scientific export masks.

## 15. Managing scientific files

### Locate and associate resources

Use **Imagery → Manage imagery cache** to examine local scientific files, locations, grid spacing and sizes. The commands allow you to zoom to or inspect resources, associate or detach them, and locate files in Explorer. Although the dialogue uses the word cache, some of these files are valuable scientific data; do not treat them as expendable temporary files.

A managed resource is held under application control; an external reference points to a file retained at its existing location. Keep referenced files stable and separately backed up. A replacement with the same filename is not necessarily the same scientific resource and may be rejected or require new provenance checks.

<!-- page 26 -->

Right-click a layer or a local resource in Observations and choose **Associated investigations** to see which studies use the file. You can search by ID or name. **Open here** switches to a selected investigation while keeping the current map position; confirm the active header before making further edits.

### Hiding, detaching and deleting

These operations have different consequences. Hiding and detaching do not remove scientific files from disk.

| Intention | Action | Consequence |
|---|---|---|
| Clear the view | Untick the layer | File and all associations remain. |
| Include an existing image | Associate with investigation | Adds a link without copying the raster. |
| Stop using the image in this study | Remove from current investigation | Other associations and the file survive. |
| Stop referencing an external file | Remove external reference | Removes the registered reference; external bytes remain on disk. |
| Free disk space permanently | Delete local imagery | Erases a managed resource for all investigations using it, bypassing the Recycle Bin. |

Before removing a resource, close its inspectors and let running jobs finish. Review the confirmation for paths, file sizes, affected investigations and any retained derivatives. A crop may survive the removal of its parent, but generating a new crop can subsequently require another source download. A detached image may still be visible in All imagery; its presence on disk does not reinstate the investigation association.

### Missing files and storage relocation

After a storage change, press **F5** to refresh the inventory. Check the drive, source directory, permissions and resource diagnostics. Reconnect an original source and verify its identity before trying to replace it. **Choose CTX source folder** changes the lookup location without moving any files; for a planned relocation, follow the backup and recovery procedures in the installation guide. Close the application and any other writers before moving or backing up working files.

The automatically managed contextual CTX tile cache is separate from persistent full individual strips and normally has a 2048 MiB disk limit. A private --workspace has its own index and storage arrangements. For long-term preservation, back up both your complete closed workspace and scientific source folders; saving a single portable investigation is not a backup of the rest of your work.

## 16. Portable investigations

A portable investigation is a versioned, unencrypted ZIP-based file with the extension .marsinvestigation. It contains the scientific record of one study, in a form that can be imported into another MarsExplorer workspace. It is separate from the ordinary scientific imagery ZIP described in Section 17.

<!-- page 27 -->

### Choose the contents of a save

Open the investigation you intend to preserve, review the associated resources, set the desired view and display settings, then choose **Investigation → Save portable investigation**. A visible but unrelated image is not part of the save; hidden associated resources count.

| Save mode | Contents |
|---|---|
| Light | Investigation identity, positions, notes, assessment, evidence, saved searches, display state, retrieval recipes where available and expected resource identities. No scientific raster payloads. |
| Full | Light contents plus available verified associated imagery and its validity information. Explicitly associated complete strips or cubes are included. |
| Full with additional retained originals and packages | Also follows retained source dependencies, such as parent strips, cubes and available Bern transport archives. |

Saving does not initiate scientific downloads. Even a light save can take time while files are inventoried and hashed. Check the estimated size, counts and missing-item warnings; a full save cannot recreate a missing parent from a derivative. Choose a destination, confirm any replacement and wait for successful verification before transferring the archive. Keep dated originals where the scientific state matters.

Unrelated investigations, detached resources, the streamed global mosaic, Viking background, general caches, the complete Bern index and personal application preferences are not included. Use a whole-workspace backup for those items.

### Check the archive before sharing

The manifest and checksums are readable within the ZIP container. Notes, labels, picks, assessment, acquisition identifiers and embedded raster metadata may identify a project or researcher. Review the contents before distribution. Check the redistribution rights of every included scientific product. A light save avoids shipping scientific raster files, but can still contain sensitive records.

Use local storage that supports hard links, such as NTFS, with sufficient temporary space. The portable format has limits of 2048 objects, 4 GiB per object and 16 GiB in total. Consult docs/ PORTABLE.md for the detailed format specification.

### Import and resolve identities

Choose **Investigation → Import portable investigation**. A fresh workspace is a good place to review an unfamiliar file. The application checks its structure and hashes and presents a preview of new, reusable and unavailable resources. Review these before accepting.

If the investigation identity is already occupied, the catalogue entry has changed or is not present, consider importing as an independent copy. This retains the supplied original record and coordinates under a separate local identity. Existing investigations are not automatically merged. For conflicting scientific resources, use a separate workspace rather than overwrite earlier work.

After import, open **Portable investigation report** and compare the original and local identities, preserved records and unavailable items. Review History, Notes and the investigation record. A saved query describes the holdings at the time of the original search; a new Find observations request can be used to investigate subsequent holdings. Save subsequent local changes in a new portable file if you wish to exchange them again.

<!-- page 28 -->

### Restore the scientific imagery

Choose **Restore portable imagery** and recheck for suitable local resources first. For an eligible crop or overview, select a saved recipe, inspect the request and confirm. Offline restoration uses available local inputs; online restoration may obtain a bounded subset. Complete sources require the ordinary retrieval dialogue and a separate download decision. For Bern products, install the matching inventory first and recheck after acquiring a source.

| Reported outcome | Interpretation |
|---|---|
| Byte match | The saved file bytes, including expected external validity information, match. |
| Equivalent science | The file encoding differs, but decoded samples, masks, geometry and band metadata agree. |
| Unavailable | A necessary file, provider, layout or supported recipe is missing. |
| Changed or unverifiable | The candidate is withheld; review the attempt and identity in the report. |

A light save is a record of the resources and the information available to reconstruct them. It is not a guarantee that an archive will continue to distribute identical data. A product name, URL or metadata prefix can remain unchanged while the rest of a source changes. Preserve important original data and trustworthy independent hashes. A checksum included with an archive detects file damage but does not establish who sent it.

## 17. Exporting scientific imagery

Use **Investigation → Export imagery** to prepare a curated collection of scientific rasters for use in other software. The result is an ordinary ZIP archive, not a portable investigation and not a screenshot. No imagery is downloaded, merged, aligned or clipped to the current view during export.

### Select the resources

1. Confirm the active investigation and associate any required local images first. Open Export imagery and allow the inventory to finish.

2. Use **All visible images** to select enabled, associated scientific layers. This includes enabled images that are obscured by another layer, outside the viewport, filtered out of the list or temporarily covered by a comparison.

3. Use **All images in investigation** to include hidden associated resources as well. Missing or unverifiable resources may be unavailable for selection; resolve them separately if needed.

4. For a custom set, start with either shortcut and adjust individual checkboxes. Distinguish resources by ID, dimensions, bands, acquisition date and grid spacing. Several resources can come from one product. Selecting a crop does not automatically include its parent; select a complete source explicitly if you need it.

5. Review the selected count, complete-source count, estimated size and any unavailable items. Check the relevant redistribution terms, choose **Save ZIP** on local storage and monitor Activity. A validation or checksum failure stops the export.

<!-- page 29 -->

![Scientific export selection](figures/guide-export.png)

*Figure 13. The export checklist supports visible, associated and manually selected resources. In this example the selected crops total approximately 15.6 MiB; selecting the complete morning cube would add about 376 MiB. Missing dates indicate that matching metadata were unavailable.*

### What is exported

Scientific resources retain their stored samples, data types, bands, geometry and available masks. All stored bands are included even if only one is displayed. Display contrast, annotations, the streamed mosaic and estimated CTX margin suppression are not applied to the exported pixels. A resampled overview remains an overview. A selected complete CaSSIS cube retains its attached ISIS3 label; the transport TAR is not included in this imagery export.

| Archive member | Purpose |
|---|---|
| README.txt | Format, coordinate conventions and caveats for the recipient. |
| imagery/ | Stored GeoTIFFs, companion masks where present and selected complete ISIS3 cubes. |
| imagery_inventor y.csv | One row per selected resource: IDs, grid, band and observation geometry, provenance and status. |
| provenance.json | Detailed observations, source versions, windows, processing, validity, display choices and resource-specific picks. |
| SHA256SUMS.txt | SHA-256 checksums of every other member, calculated on the extracted bytes. |

### Use the exported imagery in other software

Extract the complete ZIP using Explorer’s **Extract All** or an equivalent utility. Keep external .msk files beside their GeoTIFFs. Use a Mars-aware GDAL or Rasterio environment for the TIFFs and an ISIS3-capable reader for .cub files. Inspect the coordinate reference system, affine transform, dimensions, scale, offset and individual band masks before comparing values. See the export README for the interpretation of special floating-point values. A GeoTIFF crop does not reproduce an entire source cube label.

Pay attention to coordinate order: exported coordinate pairs use **longitude, latitude**, the reverse of the Go to dialogue. East longitude can be expressed in signed or 0–360° form. Pixel centres are indexed by zero-based column and row; windows give column, row, width and height. The affine transform maps pixel corners, so a half-pixel difference matters for precise measurements.

The CSV summarises the newest matching query. Use the JSON when you need other observation geometries or multiple feature picks. NA in the CSV and null in JSON indicate unavailable or inapplicable information. A stored resource hash identifies the exported input; the parent hash may be unknown. All geographical coordinates in this release are **unregistered**. Preserve the original files and document any subsequent alignment separately.

<!-- page 30 -->

### Verify an archive

In the extracted directory, run the following in PowerShell to check an individual file:

`Get-FileHash .\imagery_inventory.csv -Algorithm SHA256`

Compare the hexadecimal result with the corresponding entry in SHA256SUMS.txt, ignoring letter case. Repeat for the scientific files and masks. In an environment with GNU tools, sha256sum -c SHA256SUMS.txt checks the full set. Obtain a separate trusted archive digest if authentication, rather than just integrity checking, is required.

## 18. Background activity and diagnostics

The **Activity** indicator at the bottom of the main window opens the Activity panel, which can also be restored through View. Its job list shows the investigation, task state and transfer progress where the provider can report it. Read the accompanying log for checks, failures and completion details.

![Activity panel](figures/guide-activity.png)

*Figure 14. Completed jobs and their log messages. A completed inventory means the checks finished; the log may still identify missing or unverifiable files.*

<!-- page 31 -->

Large imagery writes are queued to avoid competing modifications. Map display and some archive lookups can continue while a task runs. Avoid repeatedly submitting the same request. Each operation retains its investigation and location at submission; a late result may be available without replacing the current view. Reopen the originating investigation and refresh the local inventory if necessary.

To cancel, select the job and choose **Cancel selected job**. Queued jobs can be cancelled; running operations that support cancellation stop at safe checkpoints. Some active calls must finish first. Wait for the final state before closing the application or moving files.

For discovery failures use **Query diagnostics**. For individual CTX products use their retrieval diagnostics; for the streamed contextual layer choose **Tools → CTX diagnostics**. Keep the product identifier and the exact error message if you need to report a problem, removing any private paths or research information from the log.

<!-- page 32 -->

APPENDICES

## Reference material

Data-source guidance, shortcuts, startup configuration and common problems.

## A. Data sources and scientific limitations

### Why different archives are used

MarsExplorer combines discovery services, scientific imagery providers and contextual maps. These are not interchangeable: a discovery record tells you that an archive product has been indexed, while a retrieval provider may offer a particular projected, calibrated or otherwise processed representation better suited to geographical viewing and efficient extraction.

| Provider or source | Role in MarsExplorer |
|---|---|
| PDS Orbital Data Explorer (ODE) | Searches configured instrument collections; returns footprints and observation metadata. Results depend on collection scope, archive dates and search status. |
| USGS Astrogeology | Projected HiRISE RED and COLOR scientific products, using cloud-optimised GeoTIFF windows and selected overviews. |
| ASU Mars Image Explorer | Individual projected CTX imagery, including native PNG subset requests and retained complete TIFF strips. |
| NASA Mars Trek / Murray Lab | Streamed CTX contextual mosaic for regional navigation and feature location; not an independent observation. |
| Viking MDIM2.1 via NASA Mars Trek | Global contextual background. |
| University of Bern CaSSIS | Local snapshot of observation footprints and metadata; supported scientific stage3 projected cubes. |
| Cave candidate catalogue | Starting positions, candidate identifiers and descriptive information. Entries remain candidates, not established caves. |

ESA CaSSIS products indexed by ODE can describe observations without providing a directly supported Bern scientific image. Consult [docs/DATA_SOURCES.md](DATA_SOURCES.md) in the distribution for provider references, the catalogue attribution and current data-use guidance. Follow provider terms before redistributing imagery, metadata or screenshots. The software’s ability to obtain or export a file does not itself establish redistribution permission.

<!-- page 33 -->

### Use the data at the appropriate scale

The pixel spacing of a distributed projected raster does not necessarily equal the optical resolution of its instrument. A native crop preserves the stored grid of that distributed product, not necessarily the original detector grid. An overview is resampled and is principally intended for orientation. Use native imagery when working with small structures or measuring individual pixels. The contextual mosaics have no single acquisition time or Sun position.

Geographical positioning is another independent consideration. Two products can contain corresponding terrain but exhibit a substantial offset in their supplied coordinates. Even images from the same instrument may disagree. Locate a feature using wider surrounding terrain and record its apparent position separately for each raster. MarsExplorer does not perform registration in this release, and matching two images would not by itself establish absolute geographical accuracy.

### Interpret brightness and darkness cautiously

A dark pixel can represent shadow, a dark material, a special numerical value or missing data. Examine validity and individual bands before interpreting the composite. Display stretches, enhanced false colour and the CTX margin heuristic are visual aids, not physical measurements. Quantitative comparisons require appropriate calibration, known units, comparable bands and processing, valid pixels, observing geometry and established physical correspondence. For the tested CaSSIS projected stacks, the numerical values are preserved, but their physical units have not been established here for absolute reflectance analysis.

Archive holdings and source versions can change. Record inventory dates, product identities, retrieval parameters and checksums, and keep irreplaceable source imagery. A light investigation may be reproducible in scientific content even when file encoding differs; some resources may not be recoverable at all. Preserve full archives and independent backups when the scientific evidence is important.

## B. Keyboard and mouse controls

The shortcuts below apply in the main window. Finish editing a text or numerical field first; context-sensitive commands require an appropriate selection.

| Shortcut | Action |
|---|---|
| Home | Fit Mars on the map or fit the current inspector raster |
| + / − | Zoom in / out |
| 1 | Native scale for the current raster or selected layer |
| T | Go to the investigation reference |
| G | Centre on the temporary map point |
| Ctrl+G | Go to coordinates |
| Ctrl+1 / Ctrl+2 | Discovery / Examination layout |
| F10 | Toggle Map mode |
| Ctrl+F | Find observations |
| Ctrl+R | Retrieve imagery |

<!-- page 34 -->

| Shortcut | Action |
|---|---|
| Ctrl+Shift+R | Retrieve CTX at remembered area |
| Ctrl+H | History |
| Ctrl+N | Notes and assessment |
| Ctrl+I | Properties |
| Ctrl+E | Inspect raster |
| Alt+Up / Alt+Down | Move the selected layer up / down |
| Esc | Clear selection when Layers has focus |
| F5 | Refresh local inventory |
| Ctrl+Q | Exit |

### Mouse actions

| Action | Result |
|---|---|
| Wheel / left drag on map | Zoom / pan |
| Right-click map point | Temporary point and location-specific commands |
| Right-click catalogue, history, product or layer row | Context menu for the selected object |
| Double-click acquisition group | Expand or collapse |
| Double-click leaf product | Open Properties |
| Double-click stored raster | Zoom to extent |
| Click point on Sun plot | Select the corresponding result (repeat for overlapping points) |

**Help → Workspace guide** opens the PDF in the packaged application. In a source installation it opens the local README. You can also open the [PDF manual](MarsExplorer_User_Manual.pdf) directly.

## C. Optional command-line options

Normal use does not require a terminal. The options below are useful for separate practice workspaces, offline review, troubleshooting and development. The examples use the tested Windows source installation: open PowerShell in the source directory and run .\launch.ps1 --help. The equivalent package invocation begins with .\.venv\Scripts\python.exe -m marsexplorer. For a packaged release, consult its instructions for passing startup options to the executable; the examples below illustrate the arguments, not a guaranteed executable filename or invocation.

| Option | Effect |
|---|---|
| -h, --help | Display usage and exit. |
| --version | Print the application version and exit. |
| --candidate APC075 | Open the specified catalogue ID at launch. |
| --catalogue FILE | Use a compatible catalogue CSV with the expected schema. |

<!-- page 35 -->

| Option | Effect |
|---|---|
| --workspace DIR | Select a separate scientific workspace and private index. |
| --ctx-cache-dir DIR | Override the contextual CTX tile cache. |
| --ctx-source-dir DIR | Override the persistent individual CTX strip folder for this run. |
| --offline | Use local files and saved results for scientific operations. |
| --ctx-simulate | Generate synthetic CTX context for diagnostics; never use this as scientific evidence. |

Examples

Start a new practice investigation directly at Jeanne:

`.\launch.ps1 --workspace "$HOME\MarsExplorer-Practice" --candidate APC075`

Open a separate workspace for offline review:

`.\launch.ps1 --offline --workspace "$HOME\MarsExplorer-Review"`

Use separate directories for working data and full individual strips:

`.\launch.ps1 --workspace "D:\Studies" --ctx-source-dir "D:\Mars strips"`

Quote paths containing spaces and use consistent absolute locations between sessions. Offline mode disables online data access in the application, but does not make the workspace read-only; browser links can go online independently. Work on a copy if you must preserve the existing state. If a warning about an old database appears, retain the original installation and data. Use a fresh workspace for evaluation; migration requires a separately checked backup procedure.

## D. Troubleshooting

### I cannot find an existing investigation or its imagery

Check the workspace path, CTX source folder and selected catalogue. Search History by both name and ID, clear catalogue filters and restore Discovery or use Reset workspace layout if panels are missing. Exit Map mode if necessary. Set the Layers list to All imagery and refresh inventory (F5). A fresh workspace does not contain your personal history or existing image inventory.

### The map is empty or a local image does not appear

Press T to return to the reference, check the context switches and inspect Activity. A new offline workspace cannot obtain network tiles. For a local layer, enable both its own checkbox and the global Local imagery switch. Double-click its row to zoom to its extent. If an inspector shows the image but the map does not, check layer overlap, selected bands, validity and zoom.

<!-- page 36 -->

### Observations are listed, but I cannot retrieve imagery

Expand the acquisition and select a specific supported product. Check if it is a metadata-only record, has multiple representations or lacks a Bern match. Use the Bern inventory for supported CaSSIS data or the independent USGS commands for HiRISE. Review offline status, network access, availability, precise source identity and diagnostics. A footprint that contains a point does not guarantee that usable scientific samples exist there.

### The request exceeds a limit

Read the message to identify whether the crop size, tile/range budget or complete source is too large. Reduce the native width or choose a reduced overview for orientation. A smaller CaSSIS crop cannot reduce the first complete-source transfer. Choose a different source if it exceeds the package limits. Close inspectors and let scientific writers finish before changing storage arrangements.

### The image appears shifted, dark or oddly coloured

Check latitude order and longitude convention. Examine a wider area, compare recognisable terrain, check the illumination and stored spacing, and view individual band masks. Reset the display stretch and turn off estimated CTX margins. Record apparent positions in each image without moving the original catalogue coordinates. MarsExplorer does not align images in this release.

### A save, import, restoration or export failed

Check destination space, permissions, local filesystem support and missing-source warnings. Reconnect original drives, recheck the resource inventory and review the portable report. Choose a new filename rather than unintentionally replacing earlier work. For identity conflicts consider a clean workspace. Retain verification errors; never edit checksums merely to force an archive to be accepted.

### Questions about scientific use

Does the candidate ID establish that a cave exists? No. It supplies a starting location and classification. Persistent darkness can have more than one explanation, and neither an assessment tick nor a feature pick gives a reliable depth or safety estimate.

**Why are several rows listed for one observing time?** One acquisition can have several archive products and many local derivatives. Count independent observing events by acquisition and time, not file count. The contextual mosaic is not an independent observing event.

**Can I compare the DN values between images?** Only after considering calibration, physical units, scale and offset, band identity, masks, processing and observation geometry. Separately stretched display values or RGB values are not suitable as quantitative reflectance measurements.

**Can I use my own images or catalogue?** Existing CTX verification and supported retained optical references are specific workflows, not a general GIS layer importer. A compatible startup catalogue must conform to the expected schema. Use a separate workspace when experimenting.

**What should accompany a scientific paper?** A verified imagery ZIP is useful for independent pixel analysis, where redistribution is permitted. A portable investigation preserves a study for continuing in MarsExplorer. Record the version, providers, product identities, dates, checksums, coordinate conventions, processing and limitations. Retain original sources and independent backups for important published evidence.

<!-- page 37 -->

For installation issues see [docs/INSTALLATION.md](INSTALLATION.md). When reporting a software problem, include the application version, Windows and Python versions, exact product, centre and width of any request, online/offline state and minimal steps to reproduce it. Remove private paths, notes and other sensitive information.

## E. Glossary

| Term | Meaning in this manual |
|---|---|
| Acquisition / observation | An instrument view at a particular time. |
| Archive product | A distributed representation of an acquisition. |
| Apparent feature position | The position at which a feature appears in a particular raster; not necessarily the true ground location. |
| Band | A stored channel, often corresponding to a wavelength range. |
| Catalogue entry | A candidate record with an identifier, location and descriptive information. |
| Complete source | The complete distributed scientific product, which may already be processed and projected. |
| COG | Cloud-optimised GeoTIFF, structured for efficient partial reading. |
| CRS | Coordinate reference system describing a raster’s geographical placement. |
| DN | Stored digital number; some products instead use floating-point samples. |
| Footprint | Geographical outline supplied for an observation or product, not proof of valid pixels. |
| Investigation | Persistent record of a research site, its imagery, queries, observations and evidence. |
| Mask / NoData | Information specifying invalid or unusable samples. |
| MiB / GiB | Binary units of storage: 1 MiB = 1,048,576 bytes; 1 GiB = 1024 MiB. |
| Native crop | A window retaining the stored scientific grid of its source product. |
| Overview | Reduced-resolution, resampled view of a product. |
| Provenance | Source identifiers, metadata and history of retrieval and processing. |
| Raster | Pixel array with a geographical placement. |
| Resource | A distinct local scientific raster or representation. |
| Resource association | Relationship linking a resource to an investigation without copying it. |
| Stretch | Mapping of stored sample values to display brightness. |
| Working reference | Current geographic anchor of an investigation, distinct from its original catalogue location. |

MarsExplorer v4.8d.2 · User manual · December 2026
