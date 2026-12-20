import json
from pathlib import Path
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon as Patch
from matplotlib.collections import PatchCollection
import pandas as pd
from shapely.geometry import shape
p=Path.cwd()
bound=json.loads((p/"data/osm/stage6_extract/boundaries.geojson").read_text(encoding="utf-8"))
m=pd.read_csv(p/"results/integrated/municipalities.csv",dtype={"municipality_osm_id":str}).set_index("municipality_osm_id")
fig,ax=plt.subplots(figsize=(8,5.3))
patches=[];values=[]
for f in bound["features"]:
 if f["properties"]["level"]!="6": continue
 ident=str(f["properties"]["osm_id"])
 if ident not in m.index: continue
 geom=shape(f["geometry"])
 if geom.geom_type=="Polygon": geom=[geom]
 else: geom=geom.geoms
 for poly in geom:
  patches.append(Patch(list(poly.exterior.coords),closed=True))
  values.append(m.loc[ident,"retail_osm_per_1000"])
c=PatchCollection(patches,cmap="YlOrRd",edgecolor="#596a70",linewidth=.45)
c.set_array(__import__('numpy').array(values))
ax.add_collection(c);ax.autoscale_view();ax.set_aspect("equal",adjustable="box")
ax.set_xlabel("Долгота, ° в. д.");ax.set_ylabel("Широта, ° с. ш.")
fig.colorbar(c,ax=ax,label="Объекты торговли OSM на 1 000 жителей",shrink=.75)
fig.tight_layout()
fig.savefig(p/"results/защита/map.png",dpi=180)
