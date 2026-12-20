
import requests
import pandas as pd
import json
import time

from pathlib import Path
from getpass import getpass
from datetime import datetime, timezone


BASE_URL = "https://api.superjob.ru/2.0"

api_key = input("Введите Secret key SuperJob: ").strip()

headers = {
    "X-Api-App-Id": api_key
}

collected_at = datetime.now(timezone.utc)

output_dir = (
    Path(__file__).resolve().parent
    / "data"
    / collected_at.strftime("%Y%m%d_%H%M%S")
    / "superjob"
)

output_dir.mkdir(parents=True, exist_ok=True)


# 1. Функция отправки запросов

def get_data(method, params=None):
    response = requests.get(
        f"{BASE_URL}/{method}/",
        headers=headers,
        params=params,
        timeout=40
    )

    response.raise_for_status()
    return response.json()


# 2. Определение ID Камчатского края

regions = get_data(
    "regions",
    {"keyword": "Камчатский"}
)

region = next(
    (
        r for r in regions["objects"]
        if r["title"].strip().lower() == "камчатский край"
    ),
    None
)

if region is None:
    print(regions)
    raise RuntimeError("Камчатский край не найден")

region_id = region["id"]

print("Регион:", region["title"])
print("ID региона:", region_id)


# 3. Сбор вакансий

vacancies = {}
reported_total = None
last_reported_total = None
status = "ok"
error = None
more = True

try:
    for page in range(5):

        data = get_data(
            "vacancies",
            {
                "o[]": region_id,
                "count": 100,
                "page": page
            }
        )

        if reported_total is None:
            reported_total = data["total"]

        last_reported_total = data["total"]
        objects = data["objects"]
        more = data["more"]

        for vacancy in objects:
            vacancies[vacancy["id"]] = vacancy

        print(
            f"Страница {page + 1}: "
            f"получено {len(objects)}, "
            f"всего собрано {len(vacancies)} "
            f"из {reported_total}",
            flush=True
        )

        if not more or not objects:
            break

        time.sleep(1)

    if more or len(vacancies) != reported_total:
        status = "partial"

except (Exception, KeyboardInterrupt) as exc:
    status = "partial" if vacancies else "failed"
    error = str(exc) or type(exc).__name__
    print("Сбор прерван:", error)


# 4. Сохранение исходного JSON

raw = list(vacancies.values())

with open(
    output_dir / "raw.json",
    "w",
    encoding="utf-8"
) as f:
    json.dump(raw, f, ensure_ascii=False, indent=2)


# 5. Преобразование в табличный формат

rows = []

for v in raw:

    categories = v.get("catalogues") or []

    category = "; ".join(
        c.get("title", "") for c in categories
    )

    professional_roles = "; ".join(
        p.get("title", "")
        for c in categories
        for p in (c.get("positions") or [])
    )

    published = pd.to_datetime(
        v.get("date_published"),
        unit="s",
        utc=True,
        errors="coerce"
    )

    rows.append({
        "source": "superjob",
        "id": v.get("id"),
        "title": v.get("profession"),
        "employer": v.get("firm_name"),
        "employer_id": v.get("id_client"),
        "inn": None,
        "settlement": (v.get("town") or {}).get("title"),
        "address": v.get("address"),
        "lat": v.get("latitude"),
        "lon": v.get("longitude"),
        "salary_min": v.get("payment_from") or None,
        "salary_max": v.get("payment_to") or None,
        "currency": v.get("currency"),
        "gross": None,
        "category": category,
        "experience": (v.get("experience") or {}).get("title"),
        "education": (v.get("education") or {}).get("title"),
        "schedule": None,
        "employment": (v.get("type_of_work") or {}).get("title"),
        "published_at": published,
        "url": v.get("link"),

        # Дополнительные поля SuperJob
        "professional_roles": professional_roles,
        "agency": (v.get("agency") or {}).get("title"),
        "staff_count": (v.get("client") or {}).get("staff_count"),
        "work_places": None
    })

columns = [
    "source", "id", "title", "employer",
    "employer_id", "inn", "settlement", "address",
    "lat", "lon", "salary_min", "salary_max",
    "currency", "gross", "category", "experience",
    "education", "schedule", "employment",
    "published_at", "url", "professional_roles",
    "agency", "staff_count", "work_places"
]

df = pd.DataFrame(rows, columns=columns)

df.to_csv(
    output_dir / "vacancies.csv",
    index=False,
    encoding="utf-8-sig"
)


# 6. Сохранение метаданных

metadata = {
    "source": "superjob",
    "collected_at": collected_at.isoformat(),
    "status": status,
    "region": region["title"],
    "region_code": region_id,
    "reported_total": reported_total,
    "last_reported_total": last_reported_total,
    "collected": len(df),
    "coverage_estimate": (
        len(df) / reported_total
        if reported_total else None
    ),
    "more": more,
    "error": error
}

with open(
    output_dir / "metadata.json",
    "w",
    encoding="utf-8"
) as f:
    json.dump(metadata, f, ensure_ascii=False, indent=2)


# 7. Итоги сбора

print("\nРЕЗУЛЬТАТЫ СБОРА")
print("-" * 40)

print("Статус:", status)
print("Всего найдено:", reported_total)
print("Всего собрано:", len(df))

if reported_total:
    print(f"Оценка охвата: {len(df) / reported_total:.2%}")

print("Файлы сохранены в:", output_dir)
