---
license: other
license_name: mixed-source-terms
pretty_name: European Territory Boundaries
language:
- en
tags:
- geospatial
- boundaries
- europe
configs:
- config_name: istat
  data_files:
  - split: train
    path: data/istat.parquet
- config_name: natural-earth
  data_files:
  - split: train
    path: data/natural-earth.parquet
- config_name: ign-insee
  data_files:
  - split: train
    path: data/ign-insee.parquet
- config_name: gisco-nuts-non-commercial
  data_files:
  - split: train
    path: data/gisco-nuts-non-commercial.parquet
- config_name: istat-census-sections-2021
  data_files:
  - split: train
    path: census-sections-2021/*.parquet
- config_name: istat-sub-municipal-areas-2021
  data_files:
  - split: train
    path: sub-municipal-areas-2021/areas.parquet
- config_name: istat-localities-2021
  data_files:
  - split: train
    path: localities-2021/localities.parquet
dataset_info:
- config_name: istat
  features: &boundary_features
  - name: boundary_set_id
    dtype: string
  - name: source_file
    dtype: string
  - name: scope
    dtype: string
  - name: level
    dtype: string
  - name: classification
    dtype: string
  - name: vintage
    dtype: string
  - name: identifiers
    list: string
  - name: license_id
    dtype: string
  - name: commercial_use
    dtype: bool
  - name: view_box
    dtype: string
  - name: source
    dtype: string
  - name: source_archive_sha256
    dtype: string
  - name: source_geometry_sha256
    dtype: string
  - name: source_identity_sha256
    dtype: string
  - name: source_geometry_valid
    dtype: bool
  - name: source_invalid_geometry_codes
    list: string
  - name: reference_date
    dtype: string
  - name: outside_codes
    list: string
  - name: partially_clipped_codes
    list: string
  - name: name
    dtype: string
  - name: names
    struct:
    - name: de
      dtype: string
    - name: en
      dtype: string
    - name: es
      dtype: string
    - name: fr
      dtype: string
    - name: it
      dtype: string
  - name: aliases
    list: string
  - name: svg_path
    dtype: string
  - name: boundary_date
    dtype: string
  - name: frame_id
    dtype: string
  - name: parent_codes
    struct:
    - name: department
      dtype: string
    - name: region
      dtype: string
  - name: area_km2
    dtype: float64
  - name: geometry
    dtype: binary
- config_name: natural-earth
  features: *boundary_features
- config_name: ign-insee
  features: *boundary_features
- config_name: gisco-nuts-non-commercial
  features: *boundary_features
---

# European Territory Boundaries

Versioned, ready-to-draw administrative and statistical boundaries used by
Gramscii's maps. The source checkout contains 16 boundary sets and 68,953
shapes. Every shape has provider-facing identifiers and an SVG path in the
declared view box.

The raw `*.geo.json` files are the canonical renderer assets. The four compressed
Parquet tables expose the same shapes as rows for the Hugging Face dataset viewer.
All viewer configurations, including census sections, use Parquet. The card
declares the boundary column types explicitly. Vintages and reference dates
remain source strings, including year-only values; native identifiers retain
leading zeroes. Missing optional source fields remain null.
`boundary-sets.json` records each set's territorial level, classification,
vintage, identifier families, source terms, commercial-use status, shape count
and SHA-256 digest.

Source changes and local packaging do not update the live Hugging Face dataset.
Published snapshot coverage belongs to that snapshot's own manifest; uploading
a release is a separate explicit action.

## Preview

The current territorial levels are drawn directly from the canonical geometry
assets, one colour per shape.

| | |
| --- | --- |
| **italy-macro-areas** ![Italian macro-areas](preview/italy-macro-areas.png) | **italy-regions** ![Italian regions](preview/italy-regions.png) |
| **italy-provinces** ![Italian provinces](preview/italy-provinces.png) | **italy-municipalities** ![Italian municipalities](preview/italy-municipalities.png) |
| **europe-nuts1** ![NUTS 1 regions of Europe](preview/europe-nuts1.png) | **europe-nuts2** ![NUTS 2 regions of Europe](preview/europe-nuts2.png) |
| **europe-nuts3** ![NUTS 3 regions of Europe](preview/europe-nuts3.png) | **europe** ![Countries and territories of Europe](preview/europe.png) |
| **world** ![Countries and territories of the world](preview/world.png) | |

## Configurations

- `istat` contains the current and historical Italian administrative units.
  ISTAT permits commercial use under CC BY 4.0 with attribution.
  Its separate `italy-nuts3-2024` set contains 107 statistical units using
  the 2024 geometry. The 110 administrative provinces of 2026 carry source
  administrative identifiers and do not claim NUTS 2024 aliases.
- `natural-earth` contains country and separately coded territory map units.
  Natural Earth's source data is in the public domain; Gramscii's adaptation is
  CC BY 4.0.
- `ign-insee` contains the 18 regions, 101 departments and 34,875 municipalities
  of metropolitan France and its five DROM on 1 January 2026. IGN geometry joins
  the independent INSEE COG registry, preserving text identifiers and native
  parents. The sources permit commercial reuse under Licence Ouverte 2.0 with
  attribution. Other French overseas collectivities are outside this scope.
  DROM panels use independent scales and no admitted geometry is clipped.
- `istat-census-sections-2021` contains ISTAT's 2021 census sections as
  GeoParquet, described below. ISTAT permits commercial use under CC BY 4.0
  with attribution.
- `istat-sub-municipal-areas-2021` contains the areas comuni draw inside
  themselves for the 2021 census (municipi, circoscrizioni, quartieri, zone),
  with their names, described below. ISTAT permits commercial use under
  CC BY 4.0 with attribution.
- `istat-localities-2021` contains every locality of every comune in the 2021
  census (centri abitati, nuclei abitati, località produttive, case sparse),
  each the union of its census sections, described below. ISTAT permits
  commercial use under CC BY 4.0 with attribution.
- `gisco-nuts-non-commercial` contains EU NUTS 2024 levels 1–3 and Eurostat's
  statistical regions for non-EU countries, classified separately per row. Eurostat GISCO's
  source terms limit these files to non-commercial use and require the stated
  attribution. Commercial use requires a licence from EuroGeographics.

This release does not contain municipality boundaries across Europe.
Italian and French administrative units are dated explicitly; NUTS levels are statistical
regions and do not prove coverage of every country's regions and provinces.
The European renderer frame contains 111, 291 and 1,330 units at levels 1, 2
and 3, while the complete source has 115, 299 and 1,345. The EU source counts
are 92, 244 and 1,165. Each renderer file records its `outside` and
`partially_clipped` codes and measured coverage. The complete, unclipped
GeoParquet export is reproducible locally with `nuts.build.json`; it is not
part of this published viewer configuration.

The repository uses `license: other` because one licence label cannot represent
the mixed source terms. Gramscii's projection, simplification, SVG conversion
and identifier enrichment are CC BY 4.0; that licence does not replace a source
dataset's terms. See `LICENSE`, `NATURAL-EARTH.md`, `GISCO-NUTS.md` and
`boundary-sets.json` and `docs/france-coverage.md` before reuse.

## Join contract

An alias identifies one shape only inside its declared boundary set. Select a
boundary set by exact territorial level, classification and vintage before
joining provider codes. A boundary set does not prove that a provider has an
observation for a given territory, period or filter combination.

The companion
[`Gramscii-IT/european-open-data-catalogue`](https://huggingface.co/datasets/Gramscii-IT/european-open-data-catalogue)
qualifies provider codelists separately. Gramscii binds a provider dataset to a map
only when that exact codelist and vintage pass coverage checks. Unknown,
ambiguous and outside-frame codes remain explicit; there is no provider-wide
geometry fallback.

Searchable municipal distributions in the companion catalogue have verified
field schemas and acquisition contracts; other entries can remain metadata only.
A municipal publisher or a GeoJSON format does not establish a territorial
dimension or an administrative boundary.
Qualify each resource's actual identifiers, classification, vintage and licence
before joining its observations to one of these sets.

## Row schema

Each viewer row contains:

- boundary-set identity, scope, level, classification and vintage;
- identifier families, licence identity and commercial-use status;
- source, view box, source archive digest where applicable and outside codes;
- source geometry digest and partially clipped codes where measured;
- identity-source digest and source geometry validity where measured;
- shape name, aliases and SVG path;
- reference and boundary dates where the source provides them.
- renderer panel and native administrative parent codes where measured.
- for the 2026 Italian sets, the source polygon in longitude and latitude (`geometry`, WKB in OGC:CRS84,
  unsimplified) and its area in square kilometres (`area_km2`); empty for the other sets;
- for the Natural Earth countries, each country's name in German, English, Spanish, French and Italian (`names`), as
  Natural Earth's countries archive writes it; empty for the other sets.

The SVG path is simplified for screen rendering. It is not suitable for legal
boundaries, cadastral work, distance measurement or area measurement.
The Italian NUTS 2024 source polygon `ITG2D` (Sassari) is not OGC-valid.
Its quality flag and attribution identify that source limitation; the renderer
does not repair it or present it as a valid GIS polygon.

## Census sections 2021

`census-sections-2021/` holds ISTAT's
[Basi territoriali 2021](https://www.istat.it/notizia/basi-territoriali-e-variabili-censuarie/):
756,376 census sections, one GeoParquet file per region (`R01.parquet` for
Piemonte to `R20.parquet` for Sardegna, ISTAT's region codes). Unlike the sets
above, these are full-resolution polygons for GIS use, not simplified SVG paths.

- Geometry is WKB in longitude and latitude (OGC:CRS84), reprojected from
  ISTAT's WGS84 UTM zone 32N and rounded to 7 decimals (about 1 cm). ISTAT's
  polygons are kept as published: 1,637 of them are not valid OGC geometries.
- Codes are text at their fixed widths: `PRO_COM` 6 digits, `SEZ21_ID` 13
  (`PRO_COM` followed by the 7-digit `SEZ21`), `LOC21_ID` 11, `COM_ASC1`–`3`
  9. Optional codes that ISTAT writes as 0 (`COD_ZIC`, `COD_ISAM`, `COD_ACQUE`,
  `COD_ISOLE`, `COD_MONT_D`, `COD_AREA_S`, `COM_ASC1`–`3`) are null.
- `POP21`, `FAM21`, `ABI21` and `EDI21` are the 2021 census counts of
  residents, households, dwellings and buildings: 59,030,133 residents in all,
  and 305,076 sections with none.
- `COD_TIPO_S` is the section type; `SHAPE_Leng` and `SHAPE_Area` are ISTAT's
  perimeter and area in metres, measured in UTM.
- 7,911 sections are fictitious, as ISTAT defines them: 8888885–8888888 hold
  people with no fixed abode (type 100), drawn near the town hall;
  9999998–9999999 hold residents of a disputed zone assigned to another
  municipality.

`census-sections-2021/manifest.json` records each region's source archive and
SHA-256 digest, file digest, section count, bounding box and census totals.
Field definitions are ISTAT's own, in the source's
[description](https://www.istat.it/wp-content/uploads/2024/07/Descrizione-dei-dati-Basi-territoriali.pdf).
Attribution: ISTAT, Basi territoriali 2021, CC BY 4.0.

## Sub-municipal areas 2021

`sub-municipal-areas-2021/areas.parquet` holds ISTAT's
[aree sub comunali](https://www.istat.it/notizia/basi-territoriali-e-variabili-censuarie/)
of the 2021 census: the 1,902 areas 90 comuni draw inside themselves, at up to
three levels, with ISTAT's own polygons, names and census counts, in GeoParquet.

| Level | Comuni | Areas | Areas no section carries | Residents (2021) |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 90 | 891 | 241 | 16,391,626 |
| 2 | 11 | 543 | 0 | 8,582,100 |
| 3 | 5 | 468 | 0 | 4,528,469 |

- `code` is ISTAT's 9-digit area code (the comune's `PRO_COM` followed by the
  area's number), the code the census sections carry in `COM_ASC1`–`3`;
  `level` is its level (1 to 3), `comune` its `PRO_COM`.
- `area`, `name` and `kind` are the area's own code, name and kind as the
  comune writes them: Duomo, a Nucleo di Identità Locale of Milan.
- `sections` counts the census sections that carry it; `within` lists the areas
  of the level above in which those sections lie. A comune's levels need not
  nest: Torino's level-2 areas cross its circoscrizioni, so some areas list
  two. The level-1 areas of the comuni whose sections carry none count none.
- `POP21`, `FAM21`, `ABI21` and `EDI21` are ISTAT's 2021 census counts of
  residents, households, dwellings and buildings; `SHAPE_Leng` and
  `SHAPE_Area` are ISTAT's perimeter and area in metres, measured in UTM.
- Geometry is WKB in longitude and latitude (OGC:CRS84), reprojected from
  ISTAT's WGS84 UTM zone 32N and rounded to 7 decimals.

`sub-municipal-areas-2021/manifest.json` records the source archive and its
SHA-256 digest, the file's digest and each level's counts and kinds. The build
(`scripts/sub_municipal.py`) reads ISTAT's `ASC_21.zip` and the census sections
above, each region file checked against their manifest.
Attribution: ISTAT, Basi territoriali 2021, CC BY 4.0.

## Localities 2021

`localities-2021/localities.parquet` holds ISTAT's localities of the 2021
census: the 69,003 localities of the 7,904 comuni, each with its name, kind,
census counts and ISTAT's point, and its polygon, the union of the census
sections that carry it, in GeoParquet.

| Kind | Localities |
| --- | ---: |
| centro abitato | 21,774 |
| nucleo abitato | 36,452 |
| località produttiva | 2,875 |
| case sparse | 7,902 |

- `code` is ISTAT's 11-digit locality code (the comune's `PRO_COM` followed by
  the locality's number), `comune` its `PRO_COM`; `name`, `kind`, `centre`
  (whether it is the comune's main centre) and `altitude` in metres are ISTAT's.
- A comune's case sparse are one locality of ISTAT's list and several pieces in
  the census sections (`LOC21_ID` 4xxxx): its row is the union of all of them.
- `sections` counts its census sections; `POP21`, `FAM21`, `ABI21` and `EDI21`
  are ISTAT's 2021 census counts (59,030,133 residents in all).
- `longitude` and `latitude` are ISTAT's point for the locality; geometry is
  WKB in longitude and latitude (OGC:CRS84), the union of its sections at the
  sections' 7 decimals. Every ISTAT point lies inside its locality's polygon or
  within about 200 metres of it.

`localities-2021/manifest.json` records the source archive and its SHA-256
digest, the file's digest, the counts by kind and the census total. The build
(`scripts/localities.py`) reads ISTAT's `LocalitaPuntuali_21.zip` and the
census sections above, each region file checked against their manifest.
Attribution: ISTAT, Basi territoriali 2021, CC BY 4.0.

## Integrity and source

`SHA256SUMS` identifies every canonical geometry asset. Natural Earth inputs are
reproducible from the exact Map Units 5.1.1 archive pinned in
`natural-earth.build.json`. Regional geometry inputs, inventories, render
settings and non-commercial source terms are pinned in `nuts.build.json`.
The separate Italian NUTS 2024 geography, licensed for commercial use, is
reproducible from `istat-nuts.build.json` and its two pinned ISTAT inputs.
French geometry and parent assignments are reproducible from `france.build.json`.
The complete selected French polygons export locally as GeoParquet; those
ignored build outputs are not part of the SVG viewer configuration.
The source repository, build contracts and tests are
at [`Gramscii-Git/boundaries`](https://github.com/Gramscii-Git/boundaries).
