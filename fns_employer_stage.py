import argparse
import json
from pathlib import Path
import time

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent
FORM = "https://rmsp.nalog.ru/search.html?mode=inn-list"
SEARCH = "https://rmsp.nalog.ru/search-proc.json"
RAW = ROOT / "data/official/raw/fns_msp_vacancy_batches"
OUTPUT = ROOT / "results/stage7"
FIELDS = ["inn", "ogrn", "category", "regioncode", "nptype", "okved1", "okved1name",
          "areaname", "cityname", "od2_sschr", "is_active", "dtregistry"]


def read_vacancies():
    return pd.read_csv(ROOT / "labor_preprocessing/processed/vacancies_combined.csv", dtype={"inn": str, "id": str})


def request_batch(session, inns):
    form = {"mode": "inn-list", "innList": "\n".join(inns), "page": "", "sortField": "NAME_EX", "sort": "ASC"}
    headers = {"Referer": FORM, "X-Requested-With": "XMLHttpRequest"}

    def fetch():
        response = session.post(SEARCH, data=form, headers=headers, timeout=30)
        response.raise_for_status()
        return response.json()

    result = fetch()
    if result["rowCount"] > len(result["data"]):
        form["page"] = dict(result["pageNav"]["pageSizes"])["100"]
        time.sleep(0.5)
        result = fetch()
    data = [{field: row.get(field) for field in FIELDS} for row in result["data"]]
    returned = {row["inn"] for row in data}
    if (len(data) != result["rowCount"] or not returned.issubset(inns)
            or len(inns) - len(returned) != result["innNotFoundCount"]):
        raise ValueError("Ответ ФНС неполный или не совпадает с запросом")
    return {"requested": inns, "rows": data, "requested_at": result["dtQueryBegin"], "url": FORM}


def collect(inns):
    RAW.mkdir(parents=True, exist_ok=True)
    with requests.Session() as session:
        session.get(FORM, timeout=30).raise_for_status()
        for start in range(0, len(inns), 60):
            batch = inns[start:start + 60]
            path = RAW / f"employers_{start // 60 + 1:02}.json"
            if path.exists():
                if json.loads(path.read_text(encoding="utf-8"))["requested"] != batch:
                    raise ValueError(f"{path.name}: изменился состав исходных ИНН")
                continue
            data = request_batch(session, batch)
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            print(path.name, len(batch), len(data["rows"]), flush=True)
            time.sleep(0.8)


def build(vacancies, inns):
    rows = []
    seen = set()
    for path in sorted(RAW.glob("employers_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if seen.intersection(data["requested"]):
            raise ValueError("ИНН повторяется в запросах ФНС")
        seen.update(data["requested"])
        rows.extend(row | {"queried_at": data["requested_at"], "url": FORM} for row in data["rows"])
    if seen != set(inns):
        raise ValueError("Сохранённые ответы ФНС не покрывают выборку работодателей")
    registry = pd.DataFrame(rows, columns=FIELDS + ["queried_at", "url"])
    distinct_active = registry[registry.is_active.eq(1)].drop_duplicates(subset=FIELDS)
    active_counts = distinct_active.inn.value_counts()
    usable = distinct_active[distinct_active.inn.map(active_counts).eq(1)]
    found = set(registry.inn)
    statuses = []
    for inn in inns:
        count = active_counts.get(inn, 0)
        if count:
            label = "active_exact_inn" if count == 1 else "multiple_active_records"
        else:
            label = "inactive_only" if inn in found else "not_returned"
        statuses.append({"inn": inn, "registry_status": label, "url": FORM})
    status = pd.DataFrame(statuses).merge(usable.drop(columns="url"), on="inn", how="left", validate="one_to_one")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    registry.to_csv(OUTPUT / "fns_employer_registry_records.csv", index=False, encoding="utf-8-sig")
    status.to_csv(OUTPUT / "fns_employer_registry_status.csv", index=False, encoding="utf-8-sig")
    vacancies[["source", "id", "inn"]].merge(status, on="inn", how="left", validate="many_to_one").assign(
        registry_status=lambda x: x.registry_status.fillna("inn_missing_or_invalid")
    ).to_csv(OUTPUT / "fns_vacancy_matches.csv", index=False, encoding="utf-8-sig")
    in_region = usable[usable.regioncode.eq("41")]
    in_region.groupby(["areaname", "cityname", "nptype", "okved1", "okved1name"], dropna=False).size().rename(
        "employers_in_sample"
    ).reset_index().to_csv(OUTPUT / "fns_employer_okved_geography.csv", index=False, encoding="utf-8-sig")
    thematic = in_region[in_region.okved1.str.match(r"^(03(?:\.|$)|10\.20(?:\.|$)|55(?:\.|$)|79(?:\.|$))", na=False)]
    thematic.to_csv(OUTPUT / "fns_fish_and_tourism_employers.csv", index=False, encoding="utf-8-sig")
    print(f"ИНН: {len(inns)}; найдено: {len(found)}; действующие в регионе 41: {len(in_region)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    vacancies = read_vacancies()
    inns = sorted(vacancies.loc[vacancies.inn.str.fullmatch(r"[0-9]{10}|[0-9]{12}", na=False), "inn"].unique())
    if args.fetch:
        collect(inns)
    build(vacancies, inns)
