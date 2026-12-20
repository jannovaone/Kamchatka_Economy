"""Подготавливает обезличенные данные сайта из сохранённых результатов."""

import csv
import json
from pathlib import Path
from statistics import median

from pyproj import CRS, Transformer
from shapely import transform
from shapely.geometry import shape


SITE = Path(__file__).resolve().parent
ROOT = SITE.parent.parent
DIST = ROOT / "docs"
SOUTH = {"1783597", "1783592", "1783591"}


def rows(filename):
    with (ROOT / filename).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def read_json(filename):
    return json.loads((ROOT / filename).read_text(encoding="utf-8"))


def number(value):
    return float(value) if value else None


def municipal_geometries(ids):
    polygons = read_json("data/osm/stage6_extract/boundaries.geojson")["features"]
    projection = CRS.from_proj4(
        "+proj=lcc +lat_1=52 +lat_2=62 +lat_0=57 +lon_0=163 +datum=WGS84 +units=m"
    )
    projector = Transformer.from_crs("EPSG:4326", projection, always_xy=True)
    geometry = {}
    for feature in polygons:
        key = str(feature["properties"]["osm_id"])
        if key in ids and feature["properties"]["level"] == "6":
            polygon = transform(shape(feature["geometry"]), projector.transform, interleaved=False)
            geometry[key] = polygon.simplify(800, preserve_topology=True)
    if set(geometry) != ids or any(g.is_empty or not g.is_valid for g in geometry.values()):
        raise ValueError("Границы не совпали с таблицей муниципалитетов")

    left = min(g.bounds[0] for g in geometry.values())
    bottom = min(g.bounds[1] for g in geometry.values())
    right = max(g.bounds[2] for g in geometry.values())
    top = max(g.bounds[3] for g in geometry.values())
    scale = min(570 / (right - left), 540 / (top - bottom))
    dx = (640 - scale * (right - left)) / 2
    dy = (590 - scale * (top - bottom)) / 2

    def ring(coords):
        screen = [f"{dx+(x-left)*scale:.1f},{dy+(top-y)*scale:.1f}" for x, y in coords]
        return "M" + "L".join(screen) + "Z"

    paths = {}
    for key, polygon in geometry.items():
        parts = polygon.geoms if polygon.geom_type == "MultiPolygon" else [polygon]
        # Убираем лишь субпиксельные фрагменты с обзорной карты.
        paths[key] = "".join(
            ring(part.exterior.coords) + "".join(ring(hole.coords) for hole in part.interiors)
            for part in parts if part.area * scale * scale >= 0.06
        )
    if not all(paths.values()):
        raise ValueError("После упрощения исчез муниципалитет")
    return paths


def write_csv(name, header, entries):
    with (DIST / name).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(header)
        writer.writerows(entries)


def main():
    DIST.mkdir(exist_ok=True)
    municipalities = rows("results/integrated/municipalities.csv")
    geometry = municipal_geometries({r["municipality_osm_id"] for r in municipalities})
    areas = [
        {
            "id": r["municipality_osm_id"],
            "name": r["municipality_osm"],
            "population": number(r["population"]),
            "ads": number(r["trud_located_ads"]),
            "places": number(r["trud_reported_places"]),
            "retailRate": number(r["retail_osm_per_1000"]),
            "healthRate": number(r["health_osm_per_1000"]),
            "retail": number(r["retail_osm"]),
            "health": number(r["health_osm"]),
            "path": geometry[r["municipality_osm_id"]],
        }
        for r in municipalities
    ]
    regional = rows("results/stages_8_10/regional_indicators.csv")
    financial = rows("results/tables/financial_stocks_rosstat.csv")
    indicator_codes = {
        "population_end", "grp", "grp_volume_index", "unemployment_rate",
        "retail", "paid_services", "retail_volume_index", "services_volume_index",
        "fish_catch", "deposits_rub_total_start", "deposits_rub_household_start",
        "deposits_rub_corporate_start", "household_rub_debt_start", "corporate_rub_debt_start",
    }
    indicators = {
        (r["indicator"], int(r["year"])): {
            "code": r["indicator"], "year": int(r["year"]), "value": number(r["value"]),
            "unit": r["unit"], "table": r["table"], "page": int(r["pdf_page"]),
        }
        for r in regional + financial
        if r["indicator"] in indicator_codes and r["value_status"] == "observed"
    }
    categories = [
        {"name": r["category"], "ads": int(r["ads"]), "places": number(r["places"]),
         "salary": number(r["salary_min_median"])}
        for r in rows("labor_analysis/results/categories_screened.csv")
    ]
    sectors = [
        {"name": r["sector"], "gva": number(r["gva_pct"]), "employment": number(r["employment_pct"])}
        for r in rows("results/stages_8_10/three_sectors_2024.csv")
    ]
    access = rows("results/tables/settlement_access.csv")
    medians = [
        {"name": label, "km": median(float(r["geodesic_km"]) for r in access if r["service_tags"] == tag)}
        for label, tag in [
            ("Банк или банкомат", "bank|atm"),
            ("Медицинское учреждение", "hospital|clinic|doctors"),
            ("Продуктовый магазин", "supermarket|convenience|grocery"),
        ]
    ]
    objects = rows("results/integrated/economic_objects.csv")
    infrastructure = [r for r in objects if r["category"] != "industrial_land"]
    finance = read_json("results/stage7/source_summary.json")["cbr"]
    fns = read_json("results/stage7/source_summary.json")["fns"]
    quality = read_json("results/stage6/quality_summary.json")
    salary = {r[""]: float(r["salary_min"]) for r in rows("results/stages_8_10/salary_distribution.csv")}
    tourism = rows("results/stage7/kamchatstat_tourism.csv")[0]
    concentration = read_json("results/stages_8_10/labor_concentration.json")
    assert len(areas) == 14 and len(access) == 174 * 3
    assert sum(r["ads"] for r in areas) == concentration["ads_in_scope"] == sum(r["ads"] for r in categories)
    assert quality["objects"] == quality["objects_municipality_status"]["unique"] + quality["objects_municipality_status"]["unassigned"]
    data = {
        "areas": areas, "indicators": list(indicators.values()), "categories": categories, "sectors": sectors,
        "access": medians, "settlements": len(access) // 3,
        "labor": {"ads": concentration["ads_in_scope"], "places": int(sum(r["places"] for r in categories)),
                  "q1": salary["25%"], "median": salary["50%"], "q3": salary["75%"],
                  "employers": concentration["employers"], "cr10": concentration["cr10_pct"]},
        "south": {
            "ads": [int(sum(r["ads"] for r in areas if r["id"] in SOUTH)), concentration["ads_in_scope"]],
            "population": [int(sum(r["population"] for r in areas if r["id"] in SOUTH)), int(sum(r["population"] for r in areas))],
            "infrastructure": [sum(r["municipality_osm_id"] in SOUTH for r in infrastructure), len(infrastructure)],
        },
        "finance": {"organizations": finance["organizations_present"], "offices": finance["additional_offices"],
                    "branches": finance["branches"]},
        "fns": {"smes": fns["2026-11-10"]},
        "tourism": {"trips": float(tourism["value"]), "year": int(tourism["year"])},
        "quality": {"objects": quality["objects"], "assigned": quality["objects_municipality_status"]["unique"],
                    "unassigned": quality["objects_municipality_status"]["unassigned"]},
    }
    (DIST / "data.js").write_text(
        "window.KAMCHATKA = " + json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + ";\n",
        encoding="utf-8",
    )
    write_csv("municipalities.csv",
              ["Территория", "Население 2025, оценка", "Объявления 07.12.2026", "Заявленные места", "Торговля OSM на 1000 жителей", "Медицина OSM на 1000 жителей"],
              ([r["name"], int(r["population"]), int(r["ads"]), r["places"],
                f'{r["retailRate"]:.2f}'.replace(".", ","), f'{r["healthRate"]:.2f}'.replace(".", ",")] for r in areas))
    write_csv("regional-indicators.csv", ["Код", "Год", "Значение", "Единица", "Таблица Росстата", "Страница PDF"],
              ([r["code"], r["year"], str(r["value"]).replace(".", ","), r["unit"], r["table"], r["page"]] for r in indicators.values()))
    print(f"{len(areas)} территорий, {len(indicators)} статистических значений, {len(categories)} категорий вакансий")


if __name__ == "__main__":
    main()
