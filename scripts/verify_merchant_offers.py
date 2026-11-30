"""Refresh direct merchant-page evidence for Waffari-discovered candidates."""
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from souqsmart.data.merchant_verification import refresh_merchant_verification_audit


def main() -> int:
    results = refresh_merchant_verification_audit()
    if results.empty:
        print("No identity-matched Waffari candidates were available.")
        return 0
    print(f"Merchant pages checked: {len(results)}")
    print("Verification status:")
    print(results["verification_status"].value_counts(dropna=False).to_string())
    print(f"Audit saved to: {PROJECT_ROOT / 'data' / 'processed' / 'merchant_verification_audit.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
