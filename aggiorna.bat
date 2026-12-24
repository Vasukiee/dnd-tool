@echo off
cd /d "%~dp0"
echo.
echo  Aggiornamento del Campaign Tool
echo =================================
echo.

where git >nul 2>nul
if errorlevel 1 (
    echo Git non e' installato: si scarica da https://git-scm.com
    echo.
    pause
    exit /b 1
)

REM Tutto in un blocco: cmd lo legge intero prima di partire, quindi non
REM importa se l'aggiornamento riscrive anche questo file.
(
    git pull --ff-only
    if errorlevel 1 (
        echo.
        echo Aggiornamento NON riuscito: leggi il messaggio qui sopra.
        echo I tuoi dati non sono stati toccati.
    ) else (
        echo.
        echo Fatto. Ora puoi riaprire l'app con avvia.bat.
    )
    echo.
    pause
    exit /b
)
