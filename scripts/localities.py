"""Build ISTAT's localities of the 2021 census as one GeoParquet file.

ISTAT's "Basi territoriali 2021" (CC BY 4.0) publish every locality of every comune (centri abitati, nuclei abitati,
località produttive and each comune's case sparse) as a point with its name, kind, altitude and census counts, in
WGS84 UTM zone 32N. The census sections (`scripts.census_sections`) carry the locality each lies in (`LOC21_ID`):
each locality becomes one row with ISTAT's own fields, its point and its polygon, the union of its sections, in
longitude and latitude (OGC:CRS84, WKB). A comune's case sparse are one locality of ISTAT's list and several pieces
of the sections, each its own code: the pieces make that one locality. The build refuses a locality whose sections
lie in two comuni, a locality the sections carry that ISTAT's list lacks, a comune whose sections hold case sparse and
whose list holds none or several, and a region file that differs from the sections' manifest.

Run from the repository root with `uv run --group build python -m scripts.localities --sections DIR --localities ZIP
--output DIR`, DIR holding the census sections' build (`census-sections-2021/`) and ZIP ISTAT's
`LocalitaPuntuali_21.zip`.
"""

import argparse
import io
import json
import zipfile
from collections import defaultdict
from pathlib import Path

import numpy as np
import pyarrow as pa
import shapefile
import shapely

from scripts.census_sections import COUNTS, DIGITS, TYPES, degrees, geoparquet
from scripts.civic_addresses import digest
from scripts.sub_municipal import sections

SOURCE = "https://www.istat.it/storage/cartografia/basi_territoriali/2021/LocalitaPuntuali_21.zip"
# ISTAT's kinds of locality, by `TIPO_LOC`.
KINDS = {1: "centro abitato", 2: "nucleo abitato", 3: "località produttiva", 4: "case sparse"}
SPARSE = 4


def listed(path: Path) -> list[dict]:
    """ISTAT's localities, each with its code at 11 digits and its point in degrees."""
    with zipfile.ZipFile(path) as archive:
        stem = next(name for name in archive.namelist() if name.endswith(".shp"))[:-4]
        reader = shapefile.Reader(**{part: io.BytesIO(archive.read(f"{stem}.{part}")) for part in ("shp", "shx",
                                                                                                    "dbf")})
        names = [field[0] for field in reader.fields[1:]]
        records = [dict(zip(names, record)) for record in reader.iterRecords()]
    points = degrees(np.array([[record["POINT_X"], record["POINT_Y"]] for record in records]))
    return [{**record, "code": str(int(record["LOC_ID"])).zfill(11), "point": point}
            for record, point in zip(records, points, strict=True)]


def localities(path: Path, tables: list) -> pa.Table:
    """One row a locality of ISTAT's list, with the union of the sections that carry it."""
    records = listed(path)
    sparse = defaultdict(list)
    for record in records:
        if int(record["TIPO_LOC"]) == SPARSE:
            sparse[record["code"][:6]].append(record["code"])
    held = defaultdict(lambda: {"comuni": set(), "shapes": []})
    for table in tables:
        rows = table.drop(["geometry"]).to_pylist()
        for row, shape in zip(rows, shapely.from_wkb(table["geometry"].to_numpy(zero_copy_only=False)), strict=True):
            code = row["LOC21_ID"]
            if row["TIPO_LOC"] == SPARSE:
                if len(found := sparse.get(row["PRO_COM"], [])) != 1:
                    raise ValueError(f"comune {row['PRO_COM']}: its sections hold case sparse, ISTAT's list "
                                     f"{len(found)} of them")
                code = found[0]
            locality = held[code]
            locality["comuni"].add(row["PRO_COM"])
            locality["shapes"].append(shape)
    named = {record["code"] for record in records}
    if unnamed := sorted(set(held) - named):
        raise ValueError(f"the sections carry {len(unnamed)} localities ISTAT's list lacks: {', '.join(unnamed[:5])}")
    if split := sorted(code for code, locality in held.items() if len(locality["comuni"]) != 1):
        raise ValueError(f"{len(split)} localities lie in two comuni: {', '.join(split[:5])}")
    shapes = [shapely.set_precision(shapely.union_all(held[record["code"]]["shapes"]), 10 ** -DIGITS)
              if record["code"] in held else None for record in records]
    return pa.table({
        "code": pa.array([record["code"] for record in records]),
        "comune": pa.array([str(int(record["PRO_COM"])).zfill(6) for record in records]),
        "name": pa.array([str(record["NOME"]).strip() for record in records]),
        "kind": pa.array([KINDS[int(record["TIPO_LOC"])] for record in records]),
        "centre": pa.array([bool(record["CENTRO_CL"]) for record in records]),
        "altitude": pa.array([int(record["ALTITUDINE"]) if str(record["ALTITUDINE"]).strip().lstrip("-").isdigit()
                              else None for record in records], pa.int32()),
        "sections": pa.array([len(held[record["code"]]["shapes"]) if record["code"] in held else 0
                              for record in records], pa.int64()),
        **{name: pa.array([round(record[name] or 0) for record in records], pa.int64()) for name in COUNTS},
        "longitude": pa.array([float(record["point"][0]) for record in records]),
        "latitude": pa.array([float(record["point"][1]) for record in records]),
        "geometry": pa.array([None if shape is None else shapely.to_wkb(shape) for shape in shapes], pa.binary()),
    })


def build(sections_dir: Path, archive: Path, output: Path) -> dict:
    rows = localities(archive, sections(sections_dir / "census-sections-2021", ["PRO_COM", "TIPO_LOC", "LOC21_ID", "geometry"]))
    shapes = shapely.from_wkb([value for value in rows["geometry"].to_pylist() if value is not None])
    west, south, east, north = shapely.total_bounds(shapes)
    summary = {"bbox": [west, south, east, north],
               "geometry_types": [TYPES[kind] for kind in sorted(set(shapely.get_type_id(shapes).tolist()))]}
    data = output / "localities-2021"
    data.mkdir(parents=True, exist_ok=True)
    target = data / "localities.parquet"
    geoparquet(rows, summary, target)
    held = rows.drop(["geometry"]).to_pylist()
    manifest = {"schema_version": 1, "vintage": "2021", "licence": "CC-BY-4.0",
                "publisher": "ISTAT, Basi territoriali 2021, località", "crs": "OGC:CRS84",
                "source": SOURCE, "source_sha256": digest(archive),
                "file": target.relative_to(output).as_posix(), "sha256": digest(target), "localities": rows.num_rows,
                "comuni": len({row["comune"] for row in held}),
                "kinds": {kind: sum(1 for row in held if row["kind"] == kind) for kind in KINDS.values()},
                "without_sections": sum(1 for row in held if not row["sections"]),
                "pop21": sum(row["POP21"] for row in held), **summary}
    (data / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sections", type=Path, required=True, help="the census sections' build")
    parser.add_argument("--localities", type=Path, required=True, help="ISTAT's LocalitaPuntuali_21.zip")
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    manifest = build(arguments.sections, arguments.localities, arguments.output)
    print(json.dumps({key: manifest[key] for key in ("localities", "comuni", "kinds", "without_sections", "sha256")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
