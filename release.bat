@echo off
rem Uso: release.bat 1.1.0
rem Sube la version, compila el .exe aqui, publica la Release de Windows y GitHub anade la de Mac despues (workflow Mac).
if "%1"=="" (echo Uso: release.bat X.Y.Z & exit /b 1)
cd /d "%~dp0"
"%~dp0.venv\Scripts\python" -c "import re;p='update.py';s=open(p,encoding='utf-8').read();open(p,'w',encoding='utf-8').write(re.sub(r'VERSION = \"[\d.]+\"','VERSION = \"%1\"',s,count=1))" || exit /b 1
set PY=%~dp0.venv\Scripts\python
%PY% test_sources.py && %PY% test_proxy.py && %PY% test_update.py && %PY% test_app.py && %PY% test_descargas_yt.py || exit /b 1
.venv\Scripts\python -m pip install -q pyinstaller pillow || exit /b 1
.venv\Scripts\python -m PyInstaller --noconfirm AnimeR.spec || exit /b 1
start /wait "" dist\AnimeR.exe --comprobar || (echo El .exe no pasa la comprobacion: mira %TEMP%\animer-comprobar.log & exit /b 1)
copy /y dist\AnimeR.exe AnimeR-windows.exe >nul
copy /y dist\AnimeR.exe ..\AnimeR.exe >nul
%PY% -c "import hashlib;print(hashlib.sha256(open('AnimeR-windows.exe','rb').read()).hexdigest(),'*AnimeR-windows.exe')" > AnimeR-windows.exe.sha256
git add -A && git commit -m "AnimeR %1" && git push || exit /b 1
gh release create v%1 AnimeR-windows.exe AnimeR-windows.exe.sha256 --title "AnimeR %1" --generate-notes
del AnimeR-windows.exe AnimeR-windows.exe.sha256
