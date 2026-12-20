import json
from contextlib import closing
from pathlib import Path
import sqlite3

import pandas as pd

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results/integrated"
SOURCES = {
    "osm": "OpenStreetMap; Geofabrik 2026-12-07T21:21:35Z",
    "labor": "Работа России и SuperJob, 2026-12-07",
    "fns": "ФНС, реестр МСП, запрос 2026-12-09",
    "fsa": "Росаккредитация, 2026-12-09",
    "rosstat": "Регионы России 2025, таблицы и страницы в записях",
    "population": "Мой Город, округлённые оценки 2025 года",
}


def read(path, **kwargs):
    return pd.read_csv(ROOT / path, **kwargs)


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    objects = read("results/stage6/objects_validated.csv", dtype={"osm_id": str, "municipality_osm_id": str})
    spatial = read("results/stage6/vacancies_validated.csv", dtype={"id": str, "municipality_osm_id": str})
    vacancies = read("labor_preprocessing/processed/vacancies_combined.csv", dtype={"id": str, "inn": str})
    vacancies = vacancies.merge(spatial[["source", "id", "coordinate_pip_status", "municipality_osm_id"]],
                                on=["source", "id"], validate="one_to_one")
    vacancies["inn"] = vacancies.inn.where(vacancies.inn.str.fullmatch(r"[0-9]{10}|[0-9]{12}", na=False))
    organizations = vacancies.loc[vacancies.inn.notna(), ["inn", "employer"]].drop_duplicates()
    fns = read("results/stage7/fns_employer_registry_status.csv", dtype={"inn": str, "ogrn": str})
    orgs = organizations.groupby("inn").agg(names=("employer", lambda x: " | ".join(sorted(set(x.dropna()))))).reset_index()
    orgs = orgs.merge(fns, on="inn", how="left", validate="one_to_one")
    banks = read("results/stage7/cbr_bank_network.csv", dtype={"inn": str, "ogrn": str, "cbr_registration": str})
    fsa = read("results/stage7/fsa_accommodation_registry.csv", dtype={"owner_inn": str})
    for extra in (banks.inn, fsa.owner_inn):
        missing = extra[extra.str.fullmatch(r"[0-9]{10}|[0-9]{12}", na=False) & ~extra.isin(orgs.inn)].drop_duplicates()
        orgs = pd.concat([orgs, pd.DataFrame({"inn": missing})], ignore_index=True)
    orgs = orgs.drop_duplicates("inn")
    muni = read("results/tables/municipal_economy.csv", dtype={"municipality_osm_id": str, "oktmo": str})
    stats = read("rosstat_pdf/results/indicators_long.csv", dtype={"table": str})
    categories = objects[["category", "subcategory", "classification"]].drop_duplicates()
    settlements = objects.loc[objects.category.eq("settlement")].copy()
    physical = objects.loc[~objects.category.eq("settlement")].copy()
    fns_links = vacancies.loc[vacancies.inn.notna(), ["source", "id", "inn"]].copy()
    fns_links["method"] = "exact_inn_reported_employer"
    fns_links["confidence"] = "identifier_match"
    candidates = read("results/tables/vacancy_osm_candidates.csv", dtype={"id": str, "osm_id": str, "inn": str})
    candidates["confidence"] = "candidate_requires_review"
    bank_links = read("results/stage7/cbr_osm_brand_candidates.csv", dtype={"osm_id": str, "cbr_registration": str})
    accommodation_links = read("results/stage7/fsa_osm_accommodation_candidates.csv", dtype={"osm_id": str})
    fsa["owner_inn"] = fsa.owner_inn.where(fsa.owner_inn.str.fullmatch(r"[0-9]{10}|[0-9]{12}", na=False))
    entities = {
        "regions": pd.DataFrame([{"region_code": "41", "name": "Камчатский край"}]),
        "municipalities": muni, "settlements": settlements, "economic_objects": physical,
        "organizations": orgs, "vacancies": vacancies, "categories": categories,
        "indicators": stats, "sources": pd.DataFrame([{"source_id": key, "description": value} for key, value in SOURCES.items()]),
        "vacancy_organization_links": fns_links, "vacancy_object_candidates": candidates,
        "bank_object_candidates": bank_links, "accommodation_registry": fsa,
        "accommodation_object_candidates": accommodation_links, "credit_organizations": banks,
    }
    for name, table in entities.items():
        table.to_csv(OUT / f"{name}.csv", index=False, encoding="utf-8-sig")
    db_path = OUT / "economy.sqlite"
    tmp = OUT / "economy.sqlite.tmp"
    with closing(sqlite3.connect(tmp)) as connection, connection:
        connection.execute("PRAGMA foreign_keys=ON")
        for name, table in entities.items():
            table.to_sql(name, connection, if_exists="replace", index=False)
        connection.execute("CREATE UNIQUE INDEX vacancy_key ON vacancies(source,id)")
        connection.execute("CREATE UNIQUE INDEX org_key ON organizations(inn)")
        connection.execute("CREATE UNIQUE INDEX object_key ON economic_objects(osm_type,osm_id)")
        connection.execute("CREATE UNIQUE INDEX settlement_key ON settlements(osm_type,osm_id)")
        connection.execute("CREATE UNIQUE INDEX municipality_key ON municipalities(municipality_osm_id)")
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    tmp.replace(db_path)
    (OUT / "manifest.json").write_text(json.dumps({k: len(v) for k,v in entities.items()}, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    build()
