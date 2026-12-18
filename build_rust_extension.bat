@echo off
REM Build the spike2_parser Rust extension for Windows
REM Place this file in the same folder as twitch_torque.spec and spike2_parser/
REM Run ONCE after installing Rust from https://rustup.rs
REM Then rebuild the .exe with: pyinstaller twitch_torque.spec

echo.
echo ============================================================
echo  Building spike2_parser Rust extension
echo ============================================================
echo.

REM Check Rust is installed
where rustc >nul 2>&1
if %errorlevel% neq 0 (
    echo ERROR: rustc not found.
    echo Please install Rust from https://rustup.rs then restart this terminal.
    pause & exit /b 1
)
rustc --version

REM Check pip is available
where pip >nul 2>&1
if %errorlevel% neq 0 (
    echo ERROR: pip not found. Make sure Python is on PATH.
    pause & exit /b 1
)

REM Install / upgrade maturin
echo.
echo Installing maturin...
pip install "maturin>=1.0,<2.0" --quiet
if %errorlevel% neq 0 (
    echo ERROR: Failed to install maturin.
    pause & exit /b 1
)

REM Move into the spike2_parser directory
if not exist spike2_parser\Cargo.toml (
    echo ERROR: spike2_parser folder not found next to this script.
    echo Make sure you extracted spike2_parser_rust_src.zip here first.
    pause & exit /b 1
)

cd spike2_parser

REM Build the release wheel
echo.
echo Compiling Rust extension (this takes ~30 seconds first time)...
maturin build --release
if %errorlevel% neq 0 (
    echo ERROR: Rust compilation failed. See output above.
    cd ..
    pause & exit /b 1
)

REM Find the built wheel and install it
echo.
echo Installing wheel...
for /r target\wheels %%w in (*.whl) do (
    echo Found: %%w
    pip install "%%w" --force-reinstall
    if %errorlevel% neq 0 (
        echo ERROR: pip install failed.
        cd ..
        pause & exit /b 1
    )
    goto :installed
)
echo ERROR: No .whl file found in target\wheels\
cd ..
pause & exit /b 1

:installed
cd ..
echo.
echo ============================================================
echo  SUCCESS: spike2_parser installed
echo ============================================================
echo.
echo Verify it works:
python -c "import spike2_parser; print('spike2_parser import OK')"
echo.
echo You can now rebuild the .exe with:
echo   pyinstaller twitch_torque.spec
echo.
pause
REM (script already ends with pause above — this block unreachable, just docs)
