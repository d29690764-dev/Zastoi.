# Презентация «Эпоха застоя в СССР (1964–1985)»

19 слайдов, ~65 реальных фотографий с Wikimedia Commons, атрибуция в подвале слайдов
и в файле `SOURCES.md`. Тезисы — на слайдах, подробности — в заметках докладчика.

## Получить PowerPoint через GitHub
1. Загрузите все файлы репозитория (включая `.github/workflows/build.yml`).
2. Вкладка **Actions** → workflow **Build PPTX** (запускается сам при push, либо **Run workflow**).
3. После зелёной галочки откройте запуск → раздел **Artifacts** → скачайте `zastoi-pptx`.
   Внутри — `Zastoi_SSSR_1964_1985.pptx` и `SOURCES.md`.

## Локально
```bash
pip install -r requirements.txt
python build_pptx.py
