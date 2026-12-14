"""Natural Earth outputs retain the exact reproducible source contract."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts import natural_earth


class NaturalEarthTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).parents[1]
        self.spec = json.loads((self.root / "natural-earth.build.json").read_bytes())

    def test_build_spec_identifies_one_exact_map_units_archive(self):
        source = self.spec["source"]
        self.assertEqual(source["name"], "Natural Earth Admin 0 - Map Units")
        self.assertEqual(source["version"], "5.1.1")
        self.assertTrue(source["url"].endswith("/ne_50m_admin_0_map_units.zip"))
        self.assertEqual(source["member_base"], "ne_50m_admin_0_map_units")
        self.assertRegex(source["sha256"], r"^[0-9a-f]{64}$")

    def test_build_spec_names_the_countries_from_one_exact_countries_archive_of_the_same_release(self):
        names = self.spec["names"]
        self.assertEqual(names["name"], "Natural Earth Admin 0 - Countries")
        self.assertEqual(names["version"], self.spec["source"]["version"])
        self.assertTrue(names["url"].endswith("/ne_50m_admin_0_countries.zip"))
        self.assertRegex(names["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(set(names["language_name_fields"]), {"de", "en", "es", "fr", "it"})

    def test_every_distributed_country_is_named_in_each_language_a_country_of_several_units_too(self):
        for output in self.spec["outputs"]:
            with self.subTest(file=output["file"]):
                body = json.loads((self.root / output["file"]).read_bytes())
                self.assertTrue(all(set(shape["names"]) == {"de", "en", "es", "fr", "it"} for shape in body["shapes"]))
                named = {shape["aliases"][0]: shape["names"]["it"] for shape in body["shapes"]}
                # Belgium and the United Kingdom are several map units each, named only by the countries archive.
                self.assertEqual((named["DE"], named["BE"], named["GB"]), ("Germania", "Belgio", "Regno Unito"))

    def test_distributed_outputs_record_the_pinned_archive_and_unique_aliases(self):
        expected = self.spec["source"]["sha256"]
        for output in self.spec["outputs"]:
            with self.subTest(file=output["file"]):
                body = json.loads((self.root / output["file"]).read_bytes())
                self.assertEqual(body["source_archive_sha256"], expected)
                self.assertIn(self.spec["source"]["name"], body["source"])
                self.assertIn(self.spec["source"]["version"], body["source"])
                aliases = [alias for shape in body["shapes"] for alias in shape["aliases"]]
                self.assertEqual(len(aliases), len(set(aliases)))

    def test_the_countries_polygons_are_written_in_longitude_and_latitude_under_the_drawn_aliases(self):
        from shapely import wkb
        from shapely.geometry import box

        rows = [("IT", "ITA", "Italy", box(6.6, 35.5, 18.5, 47.1), {"it": "Italia"}),
                ("GB", "GBR", "United Kingdom", box(-8, 49.9, 1.8, 60.9), {"it": "Regno Unito"})]
        table = natural_earth._geographic(rows, self.spec["source"], self.spec["identity"], self.spec["geographic"])
        held = {row["code"]: row for row in table.to_pylist()}
        self.assertEqual(held["GB"]["aliases"], ["GB", "GBR", "UK"])
        self.assertEqual(wkb.loads(held["IT"]["geometry"]).bounds, (6.6, 35.5, 18.5, 47.1))
        self.assertTrue(1_000_000 < held["IT"]["area_km2"] < 1_300_000)
        geo = json.loads(table.schema.metadata[b"geo"])
        self.assertEqual(geo["columns"]["geometry"]["crs"]["id"]["code"], "CRS84")

    def test_archive_verification_rejects_a_different_input(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "source.zip"
            archive.write_bytes(b"different source")
            actual = hashlib.sha256(archive.read_bytes()).hexdigest()
            with self.assertRaisesRegex(ValueError, actual):
                natural_earth._verify_archive(archive, self.spec["source"]["sha256"])


if __name__ == "__main__":
    unittest.main()
