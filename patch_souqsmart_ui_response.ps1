$ErrorActionPreference = 'Stop'

$target = Join-Path (Get-Location) 'src/souqsmart/agent/shopping_agent.py'
if (-not (Test-Path $target)) {
    throw "Could not find $target. Run this script from the SouqSmart project root."
}

$python = @'
from pathlib import Path
import ast
import shutil

path = Path(r"src/souqsmart/agent/shopping_agent.py")
source = path.read_text(encoding="utf-8")
marker = "COMMUNICATION:\n"
addition = '''PRODUCT SEARCH RESPONSE FORMAT:

1. For product search results, provide a concise summary of the outcome.
2. Do not repeat the full name, specifications, and price details of every
   returned product in the response; the frontend displays those details
   in product cards.
3. State the number of matched products when that information is available.
4. Clearly disclose important limitations, especially missing verified
   current prices and unverified budget compliance.
5. Give recommendation reasoning when the customer explicitly asks why
   a product is recommended, but keep it focused on returned tool data.
6. Do not omit a material warning or qualification merely to keep the
   response short.

PRODUCT COMPARISON RESPONSE FORMAT:

1. Summarize the most important differences between the compared products.
2. Do not reproduce the entire comparison table in prose; the frontend
   displays the detailed comparison separately.
3. Preserve important technical, commercial, and price-freshness caveats.

'''

if "PRODUCT SEARCH RESPONSE FORMAT:" in source:
    raise SystemExit("Patch not applied: response-format rules already exist. No changes made.")
if source.count(marker) != 1:
    raise SystemExit(f"Patch not applied: expected exactly one COMMUNICATION marker, found {source.count(marker)}.")

backup = path.with_suffix(path.suffix + ".before_response_format.bak")
shutil.copy2(path, backup)
updated = source.replace(marker, addition + marker, 1)

# Verify Python syntax before writing the modified file.
ast.parse(updated, filename=str(path))
path.write_text(updated, encoding="utf-8", newline="\n")

# Read back and verify the inserted section.
check = path.read_text(encoding="utf-8")
assert "PRODUCT SEARCH RESPONSE FORMAT:" in check
assert "PRODUCT COMPARISON RESPONSE FORMAT:" in check
ast.parse(check, filename=str(path))
print(f"Updated: {path}")
print(f"Backup:  {backup}")
print("Python syntax: PASS")
'@

$python | python -
if ($LASTEXITCODE -ne 0) { throw "Patch failed; see Python error above." }
