import argparse
from itertools import combinations
import json
import logging
from pathlib import Path

import pandas as pd
from shapely import Point
from shapely.geometry import shape
from shapely.strtree import STRtree

from main import ROOT, collect, write_json
from municipal_analysis import GEOD, normalized
from osm_snapshot_check import validate_extract

EXTRACT = ROOT / "data/osm/stage6_extract"
OUTPUT = ROOT / "results/stage6"
KEY = ["osm_type", "osm_id"]


def load_geojson(name, key):
    collection = json.loads((EXTRACT / name).read_text(encoding="utf-8"))
    geometries = {}
    for feature in collection["features"]:
        properties = feature["properties"]
        identity = key(properties)
        if identity in geometries:
            raise ValueError(f"{name}: повтор ключа {identity}")
        geometries[identity] = shape(feature["geometry"])
    return geometries


def candidates(objects, geom):
    result = []
    eligible = objects.loc[~objects.category.isin(["settlement", "industrial_land"])]
    for _, group in eligible.groupby(["category", "subcategory"]):
        names = {identity: {field: normalized(row[field]) for field in ("name", "brand", "address")}
                 for identity, row in group.iterrows()}
        for left, right in combinations(group.itertuples(), 2):
            a, b = names[left.Index], names[right.Index]
            shared = [field for field in a if a[field] and a[field] == b[field]]
            if not shared:
                continue
            distance = GEOD.inv(left.longitude, left.latitude, right.longitude, right.latitude)[2]
            intersects = geom[left.Index].intersects(geom[right.Index])
            if distance > 50 and not intersects:
                continue
            if a["name"] and b["name"] and a["name"] != b["name"]:
                decision = "retained_different_names"
            elif left.subcategory == "atm":
                decision = "retained_atms_may_be_distinct"
            elif intersects and "name" in shared:
                decision = "review_geometry_and_name"
            else:
                decision = "review_name_brand_or_address"
            result.append((*left.Index, *right.Index, left.category, left.subcategory,
                           left.name, right.name, round(distance, 2), intersects, "|".join(shared), decision))
    columns = ["left_type", "left_id", "right_type", "right_id", "category", "subcategory",
               "left_name", "right_name", "distance_m", "geometry_intersects", "evidence", "decision"]
    return pd.DataFrame(result, columns=columns)


def audit_stage():
    source = json.loads((EXTRACT / "audit.json").read_text(encoding="utf-8"))
    region = load_geojson("region.geojson", lambda p: p["osm_id"])[151233]
    boundary = load_geojson("boundaries.geojson", lambda p: p["osm_id"])
    geom = load_geojson("object_geometries.geojson", lambda p: (p["osm_type"], str(p["osm_id"])))
    reference = pd.read_csv(ROOT / "data/official/municipality_reference.csv", dtype={"oktmo": str})
    ids = reference.municipality_osm_id.tolist()
    tree = STRtree([boundary[identifier] for identifier in ids])

    def locate(lon, lat):
        if pd.isna(lon) or pd.isna(lat) or not (-180 <= lon <= 180 and -90 <= lat <= 90):
            return "invalid_coordinates", ""
        point = Point(lon, lat)
        if not region.covers(point):
            return "outside_region", ""
        matches = sorted(ids[i] for i in tree.query(point, predicate="covered_by"))
        if len(matches) == 1:
            return "unique", str(matches[0])
        return ("ambiguous" if matches else "unassigned"), "|".join(map(str, matches))

    OUTPUT.mkdir(parents=True, exist_ok=True)
    objects = pd.read_csv(EXTRACT / "objects.csv", dtype={"osm_id": str, "municipality_osm_id": str}).set_index(
        KEY, verify_integrity=True
    )
    if set(objects.index) != set(geom):
        raise ValueError("Ключи таблицы и геометрий не совпали")
    objects[["municipality_status", "municipality_candidates"]] = [
        locate(lon, lat) for lon, lat in zip(objects.longitude, objects.latitude)
    ]
    objects["geometry_valid"] = [geom[key].is_valid and not geom[key].is_empty for key in objects.index]
    objects["geometry_covers_point"] = [
        geom[key].distance(Point(lon, lat)) < 1e-10
        for key, lon, lat in zip(objects.index, objects.longitude, objects.latitude)
    ]
    objects["inside_region"] = ~objects.municipality_status.isin(["invalid_coordinates", "outside_region"])
    if not objects.geometry_valid.all() or not objects.geometry_covers_point.all() or not objects.inside_region.all():
        raise ValueError("Недопустимая геометрия, координаты или принадлежность краю")
    if not region.is_valid or any(not g.is_valid or g.is_empty for g in boundary.values()):
        raise ValueError("Недопустимая административная геометрия")
    if not objects.loc[objects.municipality_status.eq("unique"), "municipality_candidates"].eq(
        objects.loc[objects.municipality_status.eq("unique"), "municipality_osm_id"]
    ).all():
        raise ValueError("Муниципальная привязка отличается от контрольного извлечения")
    objects["snapshot_utc"] = source["snapshot_utc"]
    objects.to_csv(OUTPUT / "objects_validated.csv", encoding="utf-8-sig")
    quality = objects.assign(named=objects["name"].notna(), address_present=objects.address.notna(),
                            assigned=objects.municipality_status.eq("unique"))
    groups = quality.groupby("category", dropna=False).agg(
        objects=("category", "size"), named=("named", "sum"),
        with_address=("address_present", "sum"), assigned=("assigned", "sum")
    )
    for numerator in ("named", "with_address", "assigned"):
        groups[numerator + "_share"] = groups[numerator] / groups.objects
    groups["source"] = "OpenStreetMap / Geofabrik"
    groups.to_csv(OUTPUT / "category_quality.csv", encoding="utf-8-sig")
    duplicates = candidates(objects, geom)
    duplicates.to_csv(OUTPUT / "duplicate_review.csv", index=False, encoding="utf-8-sig")

    vacancies = pd.read_csv(ROOT / "labor_preprocessing/processed/vacancies_combined.csv", dtype={"id": str})
    if vacancies.duplicated(["source", "id"]).any():
        raise ValueError("Повтор ключа вакансии")
    vacancies[["coordinate_pip_status", "municipality_candidates"]] = [
        locate(lon, lat) for lon, lat in zip(vacancies.lon, vacancies.lat)
    ]
    eligible = vacancies.coordinate_pip_status.eq("unique") & vacancies.location_status.eq("local_coordinate_unverified")
    vacancies["municipality_osm_id"] = vacancies.municipality_candidates.where(eligible)
    vacancies["employer_place_status"] = vacancies.location_status
    columns = ["source", "id", "title", "lat", "lon", "employer_place_status",
               "coordinate_pip_status", "municipality_candidates", "municipality_osm_id"]
    vacancies[columns].to_csv(OUTPUT / "vacancies_validated.csv", index=False, encoding="utf-8-sig")
    write_json(OUTPUT / "quality_summary.json", {
        "input": source["input"], "snapshot_utc": source["snapshot_utc"], "objects": len(objects),
        "duplicate_export_keys": 0, "valid_object_geometries": int(objects.geometry_valid.sum()),
        "representative_points_inside_region": int(objects.inside_region.sum()),
        "valid_boundary_geometries_excluding_region": len(boundary), "municipalities_used": len(ids),
        "source_geometry_errors": source["events"].get("area_geometry_error", 0),
        "objects_without_category": int(objects.category.isna().sum()),
        "objects_named": int(quality.named.sum()), "objects_with_address": int(quality.address_present.sum()),
        "objects_municipality_status": objects.municipality_status.value_counts().to_dict(),
        "objects_without_unique_municipality_share": float((~quality.assigned).mean()),
        "vacancies_by_source_coordinate_status": vacancies.groupby(["source", "coordinate_pip_status"]).size()
        .unstack(fill_value=0).to_dict(orient="index"),
        "vacancies_with_unique_assignment_after_worksite_filter": int(eligible.sum()),
        "duplicate_candidate_decisions": duplicates.decision.value_counts().to_dict(),
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--extract", action="store_true", help="Повторно извлечь геометрию из проверенного PBF")
    args = parser.parse_args()
    if args.extract:
        logging.basicConfig(level=logging.INFO)
        pbf, _ = validate_extract()
        config = json.loads((ROOT / "region_kamchatka.json").read_text(encoding="utf-8-sig"))
        collect(config, pbf, output=EXTRACT, export_geometry=True)
    audit_stage()
