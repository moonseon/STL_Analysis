@echo off
setlocal
cd /d "%~dp0"

echo Starting Streamlit STL Slice Analyzer
py -m streamlit run streamlit_app.py
if errorlevel 1 (
  echo.
  echo Failed with py launcher. Trying python...
  python -m streamlit run streamlit_app.py
)

echo.
echo Streamlit app stopped.
pause
