@echo off
chcp 65001 >nul
cd /d "%~dp0"
title FM 2027 Online - Sunucu
where python >nul 2>nul
if errorlevel 1 (
  echo Python 3.11 veya uzeri kurulu degil. https://www.python.org/downloads/ adresinden kur; kurulumda "Add Python to PATH" kutusunu isaretle.
  pause & exit /b 1
)
if not exist .venv (
  echo Ilk kurulum: sanal ortam olusturuluyor...
  python -m venv .venv || (echo venv olusturulamadi & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
echo Paketler kontrol ediliyor (ilk seferde 1-2 dakika surebilir)...
pip install -q -r requirements.txt || (echo Paket kurulumu basarisiz & pause & exit /b 1)
if not exist .secret (
  powershell -NoProfile -Command "[guid]::NewGuid().ToString('N')+[guid]::NewGuid().ToString('N')" > .secret
)
set /p FM_SECRET_KEY=<.secret
echo.
echo Tarayicida ac: http://127.0.0.1:8000
echo Telefon (ayni Wi-Fi): http://BILGISAYAR-IP:8000   (IP icin: ipconfig, "IPv4 Adresi")
echo Durdurmak icin bu pencereyi ve "FM Zamanlayici" penceresini kapat.
echo.
start "FM Zamanlayici" cmd /k "call .venv\Scripts\activate.bat && python -m app.worker"
start "" http://127.0.0.1:8000
uvicorn app.main:app --host 0.0.0.0 --port 8000
pause
