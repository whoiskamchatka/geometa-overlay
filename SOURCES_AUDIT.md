# Аудит источников мет и данных

Проверено 2026-12-05: `robots.txt` скачан с каждого сайта, условия использования и лицензии
прочитаны на самих сайтах, у GitHub-репозиториев проверены файлы `LICENSE` через GitHub API.
Это не юридическая консультация.

## Модель распространения

В репозитории — только код и адаптеры (парсеры). Данные каждый пользователь скачивает себе
сам, на свой компьютер, для личного некоммерческого использования. Это сильно снижает
риск, но не отменяет условия сайтов: парсер обязан их соблюдать (правила ниже).

## Как присвоен статус

- 🟢 **Делаем, включено по умолчанию.** Открытая лицензия прямо разрешает копирование и
  переработку, `robots.txt` не запрещает.
- 🟡 **Опционально, выключено по умолчанию.** Лицензии нет, но `robots.txt` пускает и
  условия не запрещают. Включается вручную, с предупреждением; параллельно просим
  разрешения у авторов.
- 🔴 **Не делаем.** Условия запрещают сбор, лицензия запрещает использование/распространение,
  сайт мёртв/недоступен, или это картинки Google Street View.

## Главная находка: Plonk It — CC BY-NC-SA 4.0

На странице https://www.plonkit.net/guide прямо указано:
«CC BY-NC-SA 4.0: Creative Commons Attribution-Noncommercial-ShareAlike».
То же подтверждают ru.plonkit.org, Cartometa и geoguessr-hints. По той же лицензии
опубликованы RMRG, Cartometa и geoguessr-hints, а carmeta — по CC BY-NC 4.0.

Что разрешает CC BY-NC-SA 4.0: копировать, распространять, перерабатывать — **некоммерчески**,
**с указанием автора**, производные данные — **под той же лицензией**.

Последствия для проекта:
- Проект с этими данными должен оставаться некоммерческим (никакой платной версии на их
  основе).
- Код может оставаться под MIT; данные и всё, что из них сделано (например,
  `features.json`), если распространяется — только под CC BY-NC-SA 4.0 с указанием источника.
- В оверлее и в README — подпись источника меты («Plonk It, CC BY-NC-SA 4.0»).
- Лицензия даже позволяет приложить готовый пакет мет к релизу. Всё равно вежливо
  написать Plonk It: в их `robots.txt` стоит сигнал `ai-train=no, use=reference`
  (обучение моделей запрещено; мы не обучаем, а подаём меты модели как справку со ссылкой
  на источник — это ближе к `use=reference`).

## Plonk It vs geometas — замер

Число пунктов в гайде Plonk It против числа мет geometas по той же стране
(2026-12-05). У каждого пункта Plonk It — текст и картинка.

| Страна | Plonk It | geometas |
|---|---|---|
| США | 195 | 2 |
| Бразилия | 117 | 11 |
| Япония | 86 | 10 |
| Индонезия | 64 | 9 |
| Кения | 43 | 3 |
| Польша | 38 | 7 |

Всего в geometas — 556 мет на 104 страны. У Plonk It в каждом гайде есть отдельный
раздел «региональные подсказки» (штаты, воеводства, префектуры) — именно то, что нужно
для уровня `city`. Берём оба: Plonk It — основной, geometas — дополнительный.

## 1. Сайты с метами

| Источник | Статус | Лицензия / условия | robots.txt | Как забирать | Что даёт |
|---|---|---|---|---|---|
| **Plonk It** plonkit.net | 🟢 основной | CC BY-NC-SA 4.0 (на сайте). В 5–100 раз больше мет на страну, чем geometas (замер ниже) | `*`: Allow / + сигнал `ai-train=no, use=reference`; в конце файла второй блок `*`: Disallow / — правила одинаковой длины, по RFC 9309 побеждает Allow, но намерение двусмысленно | Каждая страница гайда содержит готовый JSON в `<script id="__PRELOADED_DATA__">` (шаги, пункты, картинки, ссылки на документы сообщества). ~140 страниц, 1 запрос на страну | Главный источник: меты по ~140 странам и регионам, включая региональные |
| **RMRG** rmrg.me | 🟢 | «Guides licensed under CC BY-NC-SA 4.0» | Пускает (закрыты только /editor/, /bot-api/) | Статический HTML (Astro), sitemap.xml | Очень глубокие региональные меты, 13 стран, ~1 700 пунктов |
| **Cartometa** cartometa.com | 🟢 (картинки — только в локальный кэш) | Текст © Plonk It, CC BY-NC-SA 4.0; car-меты — carmeta, CC BY-NC 4.0; свои контуры — CC BY-NC-SA 4.0; картинки — «Imagery © Google» | Только преамбула content-signals, правил нет — не запрещает | Статические JSON: `data/manifest.json` → файлы данных | Меты, привязанные к областям на карте — готовые региональные полигоны |
| **geometas.com** | 🟡, но включён | Лицензии нет; сам сайт пишет, что контент импортирован из Plonk It и The Digital Labyrinth; общие условия PaulPlay — «personal, non-commercial» (личное использование пользователем им соответствует) | Пускает /metas/ | Уже есть `scraper.py` | 556 мет, ~5 на страну, у каждой фото и категория. Дополнительный источник к Plonk It, дубли убираются при слиянии |
| **Geomastr** geomastr.com | 🟡 (сильный) | Только «2023© Geomastr.com»; `llms.txt`: «Citations are welcome» | Явно пускает ИИ-ботов (GPTBot, ClaudeBot…), закрыт /tools/ | HTML + sitemap | Факты по странам: телефонные коды, домены, номера, знаки, болларды |
| **meta.ccmdi.com** | 🟡 | Лицензии нет; энциклопедия с правками через GitHub | `ai-train=no, use=reference`, ИИ-боты закрыты, `*` пускает | Есть функция «Download» метов — формат не описан | Меты с регионами (GeoJSON / MMA) — написать авторам: ccmdi.dev@gmail.com |
| **GeoTips** geotips.net | 🟡 | «Copyright © 2026 GeoTips», без лицензии | Пускает | HTML (WordPress) | Заметки по странам; ценность ниже |
| **GeoCapy** geocapy.com | 🟡 | Ничего не указано; автор кредитует чужие данные по имени | robots.txt нет (404) | HTML | Телефонные коды, покрытие по машинам; маленький |
| **Learnable Meta** learnablemeta.com | 🟡 | Код — AGPL-3.0; тексты частично из Plonk It; лицензии на контент нет; ~140 авторов карт | Пускает | Есть API для userscript, но не документирован для сторонних | Спросить авторов (Discord) |
| **GeoHints** geohints.com | 🔴 пока | Лицензии нет; `ai-train=no, use=reference`, закрыт ClaudeBot и др. | `*` пускает | — | Визуальные каталоги. Только с разрешения (Discord) |
| **MetaSpotter** metaspotter.com | 🔴 | Условия прямо запрещают «Copy, scrape or redistribute the content in bulk» | Пускает, но условия сильнее | — | — |
| **Scribble Maps** (гайд по растительности) | 🔴 | Условия запрещают роботов и data mining | — | Открыть вручную в браузере | — |
| **Plonk It Discord** | 🔴 | Условия Discord запрещают сбор сообщений ботами | — | — | — |
| **ru.plonkit.org** | — | Перевод Plonk It, CC BY-NC-SA 4.0 | Пускает | — | Дубль Plonk It, не нужен |
| **Regionguessing Meta Library** | 🟡 по документам | Таблица ссылок на документы разных авторов, у каждого свои права | — | Ссылки приходят из `communityDocs` в JSON Plonk It | Только ссылки + метаданные; текст документа — если у него открытая лицензия |

## 2. GitHub

| Репозиторий | Статус | Лицензия | Комментарий |
|---|---|---|---|
| **iggedi-ig-ig/carmeta** | 🟢 | CC BY-NC 4.0 | JSON с метами машин Google по регионам, ~320 МБ; активен |
| **derNamenloseDaniel/geoguessr-hints** (бывш. danielzaiser91) | 🟢 | CC BY-NC-SA 4.0 | `data/<страна>.json`, у каждой подсказки уровень (country/region/state/city); выжимка из Plonk It — дубль, но готовая структура |
| **ArjunnBhatnagar/pinpoint** | 🟡 только идеи | MIT | Похожий проект (Gemini, OCR, многоэтапный разбор) — смотреть архитектуру; его парсер GeoHints не используем |
| **likeon/geometa** (Learnable Meta) | 🟡 | AGPL-3.0 | Не копировать код — заразит проект AGPL; смотреть формат данных |
| **lukas-hzb/better_metas** | 🔴 | Проприетарная source-available лицензия | Не трогать |
| **Samecho/GeoGuessr** | 🔴 данные | MIT код; данные — из закрытого туториала, разрешение только автору проекта | Данные не брать |
| **ObsidianArmor1/meta-map** | 🔴 | Нет лицензии; 2 млн панорам Street View | Нет лицензии + картинки Google |
| **dingyiyi0226/geoguessr-note** | 🔴 | Нет лицензии | Только читать |
| **itisem/geoguessr-map-difficulty** | 🔴 | Нет лицензии, заброшен с 2023 | Скачивает тайлы Google |
| **ccmdi/meta** | — | — | Пустой репозиторий |
| **fabiancelier/geoguessr-tips** | — | — | Не существует (404) |

## 3. Номера, знаки, письменности

| Источник | Статус | Комментарий |
|---|---|---|
| worldlicenseplates.com | 🔴 | Недоступен (ошибка сертификата) |
| francoplaque.fr | 🔴 | Недоступен (ошибка сертификата) |
| plateshack.com | 🔴 | «If you want to use an image, please ask first»; не обновлялся с 2007 |
| roadtrafficsigns.com | 🔴 | Магазин табличек в США; условия запрещают производные работы; не по теме |
| roadsignmath.com | 🔴 | Домен продаётся |
| omniglot.com | 🔴 | Отвечает 403; `ai-train=no` |
| **Замена** | 🟢 | Номера и знаки — Википедия / Wikimedia Commons (CC BY-SA, лицензия у каждого файла своя); телефонные коды — **libphonenumber** от Google (Apache-2.0) вместо ITU; письменности — Unicode CLDR / Wikidata |

## 4. Открытые географические данные

| Источник | Статус | Лицензия | Зачем нам |
|---|---|---|---|
| **Natural Earth** | 🟢 | Public domain | Страны и регионы (admin-1) на карте — уже используем |
| **geoBoundaries** (gbOpen) | 🟢 | CC BY 4.0 / ODbL, ссылка на geoBoundaries обязательна | Точные границы регионов вместо GADM |
| **GADM** | 🟡 | Только некоммерческое, распространять нельзя без разрешения | Пользователь может скачать сам; по умолчанию — geoBoundaries |
| **Wikidata** | 🟢 | CC0 | Факты: коды регионов на номерах, нумерация дорог, домены, языки |
| **GeoNames** | 🟢 | CC BY; веб-сервис — 10 000 кредитов в день на пользователя | Города и посёлки; лучше выгрузки, чем API |
| **OpenStreetMap** через Geofabrik | 🟢 | ODbL, указывать «© OpenStreetMap contributors» | Дороги — притягивать точку к дороге |
| **Overture Maps** | 🟢 | ODbL для дорог/границ; места — смешанные открытые лицензии | Альтернатива OSM для дорог и населённых пунктов |
| **Overpass API** | 🟡 | Основной сервер — только для сообщества OSM, коммерческое запрещено | Мелкие запросы ок; массово — Geofabrik |
| **Nominatim** | 🟢 с правилами | Максимум 1 запрос/с, свой User-Agent, кэш, без массовых запросов; политика: https://operations.osmfoundation.org/policies/nominatim/ | Адрес по точке — 1 запрос на F8 укладывается |
| **ESA WorldCover** | 🟢 | CC BY 4.0 | Тип земного покрова — приор для региона |
| **RESOLVE Ecoregions 2017** | 🟢 | CC BY 4.0 | Экорегионы — сверка «растительность → регион» |
| **SoilGrids** | 🟢 | CC BY 4.0 (REST API сейчас на паузе — только файлы) | Цвет почвы → регион |
| **WorldClim** | 🟡 | Только некоммерческое, распространять нельзя | Пользователь качает сам; или найти открытую карту климата |
| **World Flora Online** | 🟢 | CC0 (таксономия) | Мало пользы для нас |
| **Pl@ntNet API** | 🟢 опция | Бесплатно 500 определений в день, нужен ключ | Идея: определить растение на скриншоте → сузить регион |
| **Mapillary** | 🟢 позже | Снимки CC BY-SA, нужен токен, нельзя просто перераспространять | Эталонные фото регионов (не Google) |
| **OpenInfraMap** | 🟢 | Данные — OSM (ODbL) | Брать из OSM напрямую |
| **OpenTopography** | 🟡 | Ключ личный, встраивать в продукт нельзя | Не нужен на этом этапе |
| **Copernicus** | 🟢 | Sentinel — свободно | Избыточно для нас |
| **Global Forest Watch** | 🟡 | У каждого набора своя лицензия, нужен ключ | Избыточно |
| **GBIF, iNaturalist, POWO, FAOSTAT, CHELSA, KartaView** | ❔ | Страницы условий не открылись (403 / пустая страница) — не проверено | Низкий приоритет, проверить позже |
| **Bellingcat Toolkit, OSINT Framework** | — | Каталоги ссылок, не данные | Не нужны |
| **Google Street View** напрямую | 🔴 | Условия Google запрещают массово скачивать снимки с их сервисов | С самого Google не качаем. Скриншоты с сайтов мет — качаются в локальный кэш пользователя, но не распространяются |

## 5. Правила для каждого адаптера

1. Проверять `robots.txt` (`urllib.robotparser`) перед каждым сайтом; запрещено — не ходить.
2. Пауза между запросами: 1–3 с на домен, один поток на домен.
3. Честный User-Agent со ссылкой на репозиторий проекта.
4. Кэш на диске + `ETag`/`Last-Modified`; повторный запуск качает только изменения.
5. Никакого обхода Cloudflare, CAPTCHA, логинов и платного доступа.
6. У каждой записи: источник, URL, автор, лицензия, дата загрузки, хэш содержимого.
7. Картинки с сайтов мет (Plonk It, geometas, RMRG, Cartometa…) парсер скачивает в
   локальный кэш пользователя — для эталонных фото и разбора. Многие из них — скриншоты
   Street View: для личного локального использования это низкий риск; запрещено только
   распространять их (класть в репозиторий, релизы, пакеты мет).
8. Всё скачанное — в папку пользователя, не в репозиторий (`.gitignore`).
9. Источники 🟡 выключены по умолчанию и включаются флагом с предупреждением.

## 6. Порядок работ

1. **Сразу:** адаптер Plonk It (JSON из страницы) — основной источник; geometas — уже есть,
   остаётся дополнительным; RMRG; Cartometa (JSON + полигоны); carmeta (GitHub);
   geoguessr-hints (GitHub). Картинки — в локальный кэш; дубли между источниками
   склеиваются.
2. **Открытые факты:** Natural Earth admin-1 + geoBoundaries, Wikidata, libphonenumber,
   GeoNames.
3. **Для точки на карте:** OSM-дороги (Geofabrik), Nominatim для адреса.
4. **Опционально:** Geomastr, geometas, GeoTips, GeoCapy, meta.ccmdi.com.
5. **Написать авторам:** Plonk It (вежливое уведомление), GeoHints, Learnable Meta,
   meta.ccmdi.com — попросить разрешения или открытую лицензию на данные.

## Источники проверки

- Plonk It: https://www.plonkit.net/guide (лицензия на странице), https://www.plonkit.net/robots.txt
- RMRG: https://rmrg.me/ (футер), https://rmrg.me/robots.txt
- Cartometa: https://www.cartometa.com/ , https://www.cartometa.com/licence.html
- geometas: https://geometas.com/ ; PaulPlay: https://openguessr.com/legal , https://paulplay.studio/terms-of-use
- Geomastr: https://geomastr.com/llms.txt , https://geomastr.com/robots.txt
- meta.ccmdi.com: https://meta.ccmdi.com/about , https://meta.ccmdi.com/about/contributing
- GeoTips: https://geotips.net/ ; GeoCapy: https://geocapy.com/
- Learnable Meta: https://learnablemeta.com/about , https://github.com/likeon/geometa
- GeoHints: https://geohints.com/faq , https://geohints.com/robots.txt
- MetaSpotter: https://metaspotter.com/terms
- Scribble Maps: https://www.scribblemaps.com/terms
- GitHub: https://github.com/iggedi-ig-ig/carmeta , https://github.com/derNamenloseDaniel/geoguessr-hints ,
  https://github.com/ArjunnBhatnagar/pinpoint , https://github.com/lukas-hzb/better_metas ,
  https://github.com/Samecho/GeoGuessr , https://github.com/ObsidianArmor1/meta-map
- plateshack: https://www.plateshack.com/ ; roadtrafficsigns: https://www.roadtrafficsigns.com/terms
- OpenInfraMap: https://openinframap.org/copyright
- WorldClim: https://www.worldclim.org/about.html ; GADM: https://gadm.org/license.html ;
  geoBoundaries: https://www.geoboundaries.org/ ; SoilGrids: https://www.isric.org/explore/soilgrids/ ;
  ESA WorldCover: https://esa-worldcover.org/en/data-access ; RESOLVE: https://ecoregions.appspot.com/
- World Flora Online: https://www.worldfloraonline.org/termsOfUse ; Pl@ntNet: https://my.plantnet.org/
- Overture: https://docs.overturemaps.org/attribution/ ; Mapillary: https://www.mapillary.com/terms ;
  Overpass: https://wiki.openstreetmap.org/wiki/Overpass_API ; Geofabrik: https://download.geofabrik.de/ ;
  Nominatim: https://operations.osmfoundation.org/policies/nominatim/ ; GeoNames: https://www.geonames.org/export/ ;
  OpenTopography: https://opentopography.org/usageterms ; Copernicus: https://dataspace.copernicus.eu/terms-and-conditions ;
  Global Forest Watch: https://globalnaturewatch.org/terms/
