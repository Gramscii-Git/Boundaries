"""Build ISTAT's sub-municipal areas of the 2021 census as one GeoParquet file.

ISTAT's census sections of 2021 (`scripts.census_sections`, one GeoParquet file per region, CC BY 4.0) carry the
areas each comune declares inside itself, at up to three levels (`COM_ASC1`, `COM_ASC2`, `COM_ASC3`): municipi,
circoscrizioni, quartieri, zone, as each comune names them. Each area becomes one shape, the union of its sections,
with its code, its level, its comune, the areas of the level above its sections lie in (a comune's levels need not
nest: Torino's statistical zones cross its circoscrizioni), and the census counts of its sections. The build refuses
an area whose sections lie in two comuni. The sections' manifest is read first and every region file is checked
against it.

Run from the repository root with `uv run --group build python -m scripts.sub_municipal --sections DIR --output DIR`,
DIR holding the census sections' build (`census-sections-2021/`).
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from scripts.census_sections import COUNTS, DIGITS, TYPES, geoparquet
from scripts.civic_addresses import digest

LEVELS = ("COM_ASC1", "COM_ASC2", "COM_ASC3")
COLUMNS = ["PRO_COM", *LEVELS, *COUNTS, "geometry"]


def sections(folder: Path) -> list[pa.Table]:
    """Every region's sections, each file checked against the sections' manifest."""
    manifest = json.loads((folder / "manifest.json").read_text())
    tables = []
    for region in manifest["regions"].values():
        path = folder.parent / region["file"]
        if digest(path) != region["sha256"]:
            raise ValueError(f"{path.name} differs from the sections' manifest")
        tables.append(pq.read_table(path, columns=COLUMNS))
    return tables


def areas(tables: list[pa.Table]) -> pa.Table:
    """One row a sub-municipal area: its code, level, comune, the areas above it, counts and the union of its
    sections."""
    held = defaultdict(lambda: {"comuni": set(), "parents": set(), "shapes": [], **{name: 0 for name in COUNTS},
                                "sections": 0})
    for table in tables:
        rows = table.drop(["geometry"]).to_pylist()
        shapes = shapely.from_wkb(table["geometry"].to_numpy(zero_copy_only=False))
        for row, shape in zip(rows, shapes, strict=True):
            for depth, level in enumerate(LEVELS, 1):
                code = row[level]
                if code is None:
                    continue
                area = held[(depth, code)]
                area["comuni"].add(row["PRO_COM"])
                if depth > 1 and row[LEVELS[depth - 2]] is not None:
                    area["parents"].add(row[LEVELS[depth - 2]])
                area["shapes"].append(shape)
                area["sections"] += 1
                for name in COUNTS:
                    area[name] += row[name] or 0
    records = []
    for (depth, code), area in sorted(held.items()):
        if len(area["comuni"]) != 1:
            raise ValueError(f"area {code} lies in {len(area['comuni'])} comuni")
        records.append({"code": code, "level": depth, "comune": next(iter(area["comuni"])),
                        "within": sorted(area["parents"]), "sections": area["sections"],
                        **{name: area[name] for name in COUNTS},
                        "geometry": shapely.set_precision(shapely.union_all(area["shapes"]), 10 ** -DIGITS)})
    return pa.table({
        "code": pa.array([record["code"] for record in records]),
        "level": pa.array([record["level"] for record in records], pa.int8()),
        "comune": pa.array([record["comune"] for record in records]),
        "within": pa.array([record["within"] for record in records], pa.list_(pa.string())),
        "sections": pa.array([record["sections"] for record in records], pa.int64()),
        **{name: pa.array([record[name] for record in records], pa.int64()) for name in COUNTS},
        "geometry": pa.array(shapely.to_wkb([record["geometry"] for record in records]), pa.binary()),
    })


def build(sections_dir: Path, output: Path) -> dict:
    rows = areas(sections(sections_dir / "census-sections-2021"))
    shapes = shapely.from_wkb(rows["geometry"].to_numpy(zero_copy_only=False))
    west, south, east, north = shapely.total_bounds(shapes)
    summary = {"bbox": [west, south, east, north],
               "geometry_types": [TYPES[kind] for kind in sorted(set(shapely.get_type_id(shapes).tolist()))]}
    data = output / "sub-municipal-areas-2021"
    data.mkdir(parents=True, exist_ok=True)
    target = data / "areas.parquet"
    geoparquet(rows, summary, target)
    levels = rows.to_pydict()
    manifest = {"schema_version": 1, "vintage": "2021", "licence": "CC-BY-4.0",
                "publisher": "ISTAT, Basi territoriali 2021", "crs": "OGC:CRS84", "file": target.relative_to(output).as_posix(),
                "sha256": digest(target), "areas": rows.num_rows,
                "levels": {str(depth): {"areas": sum(1 for level in levels["level"] if level == depth),
                                        "comuni": len({comune for level, comune in zip(levels["level"], levels["comune"],
                                                                                         strict=True) if level == depth}),
                                        "pop21": sum(count for level, count in zip(levels["level"], levels["POP21"],
                                                                                   strict=True) if level == depth)}
                           for depth in range(1, len(LEVELS) + 1)},
                **summary}
    (data / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sections", type=Path, required=True, help="the census sections' build")
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    manifest = build(arguments.sections, arguments.output)
    print(json.dumps({key: manifest[key] for key in ("areas", "levels", "sha256")}))


if __name__ == "__main__":
    main()
