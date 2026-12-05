"""Geographic polygons for drawn boundary sets: each shape of a set's file, found by its own identifiers in the pinned
source it was drawn from, written as GeoParquet in longitude and latitude, so that values measured inside a boundary
(a raster's statistics, a point's place) and the drawn map name the same places."""

import argparse
import hashlib
import json
import re
import zipfile
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import pyarrow as pa
import pyarrow.parquet as pq
import shapefile
from pyproj import CRS, Transformer
from shapely.geometry import shape
from shapely.ops import transform


def fields(value, names):
    if not isinstance(value, dict) or set(value) != set(names.split()):
        raise ValueError(f"configuration requires exactly these fields: {names}")


def specification(path: Path) -> dict:
    spec = json.loads(path.read_bytes())
    fields(spec, "schema_version source projection_sha256 source_crs export_crs reference_date license_id "
                 "geoparquet_version compression layers outputs")
    if spec["schema_version"] != 1:
        raise ValueError("geographic build schema_version must be 1")
    fields(spec["source"], "file url sha256")
    url = urlsplit(spec["source"]["url"])
    if (Path(spec["source"]["file"]).name != spec["source"]["file"] or url.scheme != "https" or not url.hostname
            or re.fullmatch(r"[a-f0-9]{64}", spec["source"]["sha256"]) is None
            or re.fullmatch(r"[a-f0-9]{64}", spec["projection_sha256"]) is None):
        raise ValueError("source requires a local filename, HTTPS URL and SHA-256 digests")
    date.fromisoformat(spec["reference_date"])
    CRS.from_user_input(spec["source_crs"])
    CRS.from_user_input(spec["export_crs"])
    if not isinstance(spec["layers"], dict) or not spec["layers"]:
        raise ValueError("layers must declare at least one source layer")
    for layer in spec["layers"].values():
        fields(layer, "member code_field digits encoding")
        if type(layer["digits"]) is not int or layer["digits"] <= 0:
            raise ValueError("a layer's code digits must be a positive integer")
    if not isinstance(spec["outputs"], list) or not spec["outputs"]:
        raise ValueError("outputs must declare at least one boundary set")
    for output in spec["outputs"]:
        fields(output, "boundary_set file layer borrowed")
        if output["layer"] not in spec["layers"] or Path(output["file"]).name != output["file"]:
            raise ValueError("an output names an undeclared layer or a path outside the repository root")
        for layer, code in output["borrowed"].values():
            if layer not in spec["layers"] or layer == output["layer"]:
                raise ValueError("a borrowed shape comes from another declared layer")
            if not isinstance(code, str) or len(code) != spec["layers"][layer]["digits"]:
                raise ValueError("a borrowed shape names a code of its layer's digits")
    if len({output["boundary_set"] for output in spec["outputs"]}) != len(spec["outputs"]):
        raise ValueError("each boundary set is written once")
    return spec


def source_features(archive: zipfile.ZipFile, spec: dict, name: str) -> dict:
    """A source layer's polygons by their codes, written with the layer's digits: every code once."""
    layer = spec["layers"][name]
    projection = archive.read(layer["member"] + ".prj")
    if hashlib.sha256(projection).hexdigest() != spec["projection_sha256"]:
        raise ValueError(f"source layer projection differs from the pinned one: {name}")
    reader = shapefile.Reader(shp=archive.open(layer["member"] + ".shp"), shx=archive.open(layer["member"] + ".shx"),
                              dbf=archive.open(layer["member"] + ".dbf"), encoding=layer["encoding"])
    held = {}
    for record in reader.iterShapeRecords():
        value = record.record[layer["code_field"]]
        code = str(value).zfill(layer["digits"]) if isinstance(value, int) else str(value)
        if len(code) != layer["digits"] or not code.isdigit():
            raise ValueError(f"source code is not of the layer's digits: {name}/{code}")
        if code in held:
            raise ValueError(f"source code appears twice: {name}/{code}")
        held[code] = shape(record.shape.__geo_interface__)
    return held


def matched(drawn: dict, output: dict, layers: dict, spec: dict) -> list[tuple[dict, str, str]]:
    """Each drawn shape with the layer and code of its source polygon: a borrowed identifier names them, else the one
    alias that is a code of the output's layer. Every polygon of that layer is drawn exactly once."""
    primary = layers[output["layer"]]
    pairs, used = [], set()
    for item in drawn["shapes"]:
        borrowed = [output["borrowed"][alias] for alias in item["aliases"] if alias in output["borrowed"]]
        found = borrowed or [[output["layer"], alias] for alias in item["aliases"] if alias in primary]
        if len(found) != 1:
            raise ValueError(f"a drawn shape names no single source polygon: {output['boundary_set']}/{item['name']}")
        layer, code = found[0]
        if (layer, code) in used:
            raise ValueError(f"two drawn shapes name one source polygon: {output['boundary_set']}/{code}")
        if code not in layers[layer]:
            raise ValueError(f"a borrowed code is absent from its source layer: {layer}/{code}")
        used.add((layer, code))
        pairs.append((item, layer, code))
    missing = sorted(set(primary) - {code for layer, code in used if layer == output["layer"]})
    if missing:
        raise ValueError(f"source polygons are drawn by no shape: {output['boundary_set']}: {missing[:5]}")
    return pairs


def build(spec: dict, inputs: Path, root: Path, output_dir: Path) -> dict:
    source = inputs / spec["source"]["file"]
    if hashlib.sha256(source.read_bytes()).hexdigest() != spec["source"]["sha256"]:
        raise ValueError(f"geographic source checksum differs: {spec['source']['file']}")
    converter = Transformer.from_crs(spec["source_crs"], spec["export_crs"], always_xy=True)
    with zipfile.ZipFile(source) as archive:
        layers = {name: source_features(archive, spec, name) for name in spec["layers"]}
    output_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for output in spec["outputs"]:
        drawn = json.loads((root / output["file"]).read_bytes())
        rows, invalid, kinds = [], [], set()
        for item, layer, code in matched(drawn, output, layers, spec):
            polygon = layers[layer][code]
            kinds.add(polygon.geom_type)
            if not polygon.is_valid:
                invalid.append(item["aliases"][0])
            rows.append({
                "boundary_set_id": output["boundary_set"], "code": item["aliases"][0], "name": item["name"],
                "aliases": item["aliases"], "source_layer": layer, "source_code": code,
                "area_km2": round(polygon.area / 1_000_000, 6), "source_geometry_valid": polygon.is_valid,
                "reference_date": spec["reference_date"], "license_id": spec["license_id"],
                "geometry": transform(converter.transform, polygon).wkb,
            })
        table = pa.Table.from_pylist(rows)
        geo = {"version": spec["geoparquet_version"], "primary_column": "geometry",
               "columns": {"geometry": {"encoding": "WKB",
                                        "geometry_types": sorted(kinds),
                                        "crs": CRS.from_user_input(spec["export_crs"]).to_json_dict()}}}
        table = table.replace_schema_metadata({b"geo": json.dumps(geo).encode(),
                                               b"source": json.dumps(spec["source"]).encode()})
        target = output_dir / f"{output['boundary_set']}.parquet"
        pq.write_table(table, target, compression=spec["compression"])
        written.append({"boundary_set": output["boundary_set"], "file": target.name, "rows": len(rows),
                        "invalid_source_geometry": invalid,
                        "sha256": hashlib.sha256(target.read_bytes()).hexdigest()})
    return {"source": spec["source"], "outputs": written}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    report = build(specification(arguments.spec), arguments.inputs, arguments.spec.resolve().parent, arguments.output)
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
