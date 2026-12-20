import json
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from shapely.geometry import shape
from shapely import points
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data/osm/processed"
OUT = ROOT / "results"


def analyze():
    objects = pd.read_csv(DATA / "objects.csv")
    infrastructure = objects[~objects.category.isin(["settlement", "industrial_land"])]
    south = infrastructure.municipality_osm_id.isin([1783597, 1783592, 1783591])
    counts = infrastructure.municipality.fillna("Без привязки").value_counts().sort_values()
    (OUT / "figures").mkdir(parents=True, exist_ok=True)
    fig, axis = plt.subplots(figsize=(11, 6))
    counts.plot.barh(ax=axis, color="#226571")
    axis.set(title="Объекты инфраструктуры OpenStreetMap по территориям", xlabel="Число объектов OSM", ylabel="")
    fig.tight_layout()
    fig.savefig(OUT / "figures/infrastructure_by_municipality.png", dpi=150)
    plt.close(fig)

    boundaries = json.loads((DATA / "boundaries.geojson").read_text(encoding="utf-8"))
    municipal = [feature for feature in boundaries["features"] if feature["properties"]["level"] == "6"]
    tree = STRtree([shape(feature["geometry"]) for feature in municipal])
    region = shape(json.loads((DATA / "region.geojson").read_text(encoding="utf-8"))["features"][0]["geometry"])
    vacancies = pd.read_csv(ROOT / "labor_preprocessing/processed/vacancies_combined.csv", dtype={"id": str})
    valid = vacancies.lat.between(-90, 90) & vacancies.lon.between(-180, 180)
    vacancies["spatial_status"] = "coordinate_missing_or_invalid"
    vacancies["municipality_osm_id"] = pd.Series(pd.NA, index=vacancies.index, dtype="Int64")
    for index, point in zip(vacancies.index[valid], points(vacancies.loc[valid, "lon"], vacancies.loc[valid, "lat"])):
        if not region.covers(point):
            status = "outside_polygon"
        elif vacancies.at[index, "location_status"] != "local_coordinate_unverified":
            status = "worksite_review"
        else:
            matches = tree.query(point, predicate="covered_by")
            status = "municipality_ambiguous" if len(matches) else "municipality_missing"
            if len(matches) == 1:
                status = "inside_unique"
                vacancies.at[index, "municipality_osm_id"] = municipal[matches[0]]["properties"]["osm_id"]
        vacancies.at[index, "spatial_status"] = status
    columns = ["source", "id", "title", "lat", "lon", "location_status", "spatial_status", "municipality_osm_id"]
    vacancies[columns].to_csv(DATA / "vacancies_spatial.csv", index=False, encoding="utf-8-sig")
    keywords = objects.name.fillna("").str.contains(r"рыбоводн|рыбзавод|рыбопереработ|рыболовецкий колхоз",
                                                   case=False, regex=True)
    disused = objects.name.fillna("").str.contains(r"разв\.|бывш|заброш", case=False, regex=True)
    candidates = objects.loc[keywords & ~disused & objects.category.eq("industrial_land")].copy()
    candidates["candidate_rule"] = "name+industrial_land"
    candidates.to_csv(DATA / "fish_candidates.csv", index=False, encoding="utf-8-sig")
    summary = {
        "infrastructure_features": len(infrastructure),
        "south_features": int(south.sum()),
        "south_share": float(south.mean()),
        "south_definition": "Петропавловск-Камчатский, Елизовский район, Вилючинск",
        "fish_candidates": len(candidates),
        "vacancy_spatial_status": vacancies.spatial_status.value_counts().to_dict(),
    }
    (OUT / "spatial_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    analyze()
