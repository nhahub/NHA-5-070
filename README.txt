SouqSmart – Final exact model matching fix

Replace these two files in the existing project:
1) src/souqsmart/tools/search_tool.py
2) tests/test_search_tool.py

This patch changes exact model matching from subset-token matching to exact
model-identity matching. For example, a query for Xiaomi Redmi Note 14 rejects
Xiaomi Redmi Note 14 Pro, while still accepting the base Redmi Note 14.

No .env, catalog data, ChromaDB, or other project files are changed.

After replacing the files, restart the API process (Ctrl+C in its terminal,
then run the same uvicorn command). Refresh Streamlit after the API starts.

Validation: Python syntax compilation passed. Pytest collection could not run
in the build environment because google.genai is not installed there. Run the
project tests in the user's existing venv if desired.
