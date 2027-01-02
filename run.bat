@echo off
setlocal
cd /d "%~dp0"

if /i "%~1"=="app"  goto run_app
if /i "%~1"=="mock" goto run_mock_app
if /i "%~1"=="eval" goto run_evals
if /i "%~1"=="test" goto run_tests
if /i "%~1"=="live" goto run_live_evals
if /i "%~1"=="api" goto run_api
if /i "%~1"=="api-mock" goto run_mock_api
if /i "%~1"=="react" goto run_react
if not "%~1"=="" goto usage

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
echo   7. Start FastAPI adapter
echo   8. Start React frontend
echo   9. Start FastAPI adapter (offline MOCK_LLM=1)
echo ==================================================
set "choice="
set /p choice="Select an option [1-9]: "

if "%choice%"=="1" goto run_app
if "%choice%"=="2" goto run_mock_app
if "%choice%"=="3" goto run_evals
if "%choice%"=="4" goto run_tests
if "%choice%"=="5" goto run_live_evals
if "%choice%"=="6" exit /b 0
if "%choice%"=="7" goto run_api
if "%choice%"=="8" goto run_react
if "%choice%"=="9" goto run_mock_api
echo Invalid choice. Please enter 1-9.
goto menu

:usage
echo Usage: run.bat [app^|mock^|eval^|test^|live^|api^|api-mock^|react]
exit /b 2

:run_mock_api
set "MOCK_LLM=1"

:run_api
if not defined THELAW_API_PORT set "THELAW_API_PORT=8000"
echo Starting FastAPI adapter on port %THELAW_API_PORT%
python -m uvicorn api_adapter.main:app --host 127.0.0.1 --port "%THELAW_API_PORT%" || goto fail
goto end

:run_react
cd frontend || goto fail
if not exist "node_modules\.bin\vite.cmd" (
    echo Installing frontend dependencies...
    call npm.cmd ci || goto fail
)
echo Starting React at http://127.0.0.1:5173
call npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort || goto fail
goto end

:run_app
echo.
echo Starting Streamlit app...
python -m streamlit run streamlit_app.py || goto fail
goto end

:run_mock_app
echo.
echo Starting Streamlit app in offline MOCK_LLM=1 mode...
set "MOCK_LLM=1"
python -m streamlit run streamlit_app.py || goto fail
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
set "exit_code=%ERRORLEVEL%"
echo.
echo [ERROR] Command failed with exit code %exit_code%.
if "%~1"=="" pause
exit /b %exit_code%

:end
echo.
if "%~1"=="" pause
exit /b 0
