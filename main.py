import argparse
from collections import Counter
import csv
from hashlib import file_digest
from html import escape
import json
import logging
from pathlib import Path

import folium
from folium.plugins import MarkerCluster
import osmium
from shapely import make_valid, wkb
from shapely.geometry import Point, mapping
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "data/osm/processed"
FACTORY = osmium.geom.WKBFactory()
PLACES = {"city", "town", "village", "hamlet", "isolated_dwelling"}
LABELS = {
    "finance": "Финансовая инфраструктура", "retail": "Торговля", "food": "Общественное питание",
    "health": "Здравоохранение", "education": "Образование", "services": "Бытовые услуги",
    "tourism": "Туризм", "transport": "Транспорт", "industry": "Промышленность",
    "fish": "Рыбное хозяйство", "logistics": "Логистика", "energy": "Энергетика",
    "industrial_land": "Промышленные территории", "settlement": "Населённые пункты",
}


def classify(tags, rules):
    if tags.get("place") in PLACES:
        return "settlement", tags["place"], "tag:place"
    for key, values in rules.items():
        value = tags.get(key)
        if value in values:
            if key == "man_made" and value == "works" and tags.get("product") in {"fish", "seafood"}:
                return "fish", "fish_processing", "tag:man_made+product"
            return values[value], value, f"tag:{key}"
    return None


def boundary_properties(area):
    tags = dict(area.tags)
    return {
        "osm_id": area.orig_id(),
        "name": tags.get("name:ru", tags.get("name", "")),
        "level": tags.get("admin_level", ""),
        "oktmo": tags.get("ref:OKTMO", tags.get("ref:oktmo", "")),
        "tags": tags,
    }


def polygon(area):
    shape = wkb.loads(FACTORY.create_multipolygon(area), hex=True)
    return shape if shape.is_valid else make_valid(shape)


class Boundaries(osmium.SimpleHandler):
    def __init__(self, config, audit):
        super().__init__()
        self.config = config
        self.audit = audit
        self.region = None
        self.items = []

    def area(self, area):
        if area.from_way() or area.tags.get("boundary") != "administrative":
            return
        if area.orig_id() != self.config["osm_relation"] and area.tags.get("admin_level") not in {"5", "6", "7", "8", "9", "10"}:
            return
        properties = boundary_properties(area)
        is_region = properties["osm_id"] == self.config["osm_relation"]
        if is_region and (properties["level"] != "4" or properties["tags"].get("ISO3166-2") != self.config["iso"]):
            raise ValueError(f"Неожиданные теги границы региона: {properties}")
        try:
            geometry = polygon(area)
        except RuntimeError as error:
            self.audit["boundary_geometry_error"] += 1
            logging.warning("Граница %s: %s", properties["osm_id"], error)
            return
        if geometry.geom_type not in {"Polygon", "MultiPolygon"} or geometry.is_empty:
            self.audit["boundary_non_polygon"] += 1
            return
        record = (geometry, properties)
        if is_region:
            self.region = record
        else:
            self.items.append(record)


class Features(osmium.SimpleHandler):
    def __init__(self, region, districts, config, audit, export_geometry=False):
        super().__init__()
        self.region = region
        self.districts = districts
        self.tree = STRtree([geometry for geometry, _ in districts])
        self.rules = config["rules"]
        self.audit = audit
        self.rows = {}
        self.geometries = {} if export_geometry else None

    def add(self, kind, identifier, tags, geometry, method, label):
        if method == "line_midpoint":
            point = geometry.interpolate(0.5, normalized=True)
        else:
            point = geometry if geometry.geom_type == "Point" else geometry.representative_point()
        if point.is_empty or not self.region.covers(point):
            self.audit["outside_or_empty"] += 1
            return
        category, subtype, rule = label
        matches = self.tree.query(point, predicate="covered_by")
        district = self.districts[matches[0]][1] if len(matches) == 1 else {}
        self.audit["municipality_" + ("unique" if district else "ambiguous" if len(matches) else "missing")] += 1
        self.rows[(kind, identifier)] = {
            "osm_type": kind, "osm_id": identifier, "category": category, "subcategory": subtype,
            "classification": rule, "name": tags.get("name", ""), "brand": tags.get("brand", ""),
            "operator": tags.get("operator", ""), "latitude": point.y, "longitude": point.x,
            "geometry_type": geometry.geom_type, "coordinate_method": method,
            "locality": tags.get("addr:city", tags.get("addr:place", "")),
            "address": " ".join(tags[key] for key in ("addr:street", "addr:housenumber") if key in tags),
            "municipality": district.get("name", ""), "municipality_osm_id": district.get("osm_id", ""),
            "oktmo": district.get("oktmo", ""), "municipality_matches": len(matches),
            "url": f"https://www.openstreetmap.org/{kind}/{identifier}",
            "tags": json.dumps(tags, ensure_ascii=False, sort_keys=True),
        }
        if self.geometries is not None:
            self.geometries[kind, identifier] = geometry

    def node(self, node):
        self.audit["nodes_seen"] += 1
        tags = dict(node.tags) if node.tags else {}
        label = classify(tags, self.rules) if tags else None
        if label and node.location.valid():
            self.add("node", node.id, tags, Point(node.location.lon, node.location.lat), "node", label)

    def way(self, way):
        self.audit["ways_seen"] += 1
        if not way.tags:
            return
        tags = dict(way.tags)
        label = classify(tags, self.rules)
        if not label:
            return
        try:
            geometry = wkb.loads(FACTORY.create_linestring(way), hex=True)
            self.add("way", way.id, tags, geometry, "line_midpoint", label)
        except RuntimeError:
            self.audit["way_geometry_error"] += 1

    def area(self, area):
        self.audit["areas_seen"] += 1
        tags = dict(area.tags)
        label = classify(tags, self.rules)
        if not label or tags.get("area") == "no" or (area.from_way() and label[1] in {"pier", "quay"}):
            return
        kind = "way" if area.from_way() else "relation"
        try:
            geometry = polygon(area)
            self.rows.pop((kind, area.orig_id()), None)
            if self.geometries is not None:
                self.geometries.pop((kind, area.orig_id()), None)
            self.add(kind, area.orig_id(), tags, geometry, "point_on_surface", label)
        except RuntimeError:
            self.audit["area_geometry_error"] += 1


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def feature_collection(items):
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": mapping(geometry), "properties": properties}
        for geometry, properties in items
    ]}


def collect(config, path, *, output=None, export_geometry=False):
    output = RESULTS if output is None else output
    audit = Counter()
    boundaries = Boundaries(config, audit)
    logging.info("Сбор административных границ: %s", path)
    boundaries.apply_file(str(path), locations=True, idx="sparse_file_array")
    if boundaries.region is None:
        fallback = path.parent / f"region-{config['osm_relation']}.osm"
        if not fallback.is_file():
            raise ValueError(f"В PBF не собрана граница. Требуется {fallback}")
        logging.info("Сбор границы из отдельного снимка: %s", fallback)
        boundaries.apply_file(str(fallback), locations=True, idx="sparse_file_array")
        if boundaries.region is None:
            raise ValueError(f"Не собрана граница из {fallback}")
        audit["region_from_api"] = 1
    region, properties = boundaries.region
    if region.bounds[2] - region.bounds[0] >= 180:
        raise ValueError("Нужна обработка полигона в системе долгот с переносом меридиана")
    local = [(geometry, props) for geometry, props in boundaries.items
             if region.covers(geometry.representative_point())]
    districts = [(geometry, props) for geometry, props in local if props["level"] == "6"]
    logging.info("Найдено границ нижнего уровня: %s, уровень 6: %s", len(local), len(districts))
    features = Features(region, districts, config, audit, export_geometry)
    features.apply_file(str(path), locations=True, idx="sparse_file_array")
    rows = list(features.rows.values())
    if not rows:
        raise ValueError("Не найдено ни одного объекта в границах региона")
    output.mkdir(parents=True, exist_ok=True)
    with (output / "objects.csv").open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    write_json(output / "region.geojson", feature_collection([boundaries.region]))
    write_json(output / "boundaries.geojson", feature_collection(local))
    if features.geometries is not None:
        write_json(output / "object_geometries.geojson", feature_collection([
            (geometry, {"osm_type": kind, "osm_id": identifier})
            for (kind, identifier), geometry in features.geometries.items()
        ]))
    with path.open("rb") as file:
        digest = file_digest(file, "sha256").hexdigest()
    header = osmium.io.Reader(str(path))
    snapshot = header.header().get("osmosis_replication_timestamp")
    header.close()
    write_json(output / "audit.json", {
        "input": path.name, "source": config["source"] if path == ROOT / config["pbf"] else None,
        "sha256": digest, "snapshot_utc": snapshot or None, "region_bounds": region.bounds,
        "municipal_candidates": len(districts), "exported": len(rows),
        "categories": Counter(row["category"] for row in rows),
        "municipality_coverage": Counter("unique" if row["municipality_matches"] == 1 else
                                         "ambiguous" if row["municipality_matches"] else "missing" for row in rows),
        "events": audit,
    })


def maps():
    region = json.loads((RESULTS / "region.geojson").read_text(encoding="utf-8"))
    audit = json.loads((RESULTS / "audit.json").read_text(encoding="utf-8"))
    west, south, east, north = audit["region_bounds"]
    chart = folium.Map()
    chart.fit_bounds([[south, west], [north, east]])
    folium.GeoJson(region, name="Граница края", style_function=lambda _: {"fillOpacity": 0}).add_to(chart)
    boundaries = json.loads((RESULTS / "boundaries.geojson").read_text(encoding="utf-8"))
    boundaries["features"] = [feature for feature in boundaries["features"] if feature["properties"]["level"] == "6"]
    if boundaries["features"]:
        fields = ["name"]
        aliases = ["Муниципалитет"]
        municipal_table = ROOT / "results/tables/municipal_economy.csv"
        if municipal_table.is_file():
            with municipal_table.open(encoding="utf-8-sig", newline="") as file:
                metrics = {row["municipality_osm_id"]: row for row in csv.DictReader(file)}
            for feature in boundaries["features"]:
                props = feature["properties"]
                row = metrics.get(str(props["osm_id"]), {})
                rate = row.get("retail_osm_per_1000")
                props["retail_per_1000"] = f"{float(rate):.2f}" if rate else "Нет расчёта"
                props["vacancy_ads"] = row.get("trud_located_ads", "Нет расчёта")
            fields += ["retail_per_1000", "vacancy_ads"]
            aliases += ["Торговля OSM на 1 000 жителей, оценка", "Объявления «Работы России»"]
        folium.GeoJson(boundaries, name="Границы OSM уровня 6",
                       tooltip=folium.GeoJsonTooltip(fields=fields, aliases=aliases)).add_to(chart)
    layers = {}
    totals = Counter()
    with (RESULTS / "objects.csv").open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            category = row["subcategory"] if row["subcategory"] in {"bank", "atm"} else row["category"]
            if category not in layers:
                name = {"bank": "Банки", "atm": "Банкоматы"}.get(category, LABELS.get(category, category))
                group = folium.FeatureGroup(name=name, show=category == "settlement").add_to(chart)
                layers[category] = MarkerCluster().add_to(group)
            name = escape(row["name"] or row["subcategory"])
            folium.Marker([float(row["latitude"]), float(row["longitude"])], tooltip=name,
                          popup=f"{name}<br><a href='{row['url']}'>OpenStreetMap</a>").add_to(layers[category])
            totals[(row["municipality_osm_id"], row["municipality"], row["category"])] += 1
    for filename, title, lat, lon, label in [
        ("fish_candidates.csv", "Рыбное хозяйство — кандидаты", "latitude", "longitude", "name"),
        ("vacancies_spatial.csv", "Вакансии — координаты требуют проверки", "lat", "lon", "title"),
    ]:
        path = RESULTS / filename
        if not path.exists():
            continue
        group = folium.FeatureGroup(name=title, show=False).add_to(chart)
        cluster = MarkerCluster().add_to(group)
        with path.open(encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                if row.get("spatial_status", "inside_unique") == "inside_unique":
                    folium.Marker([float(row[lat]), float(row[lon])],
                                  tooltip=escape(row[label])).add_to(cluster)
    folium.LayerControl(collapsed=False).add_to(chart)
    destination = ROOT / "results/maps"
    destination.mkdir(parents=True, exist_ok=True)
    chart.save(destination / "kamchatka.html")
    with (RESULTS / "counts_by_municipality.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["municipality_osm_id", "municipality", "category", "osm_objects"])
        for dimensions, count in sorted(totals.items()):
            writer.writerow([*dimensions, count])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", default="kamchatka", choices=["kamchatka"])
    parser.add_argument("--stage", required=True, choices=["osm", "maps", "analysis", "economy", "stage6", "stage7", "stage8", "stage9", "stage10", "all"])
    parser.add_argument("--pbf", type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = json.loads((ROOT / f"region_{args.region}.json").read_text(encoding="utf-8-sig"))
    if args.stage == "osm" or (args.stage == "all" and (args.pbf or not (RESULTS / "objects.csv").is_file())):
        collect(config, args.pbf.resolve() if args.pbf else ROOT / config["pbf"])
    if args.stage == "all":
        from labor_analysis.analyze import build as build_labor
        from rosstat_pdf.extract_rosstat import run as extract_rosstat
        from osm_snapshot_check import compare
        extract_rosstat(ROOT / "Region_Pokaz_2025.pdf", ROOT / "rosstat_pdf/results")
        build_labor()
        compare(skip_extract=True)
    if args.stage in {"analysis", "all"}:
        from spatial_analysis import analyze
        analyze()
    if args.stage in {"economy", "all"}:
        from economic_analysis import analyze_economy
        from municipal_analysis import analyze_municipal
        analyze_economy()
        analyze_municipal(RESULTS, ROOT / "results/tables")
    if args.stage in {"maps", "all"}:
        maps()
    if args.stage in {"stage6", "all"}:
        from spatial_quality_stage import audit_stage
        audit_stage()
    if args.stage in {"stage7", "all"}:
        from official_sources_stage import build
        from fns_employer_stage import build as build_employers, read_vacancies
        build()
        vacancies = read_vacancies()
        inns = sorted(vacancies.loc[vacancies.inn.str.fullmatch(r"[0-9]{10}|[0-9]{12}", na=False), "inn"].unique())
        build_employers(vacancies, inns)
    if args.stage in {"stage8", "all"}:
        from integrate_data import build as build_integrated
        build_integrated()
    if args.stage in {"stage9", "all"}:
        from comprehensive_analysis import build as build_comprehensive
        build_comprehensive()
    if args.stage in {"stage10", "all"}:
        from visualization_stage import build as build_visualization
        build_visualization()


if __name__ == "__main__":
    main()


