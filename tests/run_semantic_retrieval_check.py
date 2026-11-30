from souqsmart.retrieval.retriever import retrieve_products

queries = [
    "I need a phone with plenty of room for photos and files",
    "Show me phones with more working memory",
    "I need a smartphone with next-generation mobile connectivity",
    "Find phones with substantial memory and storage capacity",
    "Show me Samsung phones with high storage capacity",
]

for query in queries:
    print("\n" + "=" * 80)
    print("QUERY:", query)
    print("=" * 80)

    results = retrieve_products(query=query, top_k=5)

    if not results:
        print("No results found.")
        continue

    for index, item in enumerate(results, start=1):
        metadata = item["metadata"]

        print(f"\nResult {index}")
        print("Product:", metadata.get("name"))
        print("Brand:", metadata.get("brand"))
        print("RAM:", metadata.get("ram_gb"))
        print("Storage:", metadata.get("storage_gb"))
        print("Network:", metadata.get("network"))
        print("Distance:", round(item["distance"], 4))
