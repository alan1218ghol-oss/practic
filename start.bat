@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
docker info >nul 2>&1
if errorlevel 1 (
    echo Запустите Docker Desktop и дождитесь его готовности.
    echo Если Docker не установлен, откройте https://www.docker.com/products/docker-desktop/
    echo В README.md также описан запуск через Python и LibreOffice.
    pause
    exit /b 1
)
echo Запускаем конвертер. Первая сборка займёт несколько минут.
docker compose up --build --detach --wait
if errorlevel 1 (
    echo Не удалось запустить контейнер. Проверьте сообщения выше и доступность порта 3001.
    pause
    exit /b 1
)
start "" "http://127.0.0.1:3001/"
echo Для остановки сервиса запустите stop.bat.
timeout /t 4 >nul
