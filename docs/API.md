# Смена — работа с REST API

Запустите `docker compose up --build --detach --wait` из корня проекта. По умолчанию адрес сервера — `http://127.0.0.1:3001`. Запросы можно выполнить прямо в [Swagger UI](http://127.0.0.1:3001/docs) или импортировать [схему OpenAPI](openapi.json) в свой HTTP-клиент.

## Первый запрос в PowerShell

Этот пример загружает [документ с маршрутом](../examples/route.docx) и сохраняет полученный PDF в текущую папку.

```powershell
$base = "http://127.0.0.1:3001"
$result = curl.exe -fsS -F "file=@examples/route.docx" -F "format=pdf" "$base/api/convert" | ConvertFrom-Json
curl.exe -fsS "$base$($result.download_url)" -o route.pdf
```

Сервис принимает `multipart/form-data` с именем файла и расширением. Загрузка и конвертация проходят за один запрос. При успехе сервер возвращает `201 Created` и JSON с данными готового файла.

```json
{
  "id": "a39e8b645e7b4587b3f3f9e13eaafef8",
  "filename": "route.pdf",
  "format": "pdf",
  "size_bytes": 127955,
  "download_url": "/api/files/a39e8b645e7b4587b3f3f9e13eaafef8",
  "expires_at": "2026-12-22T11:34:06.503478Z"
}
```

Для скачивания добавьте `download_url` из своего ответа к адресу сервера. Тот же путь есть в заголовке `Location`. Адрес из примера относится к завершённой проверке. [Сохранённый PDF](../examples/results/route.pdf) доступен в репозитории.

Запрос `GET` по этому пути возвращает `200 OK` и байты файла. Заголовок `Content-Type` указывает формат, `Content-Disposition` содержит имя файла. Ссылку можно использовать несколько раз до `expires_at`. Время указано в UTC, срок хранения по умолчанию — один час.

## Операции

| Метод и путь | Что передать | Результат |
| --- | --- | --- |
| `POST /api/convert` | Поля `file` и `format` | Один файл в выбранном формате |
| `POST /api/batch` | От 1 до 10 полей `files` и один `format` | ZIP с результатами |
| `POST /api/merge` | От 2 до 10 полей `files` с PDF без пароля | PDF в порядке загрузки |
| `GET /api/files/{file_id}` | Значение `id` в конце пути | Содержимое файла |
| `GET /api/health` | Без параметров | Доступность сервиса, LibreOffice и срок хранения |

Для DOCX выберите `format=pdf`. Изображения можно преобразовывать между PNG, JPEG и WebP. Укажите другой формат без точки, например `format=jpeg`. Значения `jpg` и `jpeg` равнозначны. Для пакета выберите формат, подходящий каждому исходнику. Если один из файлов повреждён, сервис укажет его номер и отклонит весь пакет.

На один файл отведено 20 МиБ, на весь запрос с полями формы — 50 МиБ. Поддерживаются статичные изображения до 20 млн пикселей. При объединении PDF действует ограничение в 300 страниц.

## Примеры для PowerShell

Команды используют переменную `$base` из первого примера. Для Bash задайте `base=http://127.0.0.1:3001` и замените `curl.exe` на `curl`.

```powershell
# PNG в JPEG и обратное преобразование
curl.exe -sS -F "file=@examples/lake.png" -F "format=jpeg" "$base/api/convert"
curl.exe -sS -F "file=@examples/results/lake.jpeg" -F "format=png" "$base/api/convert"

# Два изображения в WebP
curl.exe -sS -F "files=@examples/lake.png" -F "files=@examples/lake.jpg" -F "format=webp" "$base/api/batch"

# Маршрут и список вещей в одном PDF
curl.exe -sS -F "files=@examples/results/route.pdf" -F "files=@examples/checklist.pdf" "$base/api/merge"

# Проверка сервиса
curl.exe -sS "$base/api/health"
```

У всех трёх операций POST одинаковая структура ответа. Полные ответы записаны в [журнале контрольного запуска](../examples/results/responses.json).

| Что проверили | Файл для скачивания | Размер, байт |
| --- | --- | ---: |
| PNG → JPEG | [lake.jpeg](../examples/results/lake.jpeg) | 78 736 |
| JPEG → PNG | [lake.png](../examples/results/restored.png), сохранён как `restored.png` | 304 728 |
| Пакет WebP | [batch.zip](../examples/results/batch.zip) с двумя изображениями | 78 108 |
| Объединение PDF | [merged.pdf](../examples/results/merged.pdf) из двух страниц | 269 815 |

Запрос `GET /api/health` вернул `200 OK`. Если значение `docx_available` равно `false`, для обработки DOCX нужно установить LibreOffice Writer.

```json
{"status":"ok","docx_available":true,"ttl_seconds":3600}
```

## Обработка ошибок

Для проверки отправьте текстовый файл вместо документа Word.

```powershell
curl.exe -i -F "file=@examples/unsupported.txt" -F "format=pdf" "$base/api/convert"
```

Сервер вернёт `415 Unsupported Media Type`. Клиент может проверить поле `code` и показать пользователю `message`.

```json
{
  "code": "unsupported_input",
  "message": "Формат не поддерживается. Выберите DOCX, PNG, JPEG или WebP."
}
```

| HTTP | Что проверить |
| --- | --- |
| 400 | Заполнены ли поля, подходит ли выходной формат, достаточно ли файлов |
| 404 | Верны ли идентификатор и адрес, действует ли ссылка |
| 413 | Размер, количество файлов, разрешение изображения или число страниц |
| 415 | Поддерживается ли тип файла, соответствует ли он расширению |
| 422 | Открывается ли файл, нет ли защиты паролем |
| 500 | Журнал сервера, доступный по команде `docker compose logs converter` |
| 503 | Доступен ли Writer и нет ли двух одновременных заданий |
| 504 | Укладывается ли обработка одного DOCX в 60 секунд |

Повторить все примеры можно командой `python scripts/demo.py` после установки [зависимостей для тестов](../README.md). Сценарий сохраняет результаты в `demo-output/`.
