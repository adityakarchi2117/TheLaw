@echo off
setlocal
cd /d "%~dp0"

if /i "%~1"=="app"  goto run_app
if /i "%~1"=="mock" goto run_mock_app
if /i "%~1"=="eval" goto run_evals
if /i "%~1"=="test" goto run_tests
if /i "%~1"=="live" goto run_live_evals

:menu
echo.
echo ==================================================
echo   Legal Document Intelligence Platform
echo ==================================================
echo   1. Start Streamlit app (uses .env API key)
echo   2. Start Streamlit app (offline MOCK_LLM=1)
echo   3. Run all offline evaluations (MOCK_LLM=1)
echo   4. Run pytest suite (MOCK_LLM=1)
echo   5. Run live Judge + Security evals (uses .env)
echo   6. Exit
echo ==================================================
set "choice="
set /p choice="Select an option [1-6]: "

if "%choice%"=="1" goto run_app
if "%choice%"=="2" goto run_mock_app
if "%choice%"=="3" goto run_evals
if "%choice%"=="4" goto run_tests
if "%choice%"=="5" goto run_live_evals
if "%choice%"=="6" exit /b 0
echo Invalid choice. Please enter 1-6.
goto menu

:run_app
echo.
echo Starting Streamlit app...
python -m streamlit run streamlit_app.py
goto end

:run_mock_app
echo.
echo Starting Streamlit app in offline MOCK_LLM=1 mode...
set "MOCK_LLM=1"
python -m streamlit run streamlit_app.py
goto end

:run_evals
echo.
echo Running offline evaluation and security harness (MOCK_LLM=1)...
set "MOCK_LLM=1"
python -m eval.smoke || goto fail
python -m eval.retrieval_eval || goto fail
python -m eval.judge --mode mock || goto fail
python -m eval.attacks --mode mock || goto fail
python -m eval.cache_eval || goto fail
echo.
echo All evaluations finished. Reports updated in results\.
goto end

:run_tests
echo.
echo Running pytest suite (MOCK_LLM=1)...
set "MOCK_LLM=1"
python -m pytest -v || goto fail
goto end

:run_live_evals
echo.
echo Running LIVE Judge + Security evaluations (uses .env API key)...
set "MOCK_LLM="
python -m eval.judge --mode live || goto fail
python -m eval.attacks --mode live || goto fail
echo.
echo Live evaluations finished. Reports updated in results\.
goto end

:fail
echo.
echo [ERROR] Command failed with exit code %ERRORLEVEL%.
pause
exit /b %ERRORLEVEL%

:end
echo.
pause
exit /b 0
