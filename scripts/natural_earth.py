"""Build reproducible country geometry from one pinned Natural Earth archive, each country named in the languages
a second pinned archive of the same release writes its name in."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
import zipfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import shapefile
from pyproj import CRS, Geod, Transformer
from shapely.geometry import box
from shapely.geometry import shape as to_shape
from shapely.ops import transform, unary_union


def _load(path: Path) -> dict:
    value = json.loads(path.read_bytes())
    if value.get("schema_version") != 1:
        raise ValueError("Natural Earth build specification requires schema version 1")
    return value


def _verify_archive(path: Path, expected: str) -> None:
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != expected:
        raise ValueError(f"Natural Earth archive checksum differs: {actual}")


def _reader(archive: Path, member_base: str, directory: Path):
    required = [f"{member_base}.{suffix}" for suffix in ("shp", "shx", "dbf", "prj", "cpg")]
    with zipfile.ZipFile(archive) as source:
        names = set(source.namelist())
        missing = set(required) - names
        if missing:
            raise ValueError(f"Natural Earth archive omits members: {sorted(missing)}")
        for name in required:
            target = directory / name
            target.write_bytes(source.read(name))
    return shapefile.Reader(str(directory / f"{member_base}.shp"))


def _languages(fields: dict, names: dict) -> dict[str, str]:
    """A record's name in each language the source writes one in."""
    return {language: fields[field].strip() for language, field in names["language_name_fields"].items()
            if isinstance(fields.get(field), str) and fields[field].strip()}


def _countries(reader, names: dict) -> dict[str, dict[str, str]]:
    """Each country of the countries archive by its alpha-3 code, with its name in each language: the map units archive
    writes no translated name of a country made of several units (Belgium's three regions, the United Kingdom's four
    nations)."""
    named = {}
    for record in reader.records():
        fields = record.as_dict()
        code = fields[names["key_field"]]
        if isinstance(code, str) and len(code) == 3 and code.isupper() and (languages := _languages(fields, names)):
            named[code] = languages
    return named


def _records(reader, identity: dict, names: dict, countries: dict[str, dict[str, str]]
             ) -> list[tuple[str, str, str, object, dict]]:
    grouped = {}
    aliases = identity["aliases"]
    missing = identity["missing_code"]
    for record, held in zip(reader.records(), reader.shapes(), strict=True):
        fields = record.as_dict()
        record_id = fields[identity["record_id_field"]]
        override = identity["overrides"].get(record_id, {})
        alpha2 = override.get("alpha2", fields[identity["alpha2_field"]])
        alpha3 = override.get("alpha3", fields[identity["alpha3_field"]])
        name = fields[identity["name_field"]]
        group_name = fields[identity["group_name_field"]]
        if alpha2 == missing or alpha3 == missing:
            continue
        if not isinstance(alpha2, str) or len(alpha2) != 2 or not alpha2.isupper():
            raise ValueError(f"Natural Earth alpha-2 identity is invalid: {alpha2!r}")
        if not isinstance(alpha3, str) or len(alpha3) != 3 or not alpha3.isupper():
            raise ValueError(f"Natural Earth alpha-3 identity is invalid: {alpha3!r}")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"Natural Earth {alpha3} has no English name")
        if not isinstance(group_name, str) or not group_name.strip():
            raise ValueError(f"Natural Earth {alpha3} has no group name")
        geometry = to_shape(held.__geo_interface__)
        if geometry.is_empty or not geometry.is_valid:
            raise ValueError(f"Natural Earth {alpha3} geometry is invalid")
        entry = grouped.setdefault((alpha2, alpha3), {"names": set(), "group_names": set(), "geometries": [],
                                                      "languages": {}})
        entry["names"].add(name.strip())
        entry["languages"][name.strip()] = _languages(fields, names)
        entry["group_names"].add(group_name.strip())
        entry["geometries"].append(geometry)
    rows = []
    for (alpha2, alpha3), entry in grouped.items():
        repeated = len(entry["geometries"]) > 1
        names = entry["group_names"] if repeated else entry["names"]
        configured_name = identity["group_names"].get(alpha2)
        if configured_name is not None:
            names = {configured_name}
        if len(names) != 1:
            raise ValueError(f"Natural Earth {alpha3} has ambiguous grouped names: {sorted(names)}")
        geometry = unary_union(entry["geometries"])
        if geometry.is_empty or not geometry.is_valid:
            raise ValueError(f"Natural Earth {alpha3} grouped geometry is invalid")
        # The country's names as the countries archive writes them; a unit it does not list as a country (an
        # overseas territory coded on its own) keeps its own, and only where the unit is alone.
        name = next(iter(names))
        own = entry["languages"][name] if not repeated else {}
        rows.append((alpha2, alpha3, name, geometry, countries.get(alpha3, own)))
    unknown = set(aliases) - {row[0] for row in rows}
    if unknown:
        raise ValueError(f"configured aliases reference absent countries: {sorted(unknown)}")
    return rows


def _path(geometry, tolerance: float, scale: float, left: float, top: float) -> str:
    simplified = geometry.simplify(tolerance, preserve_topology=True)
    polygons = getattr(simplified, "geoms", [simplified])
    parts = []
    for polygon in polygons:
        if polygon.is_empty or polygon.geom_type != "Polygon":
            continue
        for ring in [polygon.exterior, *polygon.interiors]:
            points = [f"{(x - left) * scale:.1f},{(top - y) * scale:.1f}" for x, y in ring.coords]
            if len(points) >= 4:
                parts.append("M" + "L".join(points) + "Z")
    if not parts:
        raise ValueError("projected country geometry produces no SVG path")
    return "".join(parts)


def _build(rows, source: dict, identity: dict, output: dict) -> dict:
    transformer = Transformer.from_crs("EPSG:4326", output["projection"], always_xy=True)
    projected = [
        (alpha2, alpha3, name, transform(transformer.transform, geometry), languages)
        for alpha2, alpha3, name, geometry, languages in rows
    ]
    frame = output["frame"]
    if frame is None:
        bounds = [row[3].bounds for row in projected]
        frame = [
            min(item[0] for item in bounds), min(item[1] for item in bounds),
            max(item[2] for item in bounds), max(item[3] for item in bounds),
        ]
    clip = box(*frame)
    selected = []
    for alpha2, alpha3, name, geometry, languages in projected:
        clipped = geometry.intersection(clip)
        if clipped.is_empty:
            continue
        selected.append((alpha2, alpha3, name, clipped, languages))
    left, bottom, right, top = frame
    width = output["canvas_width"]
    scale = width / (right - left)
    shapes = []
    seen = set()
    for alpha2, alpha3, name, geometry, languages in selected:
        values = _aliases(alpha2, alpha3, identity)
        if seen.intersection(values):
            raise ValueError(f"country aliases are ambiguous: {values}")
        seen.update(values)
        shapes.append({
            "aliases": values,
            "name": name,
            **({"names": dict(sorted(languages.items()))} if languages else {}),
            "d": _path(geometry, output["simplification_tolerance"], scale, left, top),
        })
    shapes.sort(key=lambda item: item["aliases"][0])
    return {
        "viewBox": f"0 0 {width:.0f} {(top - bottom) * scale:.1f}",
        "source": (
            f"{source['name']}, {source['version']}, {source['scale']}, "
            f"{source['license']}"
        ),
        "source_archive_sha256": source["sha256"],
        "shapes": shapes,
    }


def _aliases(alpha2: str, alpha3: str, identity: dict) -> list[str]:
    return [alpha2, alpha3, *identity["aliases"].get(alpha2, [])]


def _geographic(rows, source: dict, identity: dict, geographic: dict) -> pa.Table:
    """Each country's own polygons in longitude and latitude, as the archive holds them (unprojected, unsimplified), under
    the aliases the drawn world names it by, with its area measured on the WGS84 ellipsoid: a value measured inside a
    country and the map drawing it name one place."""
    kinds, table, ellipsoid = set(), [], Geod(ellps="WGS84")
    for alpha2, alpha3, name, geometry, _languages in sorted(rows, key=lambda row: row[:3]):
        kinds.add(geometry.geom_type)
        table.append({"boundary_set_id": geographic["boundary_set"], "code": alpha2, "name": name,
                      "aliases": _aliases(alpha2, alpha3, identity),
                      "area_km2": round(abs(ellipsoid.geometry_area_perimeter(geometry)[0]) / 1_000_000, 6),
                      "source_geometry_valid": geometry.is_valid,
                      "license_id": geographic["license_id"], "geometry": geometry.wkb})
    geo = {"version": geographic["geoparquet_version"], "primary_column": "geometry",
           "columns": {"geometry": {"encoding": "WKB", "geometry_types": sorted(kinds),
                                    "crs": CRS.from_user_input("OGC:CRS84").to_json_dict()}}}
    return pa.Table.from_pylist(table).replace_schema_metadata(
        {b"geo": json.dumps(geo).encode(), b"source": json.dumps(source).encode()})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", required=True, type=Path)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--names-archive", required=True, type=Path, help="the countries archive naming each country")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--geographic", type=Path, help="the directory the countries' polygons are written to")
    args = parser.parse_args()
    spec = _load(args.spec)
    _verify_archive(args.archive, spec["source"]["sha256"])
    args.output.mkdir(parents=True, exist_ok=True)
    _verify_archive(args.names_archive, spec["names"]["sha256"])
    with tempfile.TemporaryDirectory() as held:
        reader = _reader(args.archive, spec["source"]["member_base"], Path(held))
        countries = _countries(_reader(args.names_archive, spec["names"]["member_base"], Path(held)), spec["names"])
        rows = _records(reader, spec["identity"], spec["names"], countries)
        for output in spec["outputs"]:
            body = _build(rows, spec["source"], spec["identity"], output)
            target = args.output / output["file"]
            target.write_bytes(
                (json.dumps(body, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
            )
            print(f"{target.name}: {len(body['shapes'])} shapes")
        if args.geographic is not None:
            geographic = spec["geographic"]
            args.geographic.mkdir(parents=True, exist_ok=True)
            target = args.geographic / f"{geographic['boundary_set']}.parquet"
            pq.write_table(_geographic(rows, spec["source"], spec["identity"], geographic), target,
                           compression=geographic["compression"])
            print(f"{target.name}: {hashlib.sha256(target.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
