# Пространственно-экономический анализ Камчатского края

[Интерактивный экономический атлас Камчатского края](https://jannovaone.github.io/Kamchatka_Economy/) содержит карту 14 муниципалитетов, статистические показатели и результаты анализа рынка труда и инфраструктуры. Сайт открывается локально без Python, для GitHub Pages используется каталог `docs`.

## Воспроизведение расчётов

Python и зависимости из `requirements.txt`. Запуск из корня проекта в PowerShell.

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -X utf8 main.py --stage all
.venv/Scripts/python.exe -X utf8 sites/kamchatka-economy-atlas/build_data.py
.venv/Scripts/python.exe -m unittest discover -s tests
```

Расчёты выполняются по сохранённым снимкам. Результаты промежуточных этапов создаются локально. Отдельные этапы доступны через `main.py --stage`.

В `data/osm/raw` сохранены региональный PBF и граница края, в `data/osm/stage6_extract` — проверенное извлечение из снимка Geofabrik. Исходный PBF всего Дальневосточного федерального округа и сырые выгрузки вакансий хранятся отдельно. Для анализа используется очищенная выборка вакансий в `labor_preprocessing/processed`. Статистика Росстата извлекается из `Region_Pokaz_2025.pdf`, официальные снимки находятся в `data/official`.

[Источники и периоды](SOURCES.md) · [Словарь данных и правила сопоставления](DATA_DICTIONARY.md)
