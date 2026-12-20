import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re

import pandas as pd
from pyproj import Geod

import main

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data/osm/raw"
NAME = "far-eastern-fed-district-261207.osm.pbf"
OUTPUT = ROOT / "data/osm/stage6_extract"


def validate_extract():
    path = RAW / NAME
    if not path.is_file():
        path = RAW / (NAME + ".part")
    expected = (RAW / (NAME + ".md5")).read_text(encoding="ascii").split()[0].lower()
    if not re.fullmatch(r"[a-f0-9]{32}", expected):
        raise ValueError("Некорректная контрольная сумма Geofabrik")
    with path.open("rb") as file:
        actual = file_digest(file, "md5").hexdigest()
    if actual != expected:
        raise ValueError(f"{path.name}: MD5 {actual}, ожидалось {expected}. Проверьте полноту загрузки.")
    if path.suffix == ".part":
        path = path.rename(RAW / NAME)
    return path, expected


def compare(skip_extract=False):
    checksum = None
    if not skip_extract or (RAW / NAME).is_file() or (RAW / (NAME + ".part")).is_file():
        path, checksum = validate_extract()
    if not skip_extract:
        config = json.loads((ROOT / "region_kamchatka.json").read_text(encoding="utf-8-sig"))
        main.collect(config, path, output=OUTPUT, export_geometry=True)
    base = pd.read_csv(ROOT / "data/osm/processed/objects.csv", dtype={"osm_id": str})
    checked = pd.read_csv(OUTPUT / "objects.csv", dtype={"osm_id": str})
    keys = ["osm_type", "osm_id"]
    both = base.merge(checked, on=keys, suffixes=("_geo2day", "_geofabrik"), validate="one_to_one")
    moved = both.loc[both.latitude_geo2day.ne(both.latitude_geofabrik)
                     | both.longitude_geo2day.ne(both.longitude_geofabrik)].copy()
    moved["offset_m"] = Geod(ellps="WGS84").inv(
        moved.longitude_geo2day.to_numpy(), moved.latitude_geo2day.to_numpy(),
        moved.longitude_geofabrik.to_numpy(), moved.latitude_geofabrik.to_numpy(),
    )[2]
    summary = {
        "geofabrik_url": f"https://download.geofabrik.de/russia/{NAME}",
        "geofabrik_md5_published": (RAW / (NAME + ".md5")).read_text(encoding="ascii").split()[0].lower(),
        "geofabrik_md5_verified": checksum,
        "geofabrik_audit": json.loads((OUTPUT / "audit.json").read_text(encoding="utf-8")),
        "geo2day_count": len(base), "geofabrik_count": len(checked), "both": len(both),
        "only_geo2day": len(base) - len(both), "only_geofabrik": len(checked) - len(both),
        "category_changes_among_shared": int(both.category_geo2day.ne(both.category_geofabrik).sum()),
        "municipality_changes_among_shared": int(
            both.municipality_osm_id_geo2day.fillna(-1).ne(both.municipality_osm_id_geofabrik.fillna(-1)).sum()
        ),
        "coordinate_changes_among_shared": len(moved),
    }
    tables = ROOT / "results/tables"
    tables.mkdir(parents=True, exist_ok=True)
    main.write_json(tables / "osm_snapshot_comparison.json", summary)
    moved[keys + ["category_geofabrik", "coordinate_method_geo2day", "coordinate_method_geofabrik",
                  "offset_m"]].to_csv(tables / "osm_snapshot_coordinate_changes.csv", index=False,
                                     encoding="utf-8-sig")
    pd.concat([base.category.value_counts().rename("geo2day"), checked.category.value_counts().rename("geofabrik")],
              axis=1).fillna(0).astype(int).to_csv(tables / "osm_snapshot_categories.csv", encoding="utf-8-sig")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reuse-extraction", action="store_true")
    compare(parser.parse_args().reuse_extraction)
