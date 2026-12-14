"""Build the Hugging Face boundary dataset from verified distribution assets."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq
from datasets import load_dataset
from datasets.info import DatasetInfosDict
from huggingface_hub import DatasetCard
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Publication(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    readme: str = Field(min_length=1)
    documents: list[str] = Field(min_length=1)
    previews: list[str]
    table_compression: str = Field(min_length=1)

    @model_validator(mode="after")
    def paths(self):
        paths = [self.readme, *self.documents, *self.previews]
        if len(set(paths)) != len(paths):
            raise ValueError("publication source paths must be distinct")
        if any(not name.strip() or PurePosixPath(name).is_absolute()
               or '..' in PurePosixPath(name).parts for name in paths):
            raise ValueError("publication source paths must remain inside the repository")
        return self


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _geographic(root: Path, asset: dict, body: dict) -> dict[str, dict]:
    """A boundary set's geographic polygons by the code each drawn shape is named by first, when it has them: every
    drawn shape exactly one."""
    if "geographic" not in asset:
        return {}
    path = root / asset["geographic"]["file"]
    if _digest(path) != asset["geographic"]["sha256"]:
        raise ValueError(f"geographic asset checksum differs: {asset['geographic']['file']}")
    held = {row["code"]: row for row in pq.read_table(path, columns=["code", "area_km2", "geometry"]).to_pylist()}
    if set(held) != {shape["aliases"][0] for shape in body["shapes"]}:
        raise ValueError(f"geographic polygons differ from the drawn shapes: {asset['id']}")
    return held


def _row(asset: dict, license_: dict, body: dict, shape: dict, geographic: dict[str, dict]) -> dict:
    polygon = geographic.get(shape["aliases"][0], {})
    return {
        "boundary_set_id": asset["id"],
        "source_file": asset["file"],
        "scope": asset["scope"],
        "level": asset["level"],
        "classification": (asset["classification"] if asset["classification_field"] is None
                           else shape[asset["classification_field"]]),
        "vintage": asset["vintage"],
        "identifiers": asset["identifiers"],
        "license_id": asset["license"],
        "commercial_use": license_["commercial_use"],
        "view_box": body["viewBox"],
        "source": body["source"],
        "source_archive_sha256": body.get("source_archive_sha256"),
        "source_geometry_sha256": body.get("source_geometry_sha256"),
        "source_identity_sha256": body.get("source_identity_sha256"),
        "source_geometry_valid": shape.get("source_geometry_valid"),
        "source_invalid_geometry_codes": body.get("source_invalid_geometry_codes"),
        "reference_date": body.get("reference_date"),
        "outside_codes": body.get("outside"),
        "partially_clipped_codes": body.get("partially_clipped"),
        "name": shape["name"],
        "names": shape.get("names"),
        "aliases": shape["aliases"],
        "svg_path": shape["d"],
        "boundary_date": shape.get("boundary_date"),
        "frame_id": shape.get("frame"),
        "parent_codes": shape.get("parents"),
        "area_km2": polygon.get("area_km2"),
        "geometry": polygon.get("geometry"),
    }


def _schemas(output: Path, groups) -> dict:
    card = DatasetCard.load(str(output / "README.md"))
    infos = DatasetInfosDict.from_dataset_card_data(card.data)
    for group in groups:
        if group not in infos or infos[group].features is None:
            raise ValueError(f"publication column schema is missing: {group}")
    return {group: infos[group].features for group in groups}


def validate_rows(output: Path, release: dict) -> None:
    _schemas(output, release["data_files"])
    with TemporaryDirectory() as cache:
        for group, file in release["data_files"].items():
            dataset = load_dataset(
                str(output.resolve()), name=group, split="train", cache_dir=cache,
            )
            if len(dataset) != file["rows"]:
                raise ValueError(f"publication row count differs: {group}")


def build(root: Path, output: Path) -> dict:
    manifest = json.loads((root / "boundary-sets.json").read_bytes())
    publication = Publication.model_validate(manifest["publication"])
    if output.exists() and any(output.iterdir()):
        raise ValueError("Hugging Face publication output directory is not empty")
    output.mkdir(parents=True, exist_ok=True)
    data = output / "data"
    data.mkdir(exist_ok=True)
    shutil.copy2(root / publication.readme, output / "README.md")
    for name in publication.documents:
        (output / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / name, output / name)
    for name in publication.previews:
        (output / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / name, output / name)

    grouped: dict[str, list[dict]] = {
        license_["viewer_config"]: [] for license_ in manifest["licenses"].values()
    }
    schemas = _schemas(output, grouped)
    for asset in manifest["boundary_sets"]:
        source = root / asset["file"]
        if _digest(source) != asset["sha256"]:
            raise ValueError(f"boundary asset checksum differs: {asset['file']}")
        body = json.loads(source.read_bytes())
        if len(body["shapes"]) != asset["shapes"]:
            raise ValueError(f"boundary asset shape count differs: {asset['file']}")
        license_ = manifest["licenses"][asset["license"]]
        group = license_["viewer_config"]
        geographic = _geographic(root, asset, body)
        grouped[group].extend(_row(asset, license_, body, shape, geographic) for shape in body["shapes"])
        shutil.copy2(source, output / asset["file"])
        if geographic:
            (output / asset["geographic"]["file"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / asset["geographic"]["file"], output / asset["geographic"]["file"])

    release = {"schema_version": 1, "dataset_id": manifest["dataset_id"], "data_files": {}}
    for group, rows in grouped.items():
        target = data / f"{group}.parquet"
        table = pa.Table.from_pylist(rows, schema=schemas[group].arrow_schema)
        pq.write_table(table, target, compression=publication.table_compression)
        release["data_files"][group] = {
            "file": str(target.relative_to(output)),
            "rows": len(rows),
            "sha256": _digest(target),
        }
    validate_rows(output, release)
    (output / "publication.json").write_bytes(
        (json.dumps(release, ensure_ascii=False, indent=2) + "\n").encode()
    )
    return release


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).parents[1])
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    release = build(args.root, args.output)
    print(json.dumps(release, indent=2))


if __name__ == "__main__":
    main()
