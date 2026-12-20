import csv
import json
from pathlib import Path
import unittest

from shapely.geometry import Point, shape

from main import classify

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/osm/processed"


class SpatialTests(unittest.TestCase):
    def test_explicit_tag_and_industrial_land_are_distinct(self):
        rules = {"amenity": {"bank": "finance"}, "landuse": {"industrial": "industrial_land"}}
        self.assertEqual(classify({"amenity": "bank"}, rules), ("finance", "bank", "tag:amenity"))
        self.assertEqual(classify({"landuse": "industrial"}, rules)[0], "industrial_land")
        self.assertIsNone(classify({"name": "Банк"}, rules))

    def test_export_matches_real_region(self):
        region = shape(json.loads((DATA / "region.geojson").read_text(encoding="utf-8"))["features"][0]["geometry"])
        self.assertTrue(region.is_valid)
        with (DATA / "objects.csv").open(newline="", encoding="utf-8-sig") as file:
            rows = list(csv.DictReader(file))
        self.assertTrue(rows)
        self.assertEqual(len(rows), len({(row["osm_type"], row["osm_id"]) for row in rows}))
        for row in rows:
            self.assertTrue(region.covers(Point(float(row["longitude"]), float(row["latitude"]))))
            self.assertEqual(bool(row["municipality_osm_id"]), int(row["municipality_matches"]) == 1)
