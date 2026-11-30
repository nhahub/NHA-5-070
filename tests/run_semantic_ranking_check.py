from souqsmart.retrieval.retriever import retrieve_products

query = "I need a smartphone with high RAM, plenty of storage and 5G connectivity"

results = retrieve_products(query=query, top_k=44)

relevant = []
irrelevant = []

for rank, item in enumerate(results, start=1):
    m = item["metadata"]

    is_relevant = (
        (m.get("ram_gb") or 0) >= 8
        and (m.get("storage_gb") or 0) >= 256
        and m.get("network") == "5G"
    )

    record = {
        "rank": rank,
        "name": m.get("name"),
        "ram": m.get("ram_gb"),
        "storage": m.get("storage_gb"),
        "network": m.get("network"),
        "distance": round(item["distance"], 4),
    }

    if is_relevant:
        relevant.append(record)
    else:
        irrelevant.append(record)

print(f"Total retrieved: {len(results)}")
print(f"Relevant products in catalog: {len(relevant)}")
print(f"Relevant products in top 5: {sum(x['rank'] <= 5 for x in relevant)}")
print(f"Relevant products in top 10: {sum(x['rank'] <= 10 for x in relevant)}")

print("\nTOP 10 RESULTS:")
for item in results[:10]:
    m = item["metadata"]
    print(
        m.get("name"),
        "| RAM:", m.get("ram_gb"),
        "| Storage:", m.get("storage_gb"),
        "| Network:", m.get("network"),
        "| Distance:", round(item["distance"], 4),
    )

print("\nRANKS OF ALL RELEVANT PRODUCTS:")
for item in relevant:
    print(item)
