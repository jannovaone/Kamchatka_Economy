import json
from pathlib import Path
import re

import numpy as np
import pandas as pd
from pyproj import CRS, Geod, Transformer
from shapely import points
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parent
GEOD = Geod(ellps="WGS84")
PROJECT = Transformer.from_crs(4326, CRS.from_proj4(
    "+proj=aeqd +lat_0=57 +lon_0=163 +datum=WGS84 +units=m"
), always_xy=True)


def normalized(value):
    return re.sub(r"[^\w]+", " ", str(value).casefold().replace("ё", "е")).strip() if pd.notna(value) else ""


def exact_distances(lon, lat, data):
    return GEOD.inv(np.full(len(data), lon), np.full(len(data), lat),
                    data.longitude.to_numpy(), data.latitude.to_numpy())[2]


def quality_and_duplicates(objects, tables):
    checks = objects.assign(named=objects["name"].notna(), address_present=objects.address.notna(),
                            assigned=objects.municipality_matches.eq(1))
    quality = checks.groupby("category").agg(objects=("osm_id", "size"), named=("named", "sum"),
                                            with_address=("address_present", "sum"), assigned=("assigned", "sum"))
    quality.to_csv(tables / "osm_quality.csv", encoding="utf-8-sig")
    records = objects[~objects.category.isin(["settlement", "industrial_land"])].reset_index(drop=True)
    geometry = points(*PROJECT.transform(records.longitude.to_numpy(), records.latitude.to_numpy()))
    left, right = STRtree(geometry).query(geometry, predicate="dwithin", distance=53)
    rows = []
    columns = ["left_type", "left_id", "right_type", "right_id", "category", "distance_m", "evidence", "status"]
    for i, j in zip(left[left < right], right[left < right]):
        a, b = records.iloc[i], records.iloc[j]
        if a.subcategory != b.subcategory:
            continue
        evidence = [field for field in ("name", "brand", "address") if normalized(a[field])
                    and normalized(a[field]) == normalized(b[field])]
        distance = GEOD.inv(a.longitude, a.latitude, b.longitude, b.latitude)[2]
        if evidence and distance <= 50:
            rows.append([a.osm_type, a.osm_id, b.osm_type, b.osm_id, a.category, round(distance, 1),
                         "+".join(evidence), "review"])
    pd.DataFrame(rows, columns=columns).to_csv(tables / "osm_duplicate_candidates.csv",
                                               index=False, encoding="utf-8-sig")


def match_employers(vacancies, objects, tables):
    names = {}
    for idx, item in objects.iterrows():
        if item.category in {"settlement", "industrial_land"}:
            continue
        for field in ("name", "operator", "brand"):
            key = normalized(item[field])
            if len(key) >= 5:
                names.setdefault(key, {}).setdefault(idx, []).append(field)
    rows = []
    columns = ["source", "id", "employer", "inn", "osm_type", "osm_id", "osm_category",
               "distance_m", "evidence", "confidence", "status"]
    for v in vacancies.itertuples():
        employer = normalized(v.employer)
        core = re.sub(r"^(ооо|ао|пао|ип|гбуз кк|мбу|мбоу|мку) ", "", employer)
        indices = names.get(employer, {}) | names.get(core, {})
        if not indices:
            continue
        candidates = objects.loc[list(indices)]
        candidates = candidates[candidates.municipality_osm_id.eq(v.municipality_osm_id)]
        if candidates.empty:
            continue
        for obj, distance in zip(candidates.itertuples(), exact_distances(v.lon, v.lat, candidates)):
            if distance <= 250:
                evidence = "normalized_employer:" + "+".join(indices[obj.Index])
                rows.append([v.source, v.id, v.employer, v.inn, obj.osm_type, obj.osm_id, obj.category,
                             round(distance, 1), evidence, "candidate", "review_identity_and_site"])
    pd.DataFrame(rows, columns=columns).to_csv(tables / "vacancy_osm_candidates.csv", index=False,
                                               encoding="utf-8-sig")


def access(objects, tables):
    locations = objects[objects.category.eq("settlement")]
    rows = []
    for services in (["bank", "atm"], ["hospital", "clinic", "doctors"], ["supermarket", "convenience", "grocery"]):
        candidates = objects[objects.subcategory.isin(services)]
        if candidates.empty:
            continue
        for site in locations.itertuples():
            distances = exact_distances(site.longitude, site.latitude, candidates)
            nearest = distances.argmin()
            obj = candidates.iloc[nearest]
            rows.append((site.osm_type, site.osm_id, site.name, site.municipality_osm_id, "|".join(services),
                         obj.osm_type, obj.osm_id, round(distances[nearest] / 1000, 3)))
    pd.DataFrame(rows, columns=["settlement_type", "settlement_id", "settlement", "municipality_osm_id",
                                "service_tags", "nearest_type", "nearest_id", "geodesic_km"]).to_csv(
        tables / "settlement_access.csv", index=False, encoding="utf-8-sig"
    )


def analyze_municipal(processed, tables):
    tables.mkdir(parents=True, exist_ok=True)
    objects = pd.read_csv(processed / "objects.csv", dtype={"municipality_osm_id": str, "osm_id": str})
    spatial = pd.read_csv(processed / "vacancies_spatial.csv", dtype=str)
    vacancies = pd.read_csv(ROOT / "labor_preprocessing/processed/vacancies_combined.csv", dtype={"id": str, "inn": str})
    vacancies = vacancies.merge(spatial[["source", "id", "spatial_status", "municipality_osm_id"]],
                                on=["source", "id"], validate="one_to_one")
    located = vacancies[vacancies.spatial_status.eq("inside_unique")]
    quality_and_duplicates(objects, tables)
    match_employers(located, objects, tables)
    access(objects, tables)
    audit = json.loads((processed / "audit.json").read_text(encoding="utf-8"))
    boundaries = json.loads((processed / "boundaries.geojson").read_text(encoding="utf-8"))
    municipal = pd.DataFrame([
        {"municipality_osm_id": str(f["properties"]["osm_id"]), "municipality_osm": f["properties"]["name"]}
        for f in boundaries["features"] if f["properties"]["level"] == "6"
    ]).set_index("municipality_osm_id")
    reference = ROOT / "data/official/municipality_reference.csv"
    if reference.is_file():
        municipal = municipal.join(pd.read_csv(reference, dtype={"municipality_osm_id": str, "oktmo": str})
                                   .set_index("municipality_osm_id"), validate="one_to_one")
    for group in ("retail", "services", "industry", "tourism", "health", "education"):
        municipal[group + "_osm"] = objects.loc[objects.category.eq(group)].groupby("municipality_osm_id").size()
    for group in ("bank", "atm"):
        municipal[group + "_osm"] = objects.loc[objects.subcategory.eq(group)].groupby("municipality_osm_id").size()
    osm_counts = municipal.filter(regex="_osm$").select_dtypes("number").columns
    municipal[osm_counts] = municipal[osm_counts].fillna(0).astype(int)
    # A single platform avoids counting possible cross-platform duplicates.
    trud = located[located.source.eq("trud") & located.military_title_flag.eq(False)]
    labor = trud.groupby("municipality_osm_id")
    municipal["trud_located_ads"] = labor.size().reindex(municipal.index, fill_value=0)
    municipal["trud_reported_places"] = labor.work_places.sum(min_count=1)
    municipal["trud_ads_with_places"] = labor.work_places.count()
    wages = trud.loc[trud.currency.eq("RUB") & trud.salary_min.gt(0) & trud.salary_inverted.eq(False)]
    municipal["trud_median_salary_min_rub"] = wages.groupby("municipality_osm_id").salary_min.median()
    municipal["trud_salary_sample"] = wages.groupby("municipality_osm_id").size()
    if "population" in municipal:
        for column in osm_counts:
            municipal[column + "_per_1000"] = municipal[column] * 1000 / municipal.population.where(municipal.population.gt(0))
    municipal["osm_snapshot_utc"] = audit.get("snapshot_utc")
    municipal["osm_input"] = audit["input"]
    municipal["vacancy_collection_date"] = "2026-12-07"
    municipal.to_csv(tables / "municipal_economy.csv", encoding="utf-8-sig")


if __name__ == "__main__":
    analyze_municipal(ROOT / "data/osm/processed", ROOT / "results/tables")

