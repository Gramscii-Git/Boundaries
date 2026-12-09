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

from scripts import census_sections, sub_municipal
from tests.test_census_sections import region

AREAS = {1: [(7003001, "01", "Municipio 1", "Municipio"), (7003002, "02", "Municipio 2", "Municipio")],
         2: [(7003001, "01", "Centro", "Nucleo di Identità Locale")],
         3: [(7003001, "01", "Zona 1", "Zona Urbanistica")]}


def areas(directory: Path, levels: dict[int, list] | None = None) -> Path:
    """ISTAT's ASC_21.zip with Aosta's areas, each a 100 m square in UTM 32N, the level-1 measures written in lower
    case as ISTAT does."""
    path = directory / "ASC_21.zip"
    with zipfile.ZipFile(path, "w") as zipped:
        for level, held in (levels or AREAS).items():
            shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
            with shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYGON) as writer:
                for name in ("COD_REG", "COD_UTS", "PRO_COM", f"COM_ASC{level}"):
                    writer.field(name, "N", 13)
                for name in (f"COD_ASC{level}_T", f"DEN_ASC{level}", f"TIPO_ASC{level}"):
                    writer.field(name, "C", 80)
                for name in ("POP21", "FAM21", "ABI21", "EDI21"):
                    writer.field(name, "F", 19, 11)
                for name in (("Shape_Leng", "Shape_Area") if level == 1 else ("SHAPE_Leng", "SHAPE_Area")):
                    writer.field(name, "F", 19, 11)
                for index, (code, text, name, kind) in enumerate(held):
                    x, y = 370000 + 200 * index, 5070000
                    writer.poly([[[x, y], [x, y + 100], [x + 100, y + 100], [x + 100, y], [x, y]]])
                    writer.record(2, 7, 7003, code, text, name, kind, 120.0, 50.0, 60.0, 8.0, 400.0, 10000.0)
            for part, body in (("shp", shp), ("shx", shx), ("dbf", dbf)):
                zipped.writestr(f"ASC_21/ASC_Liv_{level}_2021.{part}", body.getvalue())
            table = f"PRO_COM\tCOM_ASC{level}\n" + "".join(f"7003\t{area[0]}\n" for area in held)
            zipped.writestr(f"ASC_21/Tab_ASC/ASC_Liv_{level}_2021.csv", table.encode("latin-1"))
    return path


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

    def test_every_area_istat_draws_is_named_with_what_its_sections_say(self):
        self.sections([1, 2, 3])
        manifest = sub_municipal.build(self.root / "sections", areas(self.root), self.root / "build")
        self.assertEqual((manifest["areas"], manifest["comuni"]), (4, 1))
        self.assertEqual(manifest["levels"]["1"], {"areas": 2, "comuni": 1, "without_sections": 1,
                                                   "kinds": ["Municipio"], "pop21": 240})
        rows = {(row["level"], row["code"]): row for row in pq.read_table(self.root / "build" / manifest["file"])
                .to_pylist()}
        second = rows[(1, "007003002")]
        self.assertEqual((second["comune"], second["area"], second["name"], second["kind"], second["within"],
                          second["sections"], second["POP21"], second["SHAPE_Area"]),
                         ("007003", "02", "Municipio 2", "Municipio", [], 2, 120, 10000.0))
        # An area no section carries keeps ISTAT's own polygon.
        self.assertEqual(rows[(1, "007003001")]["sections"], 0)
        centre = shapely.from_wkb(rows[(2, "007003001")]["geometry"]).centroid
        self.assertTrue(7.3 < centre.x < 7.4 and 45.7 < centre.y < 45.8, centre)
        recorded = json.loads((self.root / "build/sub-municipal-areas-2021/manifest.json").read_text())
        self.assertEqual(recorded["sha256"], manifest["sha256"])

    def test_an_area_the_sections_carry_and_istat_s_areas_lack_is_refused(self):
        self.sections([1, 2])
        held = {**AREAS, 1: AREAS[1][:1]}
        with self.assertRaisesRegex(ValueError, "the sections carry 1 areas ISTAT's areas lack: 007003002"):
            sub_municipal.build(self.root / "sections", areas(self.root, held), self.root / "build")

    def test_a_region_file_that_differs_from_the_sections_manifest_is_refused(self):
        self.sections([1, 2])
        with (self.root / "sections/census-sections-2021/R02.parquet").open("ab") as handle:
            handle.write(b"\0")
        with self.assertRaisesRegex(ValueError, "differs from the sections' manifest"):
            sub_municipal.build(self.root / "sections", areas(self.root), self.root / "build")


if __name__ == "__main__":
    unittest.main()
