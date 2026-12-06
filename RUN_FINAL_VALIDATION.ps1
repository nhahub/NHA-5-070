$ErrorActionPreference = 'Stop'
Write-Host 'SouqSmart final validation' -ForegroundColor Cyan
python -m compileall -q src frontend scripts tests main.py waffari_normalizer.py
if ($LASTEXITCODE -ne 0) { throw 'Python compilation failed.' }
python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Pytest failed. Review the first failing test and its dependency/environment.' }
Write-Host 'Compile and full test suite passed.' -ForegroundColor Green
