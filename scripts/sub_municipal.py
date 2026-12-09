"""Build ISTAT's sub-municipal areas of the 2021 census as one GeoParquet file.

ISTAT's "Basi territoriali 2021" (CC BY 4.0) publish the areas each comune declares inside itself, at up to three
levels (municipi, circoscrizioni, quartieri, zone, as each comune names them), in one zip: a shapefile per level in
WGS84 UTM zone 32N and the same areas as a table. Each area becomes one row with its code, level, comune, its own
code, name and kind as the comune writes them, ISTAT's census counts and its polygon in longitude and latitude
(OGC:CRS84, WKB). The census sections (`scripts.census_sections`) add how many of them carry the area and the areas
of the level above those sections lie in (a comune's levels need not nest: Torino's statistical zones cross its
circoscrizioni). The build refuses a level whose shapefile and table disagree, an area the sections carry that ISTAT's
areas lack, and a region file that differs from the sections' manifest.

Run from the repository root with `uv run --group build python -m scripts.sub_municipal --sections DIR --areas ZIP
--output DIR`, DIR holding the census sections' build (`census-sections-2021/`) and ZIP ISTAT's `ASC_21.zip`.
"""

import argparse
import csv
import io
import json
import zipfile
from collections import defaultdict
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import shapefile
import shapely

from scripts.census_sections import COUNTS, TYPES, degrees, geoparquet
from scripts.civic_addresses import digest

SOURCE = "https://www.istat.it/storage/cartografia/basi_territoriali/2021/ASC_21.zip"
LEVELS = ("COM_ASC1", "COM_ASC2", "COM_ASC3")
# ISTAT writes these two in either case from one level to another.
MEASURES = ("SHAPE_Leng", "SHAPE_Area")


def sections(folder: Path, columns: list[str]) -> list[pa.Table]:
    """Every region's sections, `columns` of them, each file checked against the sections' manifest."""
    manifest = json.loads((folder / "manifest.json").read_text())
    tables = []
    for region in manifest["regions"].values():
        path = folder.parent / region["file"]
        if digest(path) != region["sha256"]:
            raise ValueError(f"{path.name} differs from the sections' manifest")
        tables.append(pq.read_table(path, columns=columns))
    return tables


def carried(tables: list[pa.Table]) -> dict[tuple[int, str], dict]:
    """Each area the sections carry: how many sections carry it, and the areas of the level above they lie in."""
    held = defaultdict(lambda: {"sections": 0, "within": set()})
    for table in tables:
        for row in table.to_pylist():
            for depth, level in enumerate(LEVELS, 1):
                if (code := row[level]) is None:
                    continue
                held[(depth, code)]["sections"] += 1
                if depth > 1 and row[LEVELS[depth - 2]] is not None:
                    held[(depth, code)]["within"].add(row[LEVELS[depth - 2]])
    return held


def official(archive: zipfile.ZipFile, depth: int) -> tuple[list[dict], list]:
    """A level's areas as ISTAT's shapefile writes them, its two measures in one case, polygons in degrees, refused
    where its table lists other areas."""
    stem = f"ASC_21/ASC_Liv_{depth}_2021"
    reader = shapefile.Reader(**{part: io.BytesIO(archive.read(f"{stem}.{part}")) for part in ("shp", "shx", "dbf")})
    names = [next((name for name in MEASURES if name.upper() == field[0].upper()), field[0])
             for field in reader.fields[1:]]
    records = [dict(zip(names, record)) for record in reader.iterRecords()]
    shapes = shapely.transform([shapely.geometry.shape(shape.__geo_interface__) for shape in reader.iterShapes()],
                               degrees)
    text = archive.read(f"ASC_21/Tab_ASC/ASC_Liv_{depth}_2021.csv").decode("latin-1")
    listed = [int(row[f"COM_ASC{depth}"]) for row in csv.DictReader(io.StringIO(text), delimiter="\t")]
    codes = [int(record[f"COM_ASC{depth}"]) for record in records]
    if sorted(codes) != sorted(listed) or len(set(codes)) != len(codes):
        raise ValueError(f"level {depth}: the shapefile holds {len(codes)} areas, the table lists {len(listed)}, "
                         f"{len(set(codes) ^ set(listed))} differ")
    return records, shapes


def areas(archive_path: Path, tables: list[pa.Table]) -> pa.Table:
    """One row an area of every level, ISTAT's own, with what the sections say of it."""
    held = carried(tables)
    rows, shapes = [], []
    with zipfile.ZipFile(archive_path) as archive:
        for depth in range(1, len(LEVELS) + 1):
            records, polygons = official(archive, depth)
            for record, polygon in zip(records, polygons, strict=True):
                code = str(int(record[f"COM_ASC{depth}"])).zfill(9)
                sections_of = held.pop((depth, code), {"sections": 0, "within": set()})
                rows.append({"code": code, "level": depth, "comune": str(int(record["PRO_COM"])).zfill(6),
                             "area": str(record[f"COD_ASC{depth}_T"]).strip(),
                             "name": str(record[f"DEN_ASC{depth}"]).strip(),
                             "kind": str(record[f"TIPO_ASC{depth}"]).strip(),
                             "within": sorted(sections_of["within"]), "sections": sections_of["sections"],
                             **{name: round(record[name]) for name in COUNTS},
                             **{name: float(record[name]) for name in MEASURES}})
                shapes.append(polygon)
    if held:
        raise ValueError(f"the sections carry {len(held)} areas ISTAT's areas lack: "
                         + ", ".join(code for _depth, code in sorted(held)[:5]))
    return pa.table({
        "code": pa.array([row["code"] for row in rows]),
        "level": pa.array([row["level"] for row in rows], pa.int8()),
        "comune": pa.array([row["comune"] for row in rows]),
        "area": pa.array([row["area"] for row in rows]),
        "name": pa.array([row["name"] for row in rows]),
        "kind": pa.array([row["kind"] for row in rows]),
        "within": pa.array([row["within"] for row in rows], pa.list_(pa.string())),
        "sections": pa.array([row["sections"] for row in rows], pa.int64()),
        **{name: pa.array([row[name] for row in rows], pa.int64()) for name in COUNTS},
        **{name: pa.array([row[name] for row in rows], pa.float64()) for name in MEASURES},
        "geometry": pa.array(shapely.to_wkb(shapes), pa.binary()),
    })


def build(sections_dir: Path, archive: Path, output: Path) -> dict:
    rows = areas(archive, sections(sections_dir / "census-sections-2021", ["PRO_COM", *LEVELS]))
    shapes = shapely.from_wkb(rows["geometry"].to_numpy(zero_copy_only=False))
    west, south, east, north = shapely.total_bounds(shapes)
    summary = {"bbox": [west, south, east, north],
               "geometry_types": [TYPES[kind] for kind in sorted(set(shapely.get_type_id(shapes).tolist()))]}
    data = output / "sub-municipal-areas-2021"
    data.mkdir(parents=True, exist_ok=True)
    target = data / "areas.parquet"
    geoparquet(rows, summary, target)
    held = rows.drop(["geometry"]).to_pylist()
    manifest = {"schema_version": 1, "vintage": "2021", "licence": "CC-BY-4.0",
                "publisher": "ISTAT, Basi territoriali 2021, aree sub comunali", "crs": "OGC:CRS84",
                "source": SOURCE, "source_sha256": digest(archive),
                "file": target.relative_to(output).as_posix(), "sha256": digest(target), "areas": rows.num_rows,
                "comuni": len({row["comune"] for row in held}),
                "levels": {str(depth): {"areas": sum(1 for row in held if row["level"] == depth),
                                        "comuni": len({row["comune"] for row in held if row["level"] == depth}),
                                        "without_sections": sum(1 for row in held
                                                                if row["level"] == depth and not row["sections"]),
                                        "kinds": sorted({row["kind"] for row in held if row["level"] == depth}),
                                        "pop21": sum(row["POP21"] for row in held if row["level"] == depth)}
                           for depth in range(1, len(LEVELS) + 1)},
                **summary}
    (data / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sections", type=Path, required=True, help="the census sections' build")
    parser.add_argument("--areas", type=Path, required=True, help="ISTAT's ASC_21.zip")
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    manifest = build(arguments.sections, arguments.areas, arguments.output)
    print(json.dumps({key: manifest[key] for key in ("areas", "comuni", "levels", "sha256")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
