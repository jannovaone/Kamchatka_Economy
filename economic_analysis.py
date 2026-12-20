from datetime import datetime
import re
from pathlib import Path

import matplotlib.pyplot as plt
from openpyxl import load_workbook
import pandas as pd

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data/official/raw"
TABLES = ROOT / "results/tables"
FIGURES = ROOT / "results/figures"
REGION = "Камчатский край"
CBR = "https://www.cbr.ru/vfs/regions/profile/"
SECTORS = {
    "С/Х": ("agriculture_forestry_fishing", "Сельское и лесное хозяйство, рыболовство"),
    "ДОБЫЧА": ("mining", "Добыча"),
    "ОБРАБ-КА": ("manufacturing", "Обрабатывающие производства"),
    "ОБЕСП. ЭЛ/ЭН": ("electricity_gas", "Энергоснабжение"),
    "ВОДОСНАБЖ.": ("water_waste", "Водоснабжение и отходы"),
    "СТРОИТ-ВО": ("construction", "Строительство"),
    "ТОРГОВЛЯ": ("trade", "Торговля"),
    "ТРАНСПОРТ. И ХРАН.": ("transport_storage", "Транспорт и хранение"),
    "ГОСТИН. И ОБЩЕПИТ": ("hospitality", "Гостиницы и общепит"),
    "ИТ и СВЯЗЬ": ("information_communication", "ИТ и связь"),
    "НЕДВИЖ. ИМУЩ.": ("real_estate", "Недвижимость"),
    "ОБРАЗ-Е": ("education", "Образование"),
    "ЗДРАВООХР.": ("health_social", "Здравоохранение и соцуслуги"),
}


def read_cbr(filename):
    with (RAW / filename).open("rb") as file:
        book = load_workbook(file, read_only=True, data_only=True)
        try:
            sheet = book.active
            rows = iter(sheet.iter_rows())
            title = next(rows)[0].value
            headers = [cell.value for cell in next(rows)]
            matches = [row for row in rows if str(row[0].value).strip() == REGION]
            if len(matches) != 1 or headers[0] != "Регион":
                raise ValueError(f"Неожиданный формат {filename}")
            return title, sheet.title, headers, matches[0]
        finally:
            book.close()


def structure(stats):
    title, sheet, headers, cells = read_cbr("cbr_wrp.xlsx")
    year = int(re.search(r"за (\d{4}) г", title)[1])
    rows = pd.DataFrame([
        {"sector_header": header, "gva_share_pct": cell.value, "gva_cell": cell.coordinate,
         "gva_sheet": sheet, "gva_url": CBR + "fulldata_wrp.xlsx", "year": year}
        for header, cell in zip(headers[2:], cells[2:])
    ])
    if not set(SECTORS).issubset(rows.sector_header) or abs(rows.gva_share_pct.sum() - 100) > 1:
        raise ValueError("Структура отраслей Банка России не прошла сверку")
    rows.to_csv(TABLES / "gva_structure_cbr.csv", index=False, encoding="utf-8-sig")
    matched = rows.loc[rows.sector_header.isin(SECTORS)].copy()
    matched["dimension"] = matched.sector_header.map(lambda label: SECTORS[label][0])
    matched["sector"] = matched.sector_header.map(lambda label: SECTORS[label][1])
    employment = stats[stats.indicator.eq("employment_industry_share")].rename(
        columns={"value": "employment_share_pct", "pdf_page": "employment_pdf_page", "table": "employment_table"}
    )
    columns = ["dimension", "year", "employment_share_pct", "employment_pdf_page", "employment_table"]
    matched = matched.merge(employment[columns], on=["dimension", "year"], validate="one_to_one")
    matched["difference_pp"] = matched.gva_share_pct - matched.employment_share_pct
    matched["relative_gva_per_worker"] = matched.gva_share_pct / matched.employment_share_pct.where(
        matched.employment_share_pct.gt(0)
    )
    matched.to_csv(TABLES / "sector_comparison.csv", index=False, encoding="utf-8-sig")
    if len(matched):
        data = matched.sort_values("gva_share_pct").set_index("sector")
        plot_shares(data[["gva_share_pct", "employment_share_pct"]].rename(columns={
            "gva_share_pct": "ВДС", "employment_share_pct": "Занятость",
        }), f"Отраслевые доли Камчатского края в {year} году", "sector_comparison.png")


def plot_shares(data, title, filename):
    axis = data.plot.barh(figsize=(10.5, max(4.5, 0.46 * len(data))), color=["#236573", "#D5955D", "#667F6D"])
    axis.set(title=title, xlabel="Доля, %", ylabel="")
    axis.figure.tight_layout()
    axis.figure.savefig(FIGURES / filename, dpi=160)
    plt.close(axis.figure)


def financial_and_ownership(stats):
    ownership = stats[stats.indicator.str.startswith("ownership_") | stats.indicator.eq("investment_ownership_share")]
    ownership.to_csv(TABLES / "ownership.csv", index=False, encoding="utf-8-sig")
    forms = {"private": "Частная", "state": "Государственная", "municipal": "Муниципальная"}
    comparison = ownership.loc[ownership.year.eq(2024) & ownership.dimension.isin(forms)].pivot(
        index="dimension", columns="indicator", values="value"
    ).reindex(forms)
    total = ownership.loc[ownership.year.eq(2024) & ownership.indicator.eq("ownership_turnover")
                          & ownership.dimension.eq("total"), "value"].item()
    comparison["turnover_share_pct"] = comparison.ownership_turnover / total * 100
    comparison["form"] = comparison.index.map(forms)
    comparison.to_csv(TABLES / "ownership_comparison_2024.csv", encoding="utf-8-sig")
    plot_shares(comparison.set_index("form")[["ownership_employees_share", "turnover_share_pct", "investment_ownership_share"]]
                .rename(columns={"ownership_employees_share": "Занятые", "turnover_share_pct": "Оборот организаций",
                                 "investment_ownership_share": "Инвестиции"}),
                "Формы собственности в 2024 году", "ownership_comparison.png")
    stocks = stats[stats.indicator.str.contains(r"_rub_.*_start|^bank_branches_start$|^credit_organizations_start$")].copy()
    stocks["as_of"] = stocks.year.astype(str) + "-01-01"
    stocks.to_csv(TABLES / "financial_stocks_rosstat.csv", index=False, encoding="utf-8-sig")
    rows = []
    for group, source in [("business", "FullInfo_11.xlsx"), ("household", "FullInfo_12.xlsx")]:
        title, sheet, headers, cells = read_cbr(f"cbr_{group}_credit.xlsx")
        for date, cell in zip(headers, cells):
            if isinstance(date, datetime):
                rows.append({"segment": group, "period": date.date(), "yoy_pct": cell.value,
                             "source_title": title, "sheet": sheet, "cell": cell.coordinate, "url": CBR + source})
    credit = pd.DataFrame(rows)
    credit.to_csv(TABLES / "credit_yoy_cbr.csv", index=False, encoding="utf-8-sig")
    series = credit.assign(period=pd.to_datetime(credit.period)).pivot(index="period", columns="segment", values="yoy_pct")
    axis = series.rename(columns={"business": "Юридические лица", "household": "Физические лица"}).plot(
        figsize=(10, 4.5), color=["#236573", "#D5955D"]
    )
    axis.axhline(0, color="grey", linewidth=0.8)
    axis.set(title="Кредитование в Камчатском крае", ylabel="Изменение год к году, %", xlabel="")
    axis.figure.tight_layout()
    axis.figure.savefig(FIGURES / "credit_yoy.png", dpi=160)
    plt.close(axis.figure)


def analyze_economy():
    TABLES.mkdir(parents=True, exist_ok=True)
    FIGURES.mkdir(parents=True, exist_ok=True)
    stats = pd.read_csv(ROOT / "rosstat_pdf/results/indicators_long.csv", dtype={"table": str})
    structure(stats)
    financial_and_ownership(stats)
    for name, mask in {
        "fishery": stats.indicator.str.startswith("fish_"),
        "tourism": stats.indicator.str.contains(r"^tour_|^accommodation_|tourists_sent$"),
        "trade_services_prices": stats.indicator.str.contains(r"^retail|^paid_services$|^services_|^cpi$"),
    }.items():
        stats.loc[mask].to_csv(TABLES / f"{name}.csv", index=False, encoding="utf-8-sig")


if __name__ == "__main__":
    analyze_economy()
