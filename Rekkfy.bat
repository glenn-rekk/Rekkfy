@echo off
rem Starts Rekkfy without a console window. Needs Python 3 (python.org) and Npcap (npcap.com).
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw -3 app\rekkfy.py %* & exit /b)
python -c "import tkinter" >nul 2>nul && (start "" pythonw app\rekkfy.py %* & exit /b)
echo Rekkfy needs Python 3. Install it from https://www.python.org/downloads/ with the default options,
echo then run this file again.
pause
