# QuantWatch (QW-edition) &QuantWaveTech — 03/07 т1

Десктоп-дашборд на базе форка ActivityWatch, оформленный под бренд QuantWave. Сборка на тесты.

## Состав
- `index.html` — главный дашборд Activity (QUANTWATCH). Инструменты в шапке: Stopwatch, Timer, Alarm, US Market countdown. Панель Focus Lock (мягкий режим по умолчанию, ENFORCE off), кнопки Engage lock / Coffee time / Spotify / Smart Home. Под-вкладки Summary / Window / Browser / Editor.
- `app-icons.html` — страница фирменных иконок (QWT App Icons).
- `support.js` — runtime (обработка шаблонов). Обязателен рядом с html.

## Запуск (локально)
Нужен http-сервер (не открывать через file:// — не подхватит support.js):
```
cd qw-app
python3 -m http.server 8901 --bind 127.0.0.1
```
Открыть в браузере: http://127.0.0.1:8901/index.html

Интернет нужен только для шрифтов (JetBrains Mono, IBM Plex Sans с Google Fonts).

## Статус
- Фронтенд рабочий, инструменты интерактивны (секундомер/таймер проверены).
- Данные пока демонстрационные (из макета). Подключение к живому трекингу ActivityWatch (aw-server) — следующий этап.

## Известное
- Логика Focus Lock (kiosk-блокировка ОС + аварийный код) и реальные интеграции (Spotify collab, Smart Home, US-market праздничный календарь) — на стороне бэкенда/кода, в этой сборке только UI.
