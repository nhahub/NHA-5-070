# SouqSmart Exact Product Search Fix

This patch prevents unrelated catalog/RAG products from appearing when a specific branded model is requested but no matching retailer listing exists. It also filters unrelated fuzzy retailer listings by the requested model tokens.

Apply by replacing `src/souqsmart/tools/search_tool.py` in the project. Replace `tests/test_search_tool.py` too to include regression tests. No `.env`, datasets, ChromaDB, or other files are changed.

Generic category/budget searches retain their existing catalog/RAG behavior. Exact named-product searches fail closed rather than silently substituting another model.
