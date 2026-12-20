"use strict";

(() => {
  const data = window.KAMCHATKA;
  const svgNS = "http://www.w3.org/2000/svg";
  const by = (id) => document.getElementById(id);
  const format = (value, fraction = 0) => value == null ? "—" : new Intl.NumberFormat("ru-RU", {
    minimumFractionDigits: fraction, maximumFractionDigits: fraction,
  }).format(value);

  function element(tag, content, className) {
    const node = document.createElement(tag);
    if (content != null) node.textContent = content;
    if (className) node.className = className;
    return node;
  }

  function graphic(tag, attrs, content) {
    const node = document.createElementNS(svgNS, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (content != null) node.textContent = content;
    return node;
  }

  if (!data) {
    by("economy-content").textContent = "Не удалось загрузить данные. Проверьте, что файл data.js находится рядом с index.html.";
    return;
  }

  const IND = (code, year) => data.indicators.find((r) => r.code === code && r.year === year)?.value;
  const billions = (code, year) => format(IND(code, year) / 1000, 1) + " млрд ₽";
  const areas = new Map(data.areas.map((a) => [a.id, a]));
  const south = new Set(["1783597", "1783592", "1783591"]);
  const initial = "1783597";
  let district = initial;
  let mapMetric = "ads";
  const select = by("district-select");
  const paths = new Map();
  const metric = {
    ads: {label:"Объявления о вакансиях", unit:"Объявления, шт.", period:"Работа России · отбор 07.12.2026", digits:0,
      note:"Считаются отобранные объявления, привязанные к территории. Фактический адрес работы требует сверки."},
    population: {label:"Население", unit:"Жители, чел.", period:"Вторичная оценка · 2025", digits:0,
      note:"Оценка населения округлена до 10 человек. Она используется как знаменатель при расчёте обеспеченности."},
    retailRate: {label:"Объекты торговли", unit:"Объекты на 1 000 жителей", period:"OSM 2026 · население 2025", digits:2,
      note:"Число учтённых объектов торговли делится на оценку населения. Охват OSM и округление влияют на результат."},
    healthRate: {label:"Объекты медицины", unit:"Объекты на 1 000 жителей", period:"OSM 2026 · население 2025", digits:2,
      note:"Показаны объекты категории «Медицина» в OSM на 1 000 жителей. Коэффициент не учитывает мощность учреждений."},
  };

  by("headline-grp").textContent = billions("grp", 2023);
  by("headline-population").textContent = format(IND("population_end", 2023), 1) + " тыс.";
  by("headline-ads").textContent = format(data.labor.ads);
  by("headline-osm").textContent = format(data.quality.objects);
  by("assigned-count").textContent = format(data.quality.assigned);
  by("unassigned-count").textContent = format(data.quality.unassigned);

  for (const area of data.areas) {
    by("hero-geometry").append(graphic("path", {
      d: area.path, fill: south.has(area.id) ? "#eeaa7d" : "#57988a",
      stroke: "#d3e8de", "stroke-width": 0.9, "fill-rule": "evenodd",
    }));
    const path = graphic("path", {
      d: area.path, class:"region-path", "data-district":area.id, stroke:"#ffffff",
      "stroke-width":1.1, "fill-rule":"evenodd", tabindex:0, role:"button",
    });
    path.append(graphic("title", {}, area.name));
    path.addEventListener("click", () => selectDistrict(area.id));
    path.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        selectDistrict(area.id);
      }
    });
    by("municipal-map").append(path);
    paths.set(area.id, path);
  }
  for (const area of [...data.areas].sort((a,b) => a.name.localeCompare(b.name, "ru"))) {
    const option = element("option", area.name);
    option.value = area.id;
    select.append(option);
  }

  function selectDistrict(id) {
    district = id;
    select.value = id;
    const area = areas.get(id);
    const settings = metric[mapMetric];
    for (const [key, path] of paths) {
      path.classList.toggle("selected", id === key);
      path.setAttribute("aria-pressed", String(key === id));
    }
    by("district-name").textContent = area.name;
    by("district-metric-label").textContent = settings.label;
    by("district-metric-value").textContent = format(area[mapMetric], settings.digits);
    by("district-metric-period").textContent = settings.period;
    by("district-note").textContent = settings.note;
    by("district-facts").replaceChildren(...[
      ["Население, оценка", format(area.population)],
      ["Заявленные места", format(area.places)],
      ["Объекты торговли в OSM", format(area.retail)],
      ["Объекты медицины в OSM", format(area.health)],
    ].map(([label, value]) => {
      const row = element("div");
      row.append(element("dt", label), element("dd", value));
      return row;
    }));
  }
  select.addEventListener("change", () => selectDistrict(select.value));

  function updateMap(key) {
    mapMetric = key;
    const settings = metric[key];
    const max = Math.max(...data.areas.map((a) => a[key] ?? 0));
    const ranked = [...data.areas].sort((a,b) => (b[key] ?? -1) - (a[key] ?? -1));
    for (const area of data.areas) {
      const path = paths.get(area.id);
      const weight = Math.sqrt((area[key] ?? 0) / (max || 1));
      const shade = [207,223,216].map((v,i) => Math.round(v + ([24,89,78][i] - v) * weight));
      const label = area.name + ": " + format(area[key], settings.digits);
      path.setAttribute("fill", area[key] == null ? "#f3f5f4" : "rgb(" + shade.join(",") + ")");
      path.setAttribute("aria-label", label);
      path.querySelector("title").textContent = label;
    }
    by("legend-title").textContent = settings.unit;
    by("legend-max").textContent = format(max, settings.digits);
    by("rank-title").textContent = settings.unit;
    by("rank-rows").replaceChildren(...ranked.map((area) => {
      const row = element("tr");
      const name = element("td");
      const button = element("button", area.name);
      button.type = "button";
      button.addEventListener("click", () => {
        selectDistrict(area.id);
        select.focus();
      });
      name.append(button);
      row.append(name, element("td", format(area[key], settings.digits)));
      return row;
    }));
    selectDistrict(district);
  }

  function switchButtons(id, attribute, callback) {
    const group = by(id);
    group.addEventListener("click", (event) => {
      const button = event.target.closest("button");
      if (!button || !button.dataset[attribute]) return;
      for (const other of group.querySelectorAll("button")) {
        other.setAttribute("aria-pressed", String(other === button));
      }
      callback(button.dataset[attribute]);
    });
  }
  switchButtons("map-metrics", "map", updateMap);
  updateMap("ads");

  function bar(label, value, max, display, caption, terracotta = false) {
    const row = element("div", null, "bar-row");
    const heading = element("div", null, "spread");
    heading.append(element("span", label), element("strong", display));
    const track = element("div", null, "bar-track");
    const fill = element("i", null, terracotta ? "terra" : undefined);
    fill.style.setProperty("--extent", Math.min(100, 100 * value / (max || 1)) + "%");
    track.append(fill);
    track.setAttribute("aria-hidden", "true");
    row.append(heading, track);
    if (caption) row.append(element("span", caption, "bar-caption"));
    return row;
  }

  for (const [key, label] of [["population","Население"],["ads","Объявления"],["infrastructure","Инфраструктура OSM"]]) {
    const [part, total] = data.south[key];
    const share = 100 * part / total;
    by("south-bars").append(bar(label, share, 100, format(share, 1) + "%", format(part) + " из " + format(total), key === "ads"));
  }
  const longest = Math.max(...data.access.map((r) => r.km));
  for (const row of data.access) {
    by("access-bars").append(bar(row.name, row.km, longest, format(row.km, 1) + " км"));
  }

  const seriesDefs = {
    grp: ["ВРП в текущих ценах", "млрд ₽", 1000, 1],
    population_end: ["Население на конец года", "тыс. человек", 1, 1],
    grp_volume_index: ["Индекс физического объёма ВРП", "% к предыдущему году", 1, 1],
    unemployment_rate: ["Уровень безработицы", "%", 1, 1],
    deposits_rub_total_start: ["Рублёвые вклады и депозиты", "млрд ₽", 1000, 1],
    household_rub_debt_start: ["Задолженность физических лиц", "млрд ₽", 1000, 1],
    corporate_rub_debt_start: ["Задолженность организаций", "млрд ₽", 1000, 1],
    retail: ["Розничный оборот", "млрд ₽", 1000, 1],
    paid_services: ["Платные услуги", "млрд ₽", 1000, 1],
    fish_catch: ["Вылов водных биоресурсов", "тыс. тонн", 1000, 1],
  };
  const tabConfig = {
    overview: {
      title:"Динамика региона", period:"Росстат · выборочные годы", codes:["grp","population_end","grp_volume_index"],
      stats: () => [
        ["Номинальный ВРП, 2023", billions("grp", 2023), "В текущих ценах"],
        ["Физический объём ВРП, 2023", format(IND("grp_volume_index", 2023), 1)+"%", "К предыдущему году"],
        ["Население, конец 2023 года", format(IND("population_end", 2023), 1)+" тыс.", "Оценка Росстата"],
      ],
      note:"График показывает опубликованные годы. Номинальный ВРП включает изменения цен. Индекс физического объёма публикуется отдельно.",
    },
    finance: {
      title:"Вклады, задолженность и банковская сеть", period:"Остатки на начало года", codes:["deposits_rub_total_start","household_rub_debt_start","corporate_rub_debt_start"],
      stats: () => [
        ["Рублёвые вклады и депозиты", billions("deposits_rub_total_start", 2025), "На 01.01.2025"],
        ["Кредитные организации", format(data.finance.organizations), "Сохранённая таблица Банка России"],
        ["Подразделения", format(data.finance.branches + data.finance.offices), format(data.finance.branches)+" филиала и "+format(data.finance.offices)+" дополнительный офис"],
      ],
      note:"Денежные ряды показывают остатки на дату. Для банковской сети зафиксирована дата получения таблицы Банка России — 09.12.2026.",
    },
    trade: {
      title:"Торговля, рыболовство и туризм", period:"Росстат и Камчатстат", codes:["retail","paid_services","fish_catch"],
      stats: () => [
        ["Розничный оборот, 2024", billions("retail", 2024), "Физический объём: +"+format(IND("retail_volume_index", 2024)-100,1)+"% к 2023"],
        ["Платные услуги, 2024", billions("paid_services", 2024), "Физический объём: +"+format(IND("services_volume_index", 2024)-100,1)+"% к 2023"],
        ["Туристские поездки, 2024", format(data.tourism.trips,1)+" тыс.", "Оценка Камчатстата"],
      ],
      note:"Розница и услуги в рублях показаны в текущих ценах. Вылов измеряется в тоннах. Туристские поездки и число уникальных туристов имеют разные единицы наблюдения.",
    },
  };

  function sidebar(stats) {
    const aside = element("aside", null, "report-sidebar");
    for (const [name, value, note] of stats) {
      const row = element("div",null,"report-stat");
      row.append(element("span",name), element("strong",value), element("small",note));
      aside.append(row);
    }
    return aside;
  }

  function chartTable(lines, title) {
    const details = element("details",null,"chart-table");
    details.append(element("summary","Значения графика"));
    const scroller = element("div",null,"scroll-table");
    const table = element("table");
    const head = element("thead");
    const hrow = element("tr");
    for (const field of ["Год", title, "Таблица и страница PDF"]) {
      const th = element("th", field);
      th.scope = "col";
      hrow.append(th);
    }
    head.append(hrow);
    const body = element("tbody");
    for (const [year, value, provenance] of lines) {
      const row = element("tr");
      row.append(element("td",year), element("td",value), element("td",provenance));
      body.append(row);
    }
    table.append(head,body);
    scroller.append(table);
    details.append(scroller);
    return details;
  }

  function seriesChart(code, target) {
    const [label, unit, factor, digits] = seriesDefs[code];
    const list = data.indicators.filter((r) => r.code === code).sort((a,b) => a.year-b.year);
    if (!list.length) {
      target.replaceChildren(element("p","В выгрузке нет значений для этого показателя."));
      return;
    }
    const values = list.map((r)=>r.value/factor);
    const minYear = list[0].year, maxYear = list.at(-1).year;
    const minValue = Math.min(...values), maxValue = Math.max(...values);
    const span = maxValue-minValue || maxValue*.12 || 1;
    const min = Math.max(0, minValue-span*.2);
    const max = maxValue+span*.23;
    const x = (year) => 70 + 520 * (year-minYear) / (maxYear-minYear || 1);
    const y = (value) => 209 - (value-min)/(max-min)*160;
    const svg = graphic("svg",{viewBox:"0 0 620 248",role:"group","aria-label":label});
    const meta = element("p", null, "chart-meta");
    meta.setAttribute("aria-live","polite");
    const show = (r) => { meta.textContent = r.year+" · "+format(r.value/factor,digits)+" "+unit+" · табл. "+r.table+", стр. "+r.page+" PDF"; };
    for (let i=0;i<5;i++) {
      const value = min + (max-min)*i/4;
      svg.append(graphic("line",{x1:70,x2:590,y1:y(value),y2:y(value),stroke:"#dce7e2"}));
      svg.append(graphic("text",{x:62,y:y(value)+5,"text-anchor":"end",class:"chart-label"},format(value,value<10?1:0)));
    }
    svg.append(graphic("text",{x:69,y:27,class:"chart-label"},unit));
    svg.append(graphic("polyline",{
      points:list.map((r)=>x(r.year)+","+y(r.value/factor)).join(" "),
      stroke:"#205e55","stroke-width":3,fill:"none","stroke-linecap":"round","stroke-linejoin":"round",
    }));
    for (const r of list) {
      const point = graphic("circle",{cx:x(r.year),cy:y(r.value/factor),r:5.7,fill:"#205e55",stroke:"#fff","stroke-width":1.5,
        class:"point",tabindex:0,"aria-label":r.year+": "+format(r.value/factor,digits)+" "+unit});
      point.addEventListener("pointerenter",()=>show(r));
      point.addEventListener("focus",()=>show(r));
      svg.append(point);
      svg.append(graphic("text",{x:x(r.year),y:232,"text-anchor":"middle",class:"chart-label"},r.year));
    }
    show(list.at(-1));
    const table = chartTable(list.map((r)=>[r.year,format(r.value/factor,digits),"Табл. "+r.table+", с. "+r.page]),unit);
    target.replaceChildren(svg,meta,table);
  }

  function seriesPanel(config) {
    const top = element("div",null,"report-top");
    const caption = element("div");
    caption.append(element("p",config.period,"eyebrow"),element("h3",config.title));
    const picker = element("label",null,"picker");
    picker.append(element("span","Показатель графика","sr-only"));
    const dropdown = element("select");
    dropdown.setAttribute("aria-label","Показатель графика");
    for (const code of config.codes) {
      const option = element("option",seriesDefs[code][0]);
      option.value = code;
      dropdown.append(option);
    }
    picker.append(dropdown);
    top.append(caption,picker);
    const stack = element("div",null,"report-stack");
    const figure = element("div",null,"figure-panel");
    stack.append(figure,sidebar(config.stats()));
    seriesChart(config.codes[0],figure);
    dropdown.addEventListener("change",()=>seriesChart(dropdown.value,figure));
    return [top,stack,element("p",config.note,"annotation")];
  }

  function laborPanel() {
    const top = element("div",null,"report-top");
    const caption = element("div");
    caption.append(element("p","Работа России · 07.12.2026","eyebrow"),element("h3","Профиль заявленной потребности"));
    const buttons = element("div",null,"segments");
    buttons.setAttribute("role","group");
    buttons.setAttribute("aria-label","Единица счёта");
    const bars = element("div",null,"bars");
    for (const [key,label] of [["ads","Объявления"],["places","Заявленные места"]]) {
      const button = element("button",label);
      button.type = "button";
      button.setAttribute("aria-pressed",String(key==="ads"));
      button.addEventListener("click",()=>{
        for (const other of buttons.children) other.setAttribute("aria-pressed",String(other===button));
        show(key);
      });
      buttons.append(button);
    }
    function show(key) {
      const topSix = [...data.categories].sort((a,b)=>(b[key]??0)-(a[key]??0)).slice(0,6);
      bars.replaceChildren(...topSix.map((r)=>bar(r.name,r[key],topSix[0][key],format(r[key]),null,key==="places")));
    }
    show("ads");
    top.append(caption,buttons);
    const stack = element("div",null,"report-stack");
    stack.append(bars,sidebar([
      ["Объявления / заявленные места",format(data.labor.ads)+" / "+format(data.labor.places),"Отобранный снимок «Работы России»"],
      ["Нижняя граница оплаты",format(data.labor.median)+" ₽","Медиана. Квартили "+format(data.labor.q1)+"–"+format(data.labor.q3)+" ₽"],
      ["Доля 10 крупнейших работодателей",format(data.labor.cr10,1)+"%","По объявлениям с ИНН"],
    ]));
    return [top,stack,element("p","Заявленные места суммируются по объявлениям. Оплата — нижняя граница предложения. Период начисления и статус налогообложения раскрыты неполно.","annotation")];
  }

  function sectorPanel() {
    const top = element("div");
    top.append(element("p","Росстат и Банк России · 2024","eyebrow"),element("h3","Структура ВДС и занятости"));
    const barList = element("div",null,"bars");
    for (const name of ["Первичный","Вторичный","Третичный"]) {
      const row = data.sectors.find((s)=>s.name===name);
      const group = element("div",null,"bars");
      group.style.margin = "0 0 5px";
      group.append(element("strong",name+" сектор"),
        bar("ВДС",row.gva,100,format(row.gva,1)+"%"),
        bar("Занятость",row.employment,100,format(row.employment,1)+"%",null,true));
      barList.append(group);
    }
    const primary = data.sectors.find((r)=>r.name==="Первичный");
    const stack = element("div",null,"report-stack");
    stack.append(barList,sidebar([
      ["Отношение долей первичного сектора",format(primary.gva/primary.employment,2),"Доля ВДС / доля занятости"],
      ["Субъекты малого и среднего бизнеса",format(data.fns.smes),"ФНС · 10.11.2026"],
    ]));
    return [top,stack,element("p","ВДС — валовая добавленная стоимость. На отношение долей влияют цены и состав отраслей. Доля занятости округлена независимо по секторам.","annotation")];
  }

  function updateEconomy(key) {
    const items = key === "labor" ? laborPanel() : key === "sectors" ? sectorPanel() : seriesPanel(tabConfig[key]);
    by("economy-content").replaceChildren(...items);
  }
  switchButtons("economy-tabs","economy",updateEconomy);
  updateEconomy("overview");
})();
