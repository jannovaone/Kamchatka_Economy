import json
from pathlib import Path
import matplotlib.pyplot as plt
import pandas as pd

ROOT=Path(__file__).resolve().parent
OUT=ROOT/"results/stages_8_10"
OUT.mkdir(parents=True,exist_ok=True)
FIG=OUT/"figures"
FIG.mkdir(exist_ok=True)


def build():
    stats=pd.read_csv(ROOT/"rosstat_pdf/results/indicators_long.csv",dtype={"table":str})
    gva=pd.read_csv(ROOT/"results/tables/gva_structure_cbr.csv")
    primary={"С/Х","ДОБЫЧА"}
    secondary={"ОБРАБ-КА","ОБЕСП. ЭЛ/ЭН","ВОДОСНАБЖ.","СТРОИТ-ВО"}
    gva["sector"]=gva.sector_header.map(lambda x:"Первичный" if x in primary else "Вторичный" if x in secondary else "Третичный")
    gv=gva.groupby("sector").gva_share_pct.sum()
    emp=stats[stats.indicator.eq("employment_industry_share") & stats.year.eq(2024)].copy()
    a={"agriculture_forestry_fishing","mining"}
    b={"manufacturing","electricity_gas","water_waste","construction"}
    emp["sector"]=emp.dimension.map(lambda x:"Первичный" if x in a else "Вторичный" if x in b else "Третичный")
    es=emp.groupby("sector").value.sum()
    sec=pd.DataFrame({"gva_pct":gv,"employment_pct":es})
    sec["relative_gva_per_worker"]=sec.gva_pct/sec.employment_pct
    sec.to_csv(OUT/"three_sectors_2024.csv",encoding="utf-8-sig")
    ax=sec[["gva_pct","employment_pct"]].rename(columns={"gva_pct":"ВДС","employment_pct":"Занятость"}).plot.bar(figsize=(8,5),color=["#226571","#d6955d"])
    ax.set(title="Структура экономики Камчатского края, 2024",ylabel="Доля, %",xlabel="")
    ax.figure.tight_layout(); ax.figure.savefig(FIG/"three_sectors.png",dpi=150); plt.close(ax.figure)

    v=pd.read_csv(ROOT/"labor_analysis/results/analysis_flags.csv",dtype={"id":str,"inn":str})
    v=v[(v.source=="trud") & v.location_status.eq("local_coordinate_unverified") & ~v.military_title_flag].copy()
    v["key"]=v.inn.where(v.inn.str.fullmatch(r"[0-9]{10}|[0-9]{12}",na=False))
    counts=v.dropna(subset="key").groupby("key").size().sort_values(ascending=False)
    share=counts/counts.sum()
    concentration={"ads_in_scope":len(v),"ads_with_inn":int(counts.sum()),"employers":len(counts),
                   "cr5_pct":share.head(5).sum()*100,"cr10_pct":share.head(10).sum()*100,
                   "hhi_10000":(share**2).sum()*10000,
                   "note":"концентрация объявлений, известный ИНН; не численность рабочих мест"}
    (OUT/"labor_concentration.json").write_text(json.dumps(concentration,ensure_ascii=False,indent=2),encoding="utf-8")
    top=counts.head(10)
    ax=top.sort_values().plot.barh(figsize=(9,5),color="#226571")
    ax.set(title="Десять работодателей с наибольшим числом объявлений",xlabel="Объявления, по ИНН",ylabel="ИНН")
    ax.figure.tight_layout();ax.figure.savefig(FIG/"employer_concentration.png",dpi=150);plt.close(ax.figure)
    salary=v.loc[(v.salary_min>0)&(v.currency=="RUB")&(~v.salary_inverted),"salary_min"]
    salary.describe(percentiles=[.25,.5,.75]).to_csv(OUT/"salary_distribution.csv",encoding="utf-8-sig")
    selected=["population_end","migration_rate","grp","grp_pc","grp_volume_index","income_monthly_pc","investment",
              "labor_force","employment_avg","unemployment_rate","registered_unemployed_load","retail",
              "retail_volume_index","paid_services","services_volume_index","fish_catch","construction",
              "deposits_rub_household_start","deposits_rub_corporate_start","household_rub_debt_start",
              "corporate_rub_debt_start","mortgage_rub_debt_start","accommodation_count","accommodation_guests","cpi"]
    stats[stats.indicator.isin(selected)].to_csv(OUT/"regional_indicators.csv",index=False,encoding="utf-8-sig")
    ownership=stats[stats.indicator.isin(["ownership_organizations","ownership_employees_share","ownership_turnover","investment_ownership_share"])&stats.year.eq(2024)]
    ownership.to_csv(OUT/"ownership_all_forms.csv",index=False,encoding="utf-8-sig")
    print(sec.to_string(),concentration)


if __name__=="__main__":
    build()
