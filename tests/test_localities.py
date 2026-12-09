import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import pyarrow.parquet as pq
import shapefile
import shapely

from scripts import census_sections, localities
from tests.test_census_sections import region


def listed(directory: Path, codes: list[int]) -> Path:
    """ISTAT's LocalitaPuntuali_21.zip with one point per locality near Aosta, in UTM 32N."""
    path = directory / "LocalitaPuntuali_21.zip"
    shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
    with shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POINT) as writer:
        for name in ("COD_REG", "COD_UTS", "PRO_COM", "LOC_ID", "LOC", "TIPO_LOC"):
            writer.field(name, "N", 13)
        writer.field("NOME", "C", 80)
        writer.field("CENTRO_CL", "N", 2)
        writer.field("ALTITUDINE", "C", 10)
        for name in ("POP21", "FAM21", "ABI21", "EDI21", "POINT_X", "POINT_Y"):
            writer.field(name, "F", 19, 4)
        for index, code in enumerate(codes):
            x, y = 370050 + 200 * index, 5070050
            writer.point(x, y)
            writer.record(2, 7, 7003, code, code % 100000, 1 if index == 0 else 4, f"Località {index}", 1 - min(index, 1),
                          "583", 30.0, 12.0, 15.0, 6.0, x, y)
    with zipfile.ZipFile(path, "w") as zipped:
        for part, body in (("shp", shp), ("shx", shx), ("dbf", dbf)):
            zipped.writestr(f"LocalitaPuntuali_21/Localita_2021_Point.{part}", body.getvalue())
    return path


class LocalityTests(unittest.TestCase):
    def setUp(self):
        self.held = tempfile.TemporaryDirectory()
        self.root = Path(self.held.name)
        self.addCleanup(self.held.cleanup)
        region(self.root, "02", [1, 2, 3])
        with mock.patch.object(census_sections, "REGIONS", {"02": "Valle d'Aosta"}):
            census_sections.build(self.root, self.root / "sections")

    def test_a_locality_is_istat_s_point_and_the_union_of_the_sections_that_carry_it(self):
        manifest = localities.build(self.root / "sections", listed(self.root, [700310001, 700380001]),
                                    self.root / "build")
        self.assertEqual((manifest["localities"], manifest["comuni"], manifest["without_sections"]), (2, 1, 1))
        self.assertEqual(manifest["kinds"], {"centro abitato": 1, "nucleo abitato": 0, "località produttiva": 0,
                                             "case sparse": 1})
        first, second = pq.read_table(self.root / "build" / manifest["file"]).to_pylist()
        self.assertEqual((first["code"], first["comune"], first["name"], first["kind"], first["centre"],
                          first["altitude"], first["sections"], first["POP21"]),
                         ("00700310001", "007003", "Località 0", "centro abitato", True, 583, 3, 30))
        self.assertTrue(7.3 < first["longitude"] < 7.4 and 45.7 < first["latitude"] < 45.8)
        # Three sections apart are one locality of three parts; a locality no section carries has no polygon.
        shape = shapely.from_wkb(first["geometry"])
        self.assertEqual((shape.geom_type, len(shape.geoms)), ("MultiPolygon", 3))
        self.assertEqual((second["sections"], second["geometry"]), (0, None))
        recorded = json.loads((self.root / "build/localities-2021/manifest.json").read_text())
        self.assertEqual(recorded["sha256"], manifest["sha256"])

    def test_a_comune_s_case_sparse_pieces_make_its_one_locality_of_the_list(self):
        region(self.root, "02", [1, 2, 3], localities={2: (4, 700340001), 3: (4, 700340002)})
        with mock.patch.object(census_sections, "REGIONS", {"02": "Valle d'Aosta"}):
            census_sections.build(self.root, self.root / "sections")
        manifest = localities.build(self.root / "sections", listed(self.root, [700310001, 700380001]),
                                    self.root / "build")
        first, sparse = pq.read_table(self.root / "build" / manifest["file"]).to_pylist()
        self.assertEqual((first["sections"], sparse["code"], sparse["kind"], sparse["sections"]),
                         (1, "00700380001", "case sparse", 2))
        self.assertEqual(manifest["without_sections"], 0)

    def test_a_locality_the_sections_carry_and_istat_s_list_lacks_is_refused(self):
        with self.assertRaisesRegex(ValueError, "the sections carry 1 localities ISTAT's list lacks: 00700310001"):
            localities.build(self.root / "sections", listed(self.root, [700380001]), self.root / "build")


if __name__ == "__main__":
    unittest.main()
