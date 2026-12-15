@echo off
rem Uso: release.bat 1.1.0   -> sube la version, etiqueta y empuja; GitHub compila Windows+Mac y publica la Release.
if "%1"=="" (echo Uso: release.bat X.Y.Z & exit /b 1)
python -c "import re,sys;p='update.py';s=open(p,encoding='utf-8').read();open(p,'w',encoding='utf-8').write(re.sub(r'VERSION = \"[\d.]+\"','VERSION = \"%1\"',s,1))" || exit /b 1
git add -A && git commit -m "AnimeR %1" && git tag v%1 && git push && git push origin v%1
