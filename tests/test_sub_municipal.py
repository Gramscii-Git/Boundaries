import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pyarrow.parquet as pq
import shapely

from scripts import census_sections, sub_municipal
from tests.test_census_sections import region


class SubMunicipalAreaTests(unittest.TestCase):
    def setUp(self):
        self.held = tempfile.TemporaryDirectory()
        self.root = Path(self.held.name)
        self.addCleanup(self.held.cleanup)

    def sections(self, sections: list[int]):
        """Census sections near Aosta built as the sections' build makes them: every one but the first in area
        007003002."""
        region(self.root, "02", sections)
        with mock.patch.object(census_sections, "REGIONS", {"02": "Valle d'Aosta"}):
            census_sections.build(self.root, self.root / "sections")

    def test_an_area_is_the_union_of_its_sections_with_their_counts(self):
        self.sections([1, 2, 3])
        manifest = sub_municipal.build(self.root / "sections", self.root / "build")
        self.assertEqual(manifest["areas"], 1)
        self.assertEqual(manifest["levels"]["1"], {"areas": 1, "comuni": 1, "pop21": 20})
        rows = pq.read_table(self.root / "build" / manifest["file"]).to_pylist()
        [area] = rows
        self.assertEqual((area["code"], area["level"], area["comune"], area["within"], area["sections"]),
                         ("007003002", 1, "007003", [], 2))
        self.assertEqual((area["POP21"], area["FAM21"], area["ABI21"], area["EDI21"]), (20, 8, 10, 4))
        # Two squares apart are one area of two parts.
        shape = shapely.from_wkb(area["geometry"])
        self.assertEqual((shape.geom_type, len(shape.geoms)), ("MultiPolygon", 2))
        recorded = json.loads((self.root / "build/sub-municipal-areas-2021/manifest.json").read_text())
        self.assertEqual(recorded["sha256"], manifest["sha256"])

    def test_a_region_file_that_differs_from_the_sections_manifest_is_refused(self):
        self.sections([1, 2])
        with (self.root / "sections/census-sections-2021/R02.parquet").open("ab") as handle:
            handle.write(b"\0")
        with self.assertRaisesRegex(ValueError, "differs from the sections' manifest"):
            sub_municipal.build(self.root / "sections", self.root / "build")


if __name__ == "__main__":
    unittest.main()
