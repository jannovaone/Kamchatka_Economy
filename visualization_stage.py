import json
from html import escape
from pathlib import Path
import folium
from folium.plugins import MarkerCluster
import pandas as pd
import branca.colormap as cm

ROOT=Path(__file__).resolve().parent
OUT=ROOT/"results/stages_8_10"


def build():
    boundaries=json.loads((ROOT/"data/osm/stage6_extract/boundaries.geojson").read_text(encoding="utf-8"))
    boundaries["features"]=[f for f in boundaries["features"] if f["properties"]["level"]=="6"]
    muni=pd.read_csv(ROOT/"results/integrated/municipalities.csv",dtype={"municipality_osm_id":str,"oktmo":str}).set_index("municipality_osm_id")
    objects=pd.read_csv(ROOT/"results/integrated/economic_objects.csv")
    settlement=pd.read_csv(ROOT/"results/integrated/settlements.csv")
    vacancies=pd.read_csv(ROOT/"results/integrated/vacancies.csv",dtype={"id":str})
    map_=folium.Map(location=[55.5,160],zoom_start=5,control_scale=True)
    colors=cm.LinearColormap(["#fff4c2","#e99d5d","#842b39"],vmin=0,vmax=float(muni.retail_osm_per_1000.max()),caption="Объекты торговли OSM на 1 000 жителей, население 2025")
    for feature in boundaries["features"]:
        props=feature["properties"]
        identity=str(props["osm_id"])
        if identity not in muni.index:
            props.update(retail_rate=None,ads="нет данных",population="нет данных",oktmo="нет данных")
            continue
        row=muni.loc[identity]
        props.update(retail_rate=float(row.retail_osm_per_1000),ads=int(row.trud_located_ads),
                     population=int(row.population),oktmo=str(row.oktmo))
    folium.GeoJson(boundaries,name="Торговля на 1 000 жителей",show=False,
                   style_function=lambda f:{"fillColor":colors(f["properties"]["retail_rate"]) if f["properties"]["retail_rate"] is not None else "#aaaaaa",
                                            "color":"#555","weight":1,"fillOpacity":0.55},
                   tooltip=folium.GeoJsonTooltip(fields=["name","oktmo","population","retail_rate","ads"],
                     aliases=["Территория","ОКТМО","Население 2025, округлено","Торговля на 1 000","Объявления"])).add_to(map_)
    colors.add_to(map_)
    folium.GeoJson(boundaries,name="Муниципальные границы",
                   style_function=lambda f:{"color":"#36586b","weight":1,"fillOpacity":0},
                   tooltip=folium.GeoJsonTooltip(fields=["name"])).add_to(map_)
    definitions=[
       ("Населённые пункты",settlement),
       ("Банки",objects[objects.subcategory.eq("bank")]),
       ("Банкоматы",objects[objects.subcategory.eq("atm")]),
       ("Магазины",objects[objects.category.eq("retail")]),
       ("Производственные объекты",objects[objects.category.eq("industry")]),
       ("Общественное питание",objects[objects.category.eq("food")]),
       ("Бытовые услуги",objects[objects.category.eq("services")]),
       ("Медицина",objects[objects.category.eq("health")]),
       ("Туризм",objects[objects.category.eq("tourism")]),
    ]
    for label,records in definitions:
        group=folium.FeatureGroup(name=label,show=False).add_to(map_)
        cluster=MarkerCluster().add_to(group)
        for obj in records.itertuples():
            title=escape(str(obj.name)) if pd.notna(obj.name) else escape(str(obj.subcategory))
            address=escape(str(obj.address)) if pd.notna(obj.address) else "адрес не указан"
            folium.Marker([obj.latitude,obj.longitude],tooltip=title,
                          popup=f"{title}<br>{address}<br>{escape(str(obj.subcategory))}<br><a href='{obj.url}' target='_blank'>Объект OSM</a>").add_to(cluster)
    fish=pd.read_csv(ROOT/"data/osm/processed/fish_candidates.csv")
    group=folium.FeatureGroup(name="Рыбные площадки — кандидаты",show=False).add_to(map_)
    for obj in fish.itertuples():
        folium.Marker([obj.latitude,obj.longitude],tooltip=escape(str(obj.name)),popup="Кандидат по названию").add_to(group)
    group=folium.FeatureGroup(name="Вакансии, место требует проверки",show=False).add_to(map_)
    cluster=MarkerCluster().add_to(group)
    for row in vacancies[vacancies.municipality_osm_id.notna()].itertuples():
        title=escape(str(row.title))
        employer=escape(str(row.employer)) if pd.notna(row.employer) else "Работодатель не указан"
        folium.Marker([row.lat,row.lon],tooltip=title,popup=f"{title}<br>{employer}").add_to(cluster)
    folium.LayerControl(collapsed=True).add_to(map_)
    map_.save(OUT/"economic_map.html")


if __name__=="__main__":
    build()
