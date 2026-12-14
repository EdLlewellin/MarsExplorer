# Portable investigations

A `.marsinvestigation` file holds one investigation. Recipients can inspect it offline and continue working in a separate workspace. Keep the original archive as a dated record. Subsequent edits apply to the local investigation.

## Choosing a save

| Choice | What travels | Best use |
|---|---|---|
| Light | Metadata, notes, evidence, display state, available recipes and expected checksums | Review, discussion and sharing when redistribution rights are unclear |
| Full | Light contents plus verified associated imagery, including hidden layers, original file bytes and independent masks | Reopen the existing image set offline |
| Full with additional originals | Also follows retained source dependencies such as a CTX strip, a CaSSIS cube and its available Bern package | Reprocessing, making new crops, long-term publication records |

A complete strip or cube explicitly associated as a layer travels in either full mode. The additional setting covers source dependencies and packages. A full save can still have gaps. Check the warnings before relying on it. Detached files, the global mosaic, Viking context, general caches, unrelated investigations, the whole Bern inventory and personal application preferences stay behind. Saving never starts a download.

## Saving and sharing

1. Open the investigation. Check the working reference, notes, assessment and associated layers. Displaying an unrelated layer does not associate it. Set the map view, layer order, bands and contrast you want to share.
2. Choose **Investigation → Save portable investigation**. Select **Light** or **Full** and optionally include retained originals. The inventory reads and hashes imagery even for a light save. Review counts, estimated size and warnings. Use **Activity** to cancel a long job.
3. Choose a new filename. Replacement requires separate consent. Wait for verification to finish before copying the file.
4. Review free text and provenance before sharing. The manifest is readable UTF-8 JSON inside a ZIP. Notes, names, picks and assessments travel with the investigation. Unmodified scientific files may have embedded acquisition or requesting-site identifiers. Check provider terms, attribution and permission for each included source. The file has no encryption or signature. Exchange a separate trusted checksum if authenticity matters.

## Importing and continuing

1. To test safely, run `.\launch.ps1 --offline --workspace "$env:TEMP\MarsExplorer-review-008"` with a fresh directory. Open **Investigation → Import portable investigation**. The preview checks structure and hashes, reports reusable resources and gives the count of new and unavailable files.
2. Accept creation or cancel. An occupied identity, different catalogue row or missing catalogue entry offers a new independent copy. The copy keeps the supplied coordinates and original catalogue record. There is no automatic merge. If an existing resource conflicts with the saved identity, use a clean workspace.
3. Check **History**, **Notes**, evidence and the map. **Portable investigation report** contains the status by saved key, local keys and original record, including dormant assets and extensions. An imported query is a historical snapshot. Use **Find observations** for a new search. Starting a new search leaves the imported snapshot intact.
4. For light saves, choose **Restore portable imagery**. Recheck local resources without a network request or select a single native crop or overview. Confirm the selected request. Offline mode permits local reconstruction. Online replay uses the application's bounded provider access. A missing or changed product, unsupported layout or missing recipe can prevent reconstruction. Complete sources require separate user action via **Retrieve imagery** and its existing permission checks. For Bern downloads the matching local inventory is required. Recheck after making a source available.
5. Review the outcome. A restored byte match includes external validity data. Equivalent science means equal decoded samples, per-band masks, geometry and band metadata despite a different file. A changed or unverifiable attempt is recorded and withheld from installation. A conflicting version under the same immutable key also stays out. Historical evidence includes the attempted identity and verification results when obtained. A provider can revise data without changing its URL. Saving source products reduces that risk.
6. Save a new archive to share subsequent work. Keep [whole-workspace backups](INSTALLATION.md#updating-backup-and-recovery) for disaster recovery, including external originals and the complete database.

## Interchange specification, version 1

The schema identifier is `org.marsexplorer.investigation/1`. Application version and schema version evolve independently. The normative writer and reader are in [core/portable.py](../src/marsexplorer/core/portable.py). The [example generator](../tools/validation/portable_example.py) creates both variants from one synthetic record.

### Container

Single-disk ZIP, stored members only, no encryption, links, comments or directory entries. ZIP64 supports large files. Exact names and contents follow.

| Member | Definition |
|---|---|
| `manifest.json` | UTF-8 JSON object, unique names, finite numbers. The writer sorts object keys, indents by two spaces and preserves array order. |
| `manifest.sha256` | 64 lowercase ASCII hexadecimal characters giving SHA-256 of the original JSON bytes |
| `objects/<sha256>` | Exactly one unmodified binary member per distinct included digest. No arbitrary extraction. |

Version 1 bounds the manifest to 32 MiB, payloads to 2,048 objects, 4 GiB each and 16 GiB total. The central directory must be below 2 MiB. The reader checks file lengths and hashes, enforces staging space and validates identity and scientific data before committing. ZIP storage avoids outer decompression amplification. Rasters, blocks and Bern expansion have additional bounds. Publication uses hard links for no-clobber creation. Use local storage supporting hard links, such as NTFS.

### Manifest

| Fields | Interpretation |
|---|---|
| `schema application exported variant include_sources` | Schema, exporting version, UTC export timestamp, `light` or `full`, additional-source flag |
| `site origin name assessed reference notes` | Current record and stable ID, original entry with independent flag and catalogue provenance where available, editable name, assessment, optional working reference and note |
| `queries` | Saved snapshots. Each contains original key, parameters, creation time, rows, diagnostics and failed refresh status. Parameters are latitude, east longitude, radius in km and instrument list. Bern records retain inventory identity, geometry and provider fields. Observation rows carry reported and estimated angles. |
| `evidence detached` | Newest-first dated events including apparent picks and retrieval history, plus an explicit map of detached resource keys to product IDs |
| `resources` | Associations and source dependencies. Each has key, backend, instrument, product, acquisition, kind, associated flag, metadata, expected file descriptors, included roles and scientific identity. A subsequent export may carry the original descriptor under `original`. |
| `files` | Map of SHA-256 to byte count. Every object must be referenced. Empty for light. |
| `layers camera` | Top-first key/display pairs with visibility, auto and manual limits, channel mapping, per-channel ranges and linking. Camera is signed east longitude, latitude and map zoom in pixels per degree, or null. |
| `warnings previous_restoration extensions` | Qualifications, prior status when available and optional opaque JSON records |

Positions use planetocentric latitude and east longitude in degrees. Map pairs are longitude then latitude. Original catalogue fields retain both longitude conventions. Unavailable fields use null or documented absence in the original provider record. Missing imagery retains its association and available provenance. An absent validity mask cannot be recovered from zeros.

Resource keys are relative legacy cache identifiers, `ctx:` with a digest, or `opt:` with a digest. They are logical references. Import chooses managed destinations independently. The metadata preserves available provider IDs, labels, source identity, version checks, request, zero-based windows, processing and resampling. Native ASU subset records retain tile receipts and the weak TIFF-prefix fingerprint. The optical identity covers the recipe and raster digest. A complete CTX source uses its file digest. CTX derivatives retain the original source and window identity.

Each `expected` role (`raster`, external `mask`, retained `package`) carries `sha256` and `bytes` where measured. `included` selects which roles travel. Internal masks travel within the raster. Scientific identity includes shape in band/row/column order, types, band names, units, scales, offsets, NoData, six affine coefficients and CRS WKT. Separate SHA-256 digests cover unscaled band-major sample bytes and GDAL mask bytes, each in top-to-bottom row order on the supported little-endian platform. Interpretation of ISIS special values remains in the scientific reader. Unknown original validity remains unknown even if GDAL supplies an all-valid mask. Equivalence is deliberately conservative across software or CRS serialisation changes.

### Evolution

Unknown schema versions and unknown top-level fields are rejected. Optional, nonessential records belong in the `extensions` object under a producer-specific name. They are listed in preview, retained without execution or interpretation, and re-exported as JSON values. A change requiring the reader to understand new scientific semantics must use a new schema version. Registration, correspondence, measurement and uncertainty records must define portable identities, input versions, coordinate frames, units and missingness when introduced. None is computed by this release.
