"""Таблицы рынка труда для интегрированного анализа (этап 2)."""

from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "labor_preprocessing/processed"
OUTPUT = ROOT / "labor_analysis/results"


def build():
    vacancies = pd.read_csv(INPUT / "vacancies_combined.csv",
                            dtype={"id": str, "inn": str, "employer_id": str})
    candidates = pd.read_csv(INPUT / "duplicate_candidates.csv",
                             dtype={"superjob_id": str, "trud_id": str})
    assert not vacancies.duplicated(["source", "id"]).any()
    probable = (candidates.exact_names & candidates.uploaded_to_trud
                & candidates.superjob_salary_min.notna()
                & candidates.superjob_salary_min.eq(candidates.trud_salary_min))
    vacancies["probable_duplicate"] = (vacancies.source.eq("superjob")
                                        & vacancies.id.isin(candidates.loc[probable, "superjob_id"]))
    screened = vacancies.loc[vacancies.source.eq("trud")
                             & vacancies.location_status.eq("local_coordinate_unverified")
                             & ~vacancies.military_title_flag]
    categories = screened.groupby("category", dropna=False).agg(
        ads=("id", "size"),
        places=("work_places", lambda values: values.sum(min_count=1)),
        salary_min_median=("salary_min", "median"),
        salary_n=("salary_min", "count"),
    ).sort_values("ads", ascending=False)
    categories["ads_share_pct"] = 100 * categories.ads / len(screened)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    vacancies.to_csv(OUTPUT / "analysis_flags.csv", index=False, encoding="utf-8-sig")
    categories.to_csv(OUTPUT / "categories_screened.csv", encoding="utf-8-sig")


if __name__ == "__main__":
    build()
