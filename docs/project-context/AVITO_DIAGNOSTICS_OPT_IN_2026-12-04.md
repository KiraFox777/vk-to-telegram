# Avito page diagnostics — opt-in

Дата: 2026-12-04.

## Поведение по умолчанию

Обычная загрузка объявления не записывает HTML страницы или screenshot на диск. В частности, парсер не создаёт `avito_page.html` и `avito_page.png` в корне проекта.

## Явное включение

Для локальной диагностики должны быть заданы обе переменные окружения:

- `AVITO_SAVE_PAGE_DIAGNOSTICS=1` — разрешает сохранение. Допустимые значения: `1`, `true`, `yes`, `on` (без учёта регистра).
- `AVITO_DIAGNOSTICS_DIR` — непустой путь к локальной директории, в которой будут созданы файлы.

Пример PowerShell для текущего окна:

```powershell
$env:AVITO_SAVE_PAGE_DIAGNOSTICS = "1"
$env:AVITO_DIAGNOSTICS_DIR = "D:\БОТ\AvitoDiagnostics"
```

После завершения диагностики выключить флаг:

```powershell
Remove-Item Env:AVITO_SAVE_PAGE_DIAGNOSTICS
Remove-Item Env:AVITO_DIAGNOSTICS_DIR
```

Если задан только один параметр, файлы не сохраняются. Каталог создаётся автоматически только после того, как оба параметра прошли проверку.

## Границы изменений

- Сохранение выполняется только после успешной загрузки страницы.
- Имена файлов остаются `avito_page.html` и `avito_page.png`, но теперь находятся только в явно указанной директории.
- CAPTCHA handling, ожидание готовности страницы, navigation, visible Chrome и persistent profile не меняются.
- `resolve_avito_chrome_profile()` остаётся единственным источником выбора Avito user-data profile; диагностические настройки не могут изменить профиль.
- Не включать эту опцию в постоянную конфигурацию Worker без отдельного решения. HTML может содержать URL, контакты и персональные данные объявления; не коммитить и не публиковать эти файлы.

## Проверки

Добавлены mock-based tests: default-off, неполная конфигурация и запись HTML/screenshot только в заданную директорию. Они не запускают Chrome, Playwright browser, Avito, Worker или внешние API.
