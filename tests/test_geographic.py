"""Geographic polygons: every drawn shape found by its own identifiers in the pinned source, none invented or left."""

import copy
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import pyarrow.parquet as pq
import shapefile
from shapely import wkb

from scripts.geographic import build, specification

PROJECTION = b'PROJCS["WGS_1984_UTM_Zone_32N"]'


class GeographicBuildTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        archive = self.inputs / "source.zip"
        with zipfile.ZipFile(archive, "w") as held:
            for name, field, codes in (("Reg", "COD_REG", [1, 4]), ("Prov", "COD_PROV", [21, 22, 1])):
                stem = self.root / name
                with shapefile.Writer(str(stem), shapeType=shapefile.POLYGON, encoding="utf-8") as writer:
                    writer.field(field, "N", size=3)
                    for index, code in enumerate(codes):
                        left = 500000 + index * 20000
                        writer.poly([[[left, 4400000], [left, 4410000], [left + 10000, 4410000],
                                      [left + 10000, 4400000], [left, 4400000]]])
                        writer.record(code)
                stem.with_suffix(".prj").write_bytes(PROJECTION)
                for suffix in (".shp", ".shx", ".dbf", ".prj"):
                    held.write(stem.with_suffix(suffix), f"{name}/{name}{suffix}")
        (self.root / "regions.geo.json").write_text(json.dumps({"viewBox": "0 0 10 10", "source": "test", "shapes": [
            {"name": "Piemonte", "aliases": ["01", "ITC1"], "d": "M0,0Z"},
            {"name": "Trentino-Alto Adige", "aliases": ["04"], "d": "M0,0Z"},
            {"name": "Bolzano/Bozen", "aliases": ["22", "ITH1"], "d": "M0,0Z"},
            {"name": "Trento", "aliases": ["21", "ITH2"], "d": "M0,0Z"},
        ]}))
        self.spec = {
            "schema_version": 1,
            "source": {"file": "source.zip", "url": "https://example.org/source.zip",
                       "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()},
            "projection_sha256": hashlib.sha256(PROJECTION).hexdigest(),
            "source_crs": "EPSG:32632", "export_crs": "OGC:CRS84", "reference_date": "2026-01-01",
            "license_id": "test", "geoparquet_version": "1.1.0", "compression": "zstd",
            "layers": {"region": {"member": "Reg/Reg", "code_field": "COD_REG", "digits": 2, "encoding": "utf-8"},
                       "province": {"member": "Prov/Prov", "code_field": "COD_PROV", "digits": 3, "encoding": "utf-8"}},
            "outputs": [{"boundary_set": "regions", "file": "regions.geo.json", "layer": "region",
                         "borrowed": {"ITH1": ["province", "021"], "ITH2": ["province", "022"]}}],
        }

    def written(self, spec):
        path = self.root / "spec.json"
        path.write_text(json.dumps(spec))
        report = build(specification(path), self.inputs, self.root, self.root / "output")
        return report, pq.read_table(self.root / "output" / "regions.parquet").to_pylist()

    def test_each_drawn_shape_gets_its_source_polygon_in_longitude_and_latitude(self):
        report, rows = self.written(self.spec)
        self.assertEqual(report["outputs"][0]["rows"], 4)
        by_code = {row["code"]: row for row in rows}
        self.assertEqual(by_code["01"]["source_code"], "01")
        # Bolzano and Trento are their provinces, by their NUTS codes, whatever number the drawing gives them.
        self.assertEqual((by_code["22"]["source_layer"], by_code["22"]["source_code"]), ("province", "021"))
        self.assertEqual((by_code["21"]["source_layer"], by_code["21"]["source_code"]), ("province", "022"))
        self.assertAlmostEqual(by_code["01"]["area_km2"], 100.0)
        west, south, east, north = wkb.loads(by_code["01"]["geometry"]).bounds
        self.assertTrue(8.9 < west < east < 9.2 and 39.7 < south < north < 39.9)
        geo = json.loads(pq.read_schema(self.root / "output" / "regions.parquet").metadata[b"geo"])
        self.assertEqual(geo["columns"]["geometry"]["encoding"], "WKB")

    def test_a_drawn_shape_naming_no_source_polygon_stops_the_build(self):
        spec = copy.deepcopy(self.spec)
        spec["outputs"][0]["borrowed"] = {"ITH1": ["province", "021"]}
        with self.assertRaisesRegex(ValueError, "names no single source polygon"):
            self.written(spec)

    def test_a_source_polygon_no_shape_draws_stops_the_build(self):
        drawn = json.loads((self.root / "regions.geo.json").read_text())
        drawn["shapes"] = drawn["shapes"][1:]
        (self.root / "regions.geo.json").write_text(json.dumps(drawn))
        with self.assertRaisesRegex(ValueError, "drawn by no shape"):
            self.written(self.spec)

    def test_a_changed_source_or_projection_stops_the_build(self):
        spec = copy.deepcopy(self.spec)
        spec["source"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "checksum differs"):
            self.written(spec)
        spec = copy.deepcopy(self.spec)
        spec["projection_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "projection differs"):
            self.written(spec)


if __name__ == "__main__":
    unittest.main()
