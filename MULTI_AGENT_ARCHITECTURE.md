# SouqSmart Multi-Agent Architecture

```mermaid
flowchart TD
    U[Customer] --> S[Supervisor Agent / Orchestrator]
    S -->|Discovery intent| SA[Search Agent]
    S -->|Comparison intent| CA[Comparison Agent]
    SA --> ST[Search Tool]
    CA --> CT[Comparison Tool]
    ST --> D[Catalog + RAG + verified offers]
    CT --> D
    SA --> S
    CA --> S
    S --> R[Final response]
    R --> F[Feedback API]
    F --> DB[(SQLite feedback store)]
    DB --> A[Feedback analytics]
```

- Search Agent has access only to `search_products`.
- Comparison Agent has access only to `compare_products`.
- Supervisor classifies the user turn, delegates to one specialist, and synthesizes the final answer from the specialist output and exact tool records.
- Session state retains explicit constraints and shown canonical product IDs.
- The existing legacy single-agent function remains available for compatibility and direct tests; the API session path uses the multi-agent orchestrator.
