import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import time
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import pandas as pd
import pymupdf
import requests
from municipal_analysis import normalized

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data/official/raw"
OUTPUT = ROOT / "results/stage7"
REGION = "Камчатский край"
FNS = "https://rmsp.nalog.ru/statistics.html?fo=8&level=0&ssrf=41&statDate="
CBR = "https://www.cbr.ru/banking_sector/credit/cstat/"
CBR_ORG = "https://www.cbr.ru/banking_sector/credit/FullCoList/"
FISH = ("https://kamchatka.fish.gov.ru/press/regionalnye-novosti/"
        "putina-2024-vylov-tikhookeanskikh-lososey-v-dalnevostochnom-rybokhozyaystvennom-basseyne/")
FSA = "https://tourism.fsa.gov.ru/api/v1/resorts/hotels/showcase"
# The first saved bank pages carry no effective date next to the table.
BANK_RETRIEVED = "2026-12-09"
SOURCE_URLS = {
    "fns_msp_region.html": FNS + "10.11.2026", "fns_msp_region_2025.html": FNS + "10.11.2025",
    "cbr_cstat.html": CBR, "cbr_offices_index.html": CBR_ORG, "fish_salmon_2024.html": FISH,
}


def fetch_missing():
    RAW.mkdir(parents=True, exist_ok=True)
    for name, url in SOURCE_URLS.items():
        path = RAW / name
        if path.exists():
            continue
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        path.write_bytes(response.content)
    if not (RAW / "fsa_accommodation_41.json").is_file():
        fetch_accommodation()


def fetch_accommodation():
    rows = []
    with requests.Session() as session:
        page = 0
        expected = None
        while expected is None or len(rows) < expected:
            response = session.get(FSA, params={"regionIdList": 41, "page": page, "limit": 50}, timeout=30)
            response.raise_for_status()
            payload = response.json()
            if expected is not None and (expected != payload["total"] or not payload["data"]):
                raise ValueError("Региональный список Росаккредитации изменился при получении")
            expected = payload["total"]
            rows.extend(payload["data"])
            page += 1
            time.sleep(0.5)
        validate_accommodation(rows, expected)
        data = {"retrieved": datetime.now().date().isoformat(), "region_id": 41, "total": expected,
                "rows": rows, "url": FSA}
    (RAW / "fsa_accommodation_41.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def validate_accommodation(rows, total):
    if len(rows) != total or len({row["id"] for row in rows}) != total:
        raise ValueError("Повторы или неполный список средств размещения")
    if any(row["region"]["id"] != 41 for row in rows):
        raise ValueError("В список средств размещения попал другой субъект")


def parse_accommodation():
    path = RAW / "fsa_accommodation_41.json"
    if not path.is_file():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    validate_accommodation(data["rows"], data["total"])
    rows = [{
        "registry_id": row["id"], "registration_number": row["registerRecord"],
        "registration_date": row["registerRecordDate"], "name": row["fullName"], "status": row["status"]["name"],
        "type": row["hotelType"]["name"], "category": row["category"]["name"] if row["category"] else "",
        "addresses": " | ".join(address["name"] for address in row["addressList"] if address.get("name")),
        "owner_inn": row["ownerInn"], "retrieved": data["retrieved"], "url": data["url"],
    } for row in data["rows"]]
    registry = pd.DataFrame(rows)
    save("fsa_accommodation_registry", registry)
    by_type = registry.groupby(["status", "type"]).size().rename("records").reset_index()
    save("fsa_accommodation_counts", by_type)
    osm_path = ROOT / "results/stage6/objects_validated.csv"
    if osm_path.is_file():
        accommodation = registry.loc[registry.status.eq("Действует"),
                                     ["registry_id", "name", "type", "addresses"]].rename(columns={"name": "registry_name"})
        accommodation["name_key"] = accommodation.registry_name.map(normalized)
        objects = pd.read_csv(osm_path, dtype={"osm_id": str})
        osm = objects.loc[objects.subcategory.isin(["hotel", "hostel", "motel", "guest_house", "camp_site", "chalet"]),
                          ["osm_type", "osm_id", "name", "address"]].rename(columns={"name": "osm_name", "address": "osm_address"})
        osm["name_key"] = osm.osm_name.map(normalized)
        matches = accommodation[accommodation.name_key.str.len().ge(4)].merge(osm, on="name_key")
        matches["match_method"] = "name_candidate_address_review"
        save("fsa_osm_accommodation_candidates", matches)


def soup(name):
    return BeautifulSoup((RAW / name).read_bytes(), "html.parser")


def cells(row):
    return [cell.get_text(" ", strip=True) for cell in row.find_all(["td", "th"], recursive=False)]


def save(name, table):
    table.to_csv(OUTPUT / (name + ".csv"), index=False, encoding="utf-8-sig")


def parse_fns():
    result = []
    groups = {"Всего", "Микропредприятия", "Малые предприятия", "Средние предприятия"}
    for name in ("fns_msp_region_2025.html", "fns_msp_region.html"):
        doc = soup(name)
        heading = doc.find("h2")
        if heading is None or heading.get_text(strip=True) != REGION:
            raise ValueError(f"{name}: ошибочный регион")
        option = doc.select_one("#statDate option[selected]")
        raw_date = option["value"]
        date = datetime.strptime(raw_date, "%d.%m.%Y").date()
        if raw_date not in SOURCE_URLS[name]:
            raise ValueError(f"{name}: ошибочная дата")
        group = None
        for row in doc.select("table tr"):
            values = cells(row)
            if len(values) != 4 or not values[0] or not all(v.replace(" ", "").isdigit() for v in values[1:]):
                continue
            label, *numbers = values
            if label in groups:
                group = label
                label = "Субъекты МСП"
            if group is None:
                raise ValueError("У строки ФНС отсутствует размерная группа")
            total, legal, ip = [int(value.replace(" ", "")) for value in numbers]
            if total != legal + ip:
                raise ValueError("Итог ФНС не равен сумме ЮЛ и ИП")
            employment = label == "Сумма среднесписочной численности работников"
            result.append((date, group, label, total, legal, ip, "чел." if employment else "ед.",
                           date.year - 1 if employment else None, FNS + raw_date))
    result = pd.DataFrame(result, columns=["snapshot", "size_group", "indicator", "total",
                                           "legal_entities", "entrepreneurs", "unit", "employment_reference_year", "url"])
    totals = result[result.indicator.eq("Субъекты МСП")]
    for _, rows in totals.groupby("snapshot"):
        head = rows[rows.size_group.eq("Всего")].total.item()
        if len(rows) != 4 or rows[~rows.size_group.eq("Всего")].total.sum() != head:
            raise ValueError("Размерные группы ФНС не согласуются с итогом")
    save("fns_msp_region", result)
    return totals[totals.size_group.eq("Всего")]


def parse_banks():
    companies = {}
    for row in soup("cbr_offices_index.html").select("table tr"):
        values = cells(row)
        link = row.find("a", href=re.compile(r"ogrn="))
        if len(values) == 9 and values[2].isdigit() and link:
            companies[values[2]] = (values[3], values[7], values[8], urljoin(CBR_ORG, link["href"]))
    result = []
    for row in soup("cbr_cstat.html").select("table tr"):
        values = cells(row)
        if len(values) != 7 or values[0] != REGION:
            continue
        region, name, reg, *counts = values
        head, branches, offices, total = [int(v or 0) for v in counts]
        if head + branches + offices != total:
            raise ValueError(f"Расхождение подразделений: {reg}")
        result.append((region, name, reg, head, branches, offices, total,
                       *companies.get(reg, ("", "", "", "")), BANK_RETRIEVED, CBR))
    table = pd.DataFrame(result, columns=["region", "organization", "cbr_registration", "head_offices",
                                          "branches", "additional_offices", "total_units", "ogrn",
                                          "license_status", "legal_address", "registry_url", "retrieved", "url"])
    if table.empty or not table.cbr_registration.is_unique:
        raise ValueError("Ожидались уникальные кредитные организации с подразделениями в крае")
    inns = {}
    for row in table.itertuples():
        name = f"cbr_org_{row.cbr_registration}.html"
        if not (RAW / name).is_file():
            continue
        fields = {}
        for item in soup(name).select(".coinfo_item"):
            key = item.select_one(".coinfo_item_title")
            value = item.select_one(".coinfo_item_text")
            if key and value:
                fields[key.get_text(strip=True)] = value.get_text(" ", strip=True)
        if fields.get("ОГРН") != row.ogrn or not re.fullmatch(r"[0-9]{10}", fields.get("ИНН", "")):
            raise ValueError(f"{name}: ошибочный ИНН или ОГРН")
        inns[row.cbr_registration] = fields["ИНН"]
    table["inn"] = table.cbr_registration.map(inns)
    save("cbr_bank_network", table)
    vacancies = pd.read_csv(ROOT / "labor_preprocessing/processed/vacancies_combined.csv", dtype={"inn": str, "id": str})
    identified = vacancies[["source", "id", "employer", "inn"]].merge(
        table.loc[table.inn.notna(), ["inn", "organization", "registry_url"]], on="inn", validate="many_to_one"
    )
    identified["match_method"] = "exact_inn"
    save("cbr_vacancy_employer_by_inn", identified)
    if (ROOT / "results/stage6/objects_validated.csv").is_file():
        compare_bank_brands(table)
    return {col: int(table[col].sum()) for col in ("head_offices", "branches", "additional_offices", "total_units")} | {
        "organizations_present": len(table), "organizations_with_inn": len(inns),
        "vacancy_employer_inn_matches": len(identified),
    }


def compare_bank_brands(table):
    aliases = {
        "1810": ["Азиатско-Тихоокеанский Банк"], "1326": ["Альфа-Банк"],
        "3349": ["Россельхозбанк"], "1329": ["Солид Банк", "СолидБанк"], "1000": ["ВТБ", "Банк ВТБ"],
        "354": ["Газпромбанк"], "2929": ["ББР Банк"], "3251": ["Промсвязьбанк", "ПСБ", "Банк ПСБ"],
        "1978": ["Московский кредитный банк", "МКБ"], "963": ["Совкомбанк"],
        "1481": ["Сбербанк", "Сбер"], "2733": ["Примсоцбанк"],
    }
    mapping = {normalized(alias): reg for reg, variants in aliases.items() for alias in variants}
    objects = pd.read_csv(ROOT / "results/stage6/objects_validated.csv", dtype={"osm_id": str})
    rows = []
    for obj in objects[objects.subcategory.eq("bank")].itertuples():
        keys = [normalized(value) for value in (obj.name, obj.brand, obj.operator)]
        matches = {mapping[key] for key in keys if key in mapping}
        status = "brand_candidate" if len(matches) == 1 else "ambiguous" if matches else "unmatched"
        rows.append((obj.osm_type, obj.osm_id, obj.name, obj.brand, obj.operator,
                     "|".join(sorted(matches)), status))
    bank_links = pd.DataFrame(rows, columns=["osm_type", "osm_id", "name", "brand", "operator",
                                             "cbr_registration", "status"])
    save("cbr_osm_brand_candidates", bank_links)
    counts = bank_links[bank_links.status.eq("brand_candidate")].cbr_registration.value_counts()
    comparison = table[["cbr_registration", "organization", "branches", "additional_offices", "total_units"]].copy()
    comparison["osm_bank_features_identified_by_brand"] = comparison.cbr_registration.map(counts).fillna(0).astype(int)
    save("cbr_osm_bank_presence", comparison)


def parse_salmon():
    doc = soup("fish_salmon_2024.html")
    sentence = doc.find(string=re.compile("добыв 130"))
    if sentence is None:
        raise ValueError("В релизе отсутствует региональный показатель")
    value = re.search(r"добыв ([\d\s]+) тонн \(([\d,]+)\s*%", str(sentence))
    date = doc.find("time", attrs={"itemprop": "datePublished"})["datetime"]
    table = pd.DataFrame([
        (2024, date, REGION, "Вылов тихоокеанских лососей по итогу путины", int("".join(value[1].split())), "т", FISH),
        (2024, date, REGION, "Доля края в вылове тихоокеанских лососей Дальневосточного бассейна",
         float(value[2].replace(",", ".")), "%", FISH),
    ], columns=["year", "published", "region", "indicator", "value", "unit", "url"])
    save("fishery_agency_salmon", table)


def parse_municipal_digest():
    name = "municipal_digest.pdf"
    if not (RAW / name).is_file():
        return
    labels = [
        ("Алеутский", "1692008"), ("Быстринский", "1783590"), ("Елизовский", "1783592"),
        ("Мильковский", "1783594"), ("Соболевский", "1783599"), ("Усть-Большерецкий", "1783601"),
        ("Усть-Камчатский", "1783602"), ("Петропавловск-Камчатский", "1783597"),
        ("Карагинский", "1783593"), ("Олюторский", "1783595"), ("Пенжинский", "1783596"),
        ("Тигильский вместе с Паланой", "1783600|1854136"), ("Итог выборки отчёта", ""),
    ]
    with pymupdf.open(RAW / name) as document:
        page = document[7]
        tables = [row for table in page.find_tables().tables for row in table.extract()]
    indicators = {
        "Численность населения": ("population_annual_average", "чел."),
        "Доходы экономики": ("economy_income_per_capita", "тыс. руб. на жителя"),
        "Количество ЮЛ": ("legal_entities_per_1000", "ед. на 1000 жителей"),
        "Количество ИП": ("entrepreneurs_per_1000", "ед. на 1000 жителей"),
        "Инвестиции в основной": ("fixed_investment_per_capita_excluding_sme", "тыс. руб. на жителя"),
        "Налогооблагаемые": ("taxable_income_per_taxpayer", "тыс. руб. на плательщика НДФЛ"),
    }
    rows = []
    for label, (indicator, unit) in indicators.items():
        matching = [row for row in tables if row[0] and row[0].startswith(label)]
        if len(matching) != 1 or len(matching[0]) != len(labels) + 1:
            raise ValueError(f"Дайджест: не найдена однозначная строка {label}")
        values = [float(cell.replace(" ", "").replace(",", ".")) for cell in matching[0][1:]]
        for (area, osm_ids), value in zip(labels, values):
            rows.append((area, osm_ids, indicator, value, unit, 8, "Базовый период сопоставления 2023; см. профиль МО",
                         "https://vostokgosplan.ru/wp-content/uploads/08.06.2026_dajdzhest_kk_dlja-razmeshhenija.pdf#page=8"))
    save("municipal_digest_indicators", pd.DataFrame(rows, columns=[
        "territory", "municipality_osm_ids", "indicator", "value", "unit", "pdf_page", "period_context", "url"
    ]))


def build():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    msp = parse_fns()
    bank_counts = parse_banks()
    parse_salmon()
    parse_municipal_digest()
    parse_accommodation()
    press = pd.read_csv(ROOT / "data/official/kamchatstat_press_figures.csv")
    for theme, rows in press.groupby("theme"):
        save(f"kamchatstat_{theme}", rows)
    areas = pd.read_csv(ROOT / "data/official/fish_areas_amendment_520p.csv", dtype={"site_id": str})
    save("fish_areas_amendment_520p", areas)
    (OUTPUT / "source_summary.json").write_text(json.dumps({
        "cbr": bank_counts, "fns": {str(row.snapshot): int(row.total) for row in msp.itertuples()},
    }, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch-missing", action="store_true")
    args = parser.parse_args()
    if args.fetch_missing:
        fetch_missing()
    build()
