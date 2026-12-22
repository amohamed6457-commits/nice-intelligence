@echo off
cd /d "%~dp0"
rem The working database lives outside OneDrive: a synced folder can corrupt an open
rem SQLite file. Put emanica.db and clinical.sqlite in %USERPROFILE%\Emanica-data.
if not defined EMANICA_DB if exist "%USERPROFILE%\Emanica-data\emanica.db" set "EMANICA_DB=%USERPROFILE%\Emanica-data\emanica.db"
where py >nul 2>&1
if errorlevel 1 (python run.py) else (py -3 run.py)
if errorlevel 1 pause
