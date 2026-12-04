# Phase 6 — Complete RAG Subsystem

## Objective
The objective of Phase 6 is to build the complete end-to-end **Retrieval-Augmented Generation (RAG)** pipeline:
`Documents -> Ingestion -> Parsing -> Cleaning -> Chunking -> Metadata -> Embeddings -> Vector Storage -> Retrieval -> Hybrid Search (Dense + BM25 + RRF) -> Reranking -> Context Construction -> Grounded Generation -> Citations`, while enforcing tenant and RBAC access isolation before context ever reaches the LLM.

---

## What We Built
1. **Ingestion, Parsing & Cleaning (`app/vector/ingestion.py`)**:
   - `clean_text()` normalizes line endings, removes control/zero-width characters, and collapses noisy whitespace.
   - `parse_document()` parses markdown (inferring titles and extracting heading-scoped `DocumentSection` blocks), plain text, or JSON, and computes deterministic SHA-256 `content_hash` digests.
2. **Structure-Aware Chunking & Provenance (`app/vector/chunking.py`)**:
   - `chunk_document()` chunks each section with overlap (`chunk_size`, `chunk_overlap`), breaking cleanly at paragraph/sentence/word boundaries and attaching `ChunkMetadata` (`doc_id`, `source`, `title`, `section`, `chunk_index`, `char_start`, `char_end`, `tenant_id`, `allowed_roles`, `content_hash`).
3. **Embedding Providers (`app/vector/embeddings.py`)**:
   - `BaseEmbedder` interface with `DeterministicHashEmbedder` (384-dim L2-normalized token + trigram hashing for zero-dependency offline CI) and `OllamaEmbedder` (local Ollama `/api/embed`).
4. **Vector Storage Backends (`app/vector/store.py`)**:
   - `BaseVectorStore` contract supporting payload-filtered `search()`, `upsert()`, `list_chunks()`, `delete_by_doc_id()`, and `count()`.
   - `InMemoryVectorStore` (cosine similarity + tenant/RBAC filtering for tests) and `QdrantRESTVectorStore` (`httpx` REST client with deterministic UUIDv5 point IDs and Qdrant payload filters).
5. **Hybrid Search & Reranking (`app/vector/hybrid.py`, `app/vector/reranker.py`)**:
   - `BM25Retriever`: Pure-Python Okapi BM25 lexical scoring.
   - `reciprocal_rank_fusion()`: RRF fusion combining dense vector rankings and sparse BM25 rankings.
   - `LexicalCrossReranker`: Rescores top candidates using query term coverage, ordered bigram proximity, header match boost, and RRF prior while dropping irrelevant noise.
6. **RAG Service & Grounded Citations (`app/services/rag.py`, `app/routers/rag.py`, `app/schemas/rag.py`)**:
   - `build_rag_context()` constructs numbered evidence blocks `[1]`, `[2]` within character limits.
   - `extract_citations()` maps inline `[1]`/`[2]` tags in the LLM answer back to `Citation` provenance records.
   - Safe refusal: if zero authorized chunks match, `RAGService` skips generation and returns `grounded=False` with an explicit insufficient-evidence message.
   - API endpoints: `POST /api/v1/rag/ingest`, `POST /api/v1/rag/query`, `GET /api/v1/rag/stats`.
7. **Phase 6 Unit & API Tests (`tests/unit/test_phase6_rag.py`)**:
   - 5 comprehensive test functions verifying cleaning/parsing/chunking, embeddings, RBAC/tenant isolation, BM25 + RRF + reranking, citation extraction, and end-to-end RAG API endpoints.

---

## Why We Built It
Naive RAG pipelines fail in enterprise environments for four reasons:
1. **Lost Provenance**: Without section/source metadata, users cannot verify where claims came from.
2. **Keyword Blindness**: Pure dense vector search often misses exact policy numbers (`2026`), error codes, or SLA targets (`99.9%`); Hybrid Search (Dense + BM25 + RRF) solves this.
3. **Top-K Noise**: Reranking pushes the exact evidence paragraphs to the top before spending prompt tokens.
4. **Authorization Leaks**: Filtering by `tenant_id` and `allowed_roles` *inside* the vector/sparse retrieval step ensures `USER` queries can never pull `ADMIN` documents into the LLM's context window.

---

## Architecture

```text
Ingestion:
  Raw Document -> clean_text -> parse_document (sections + hash) -> chunk_document
               -> BaseEmbedder -> VectorStore.upsert (with tenant_id & allowed_roles)

Query:
  RAGQueryRequest (query, tenant_id, X-User-Role)
        │
        ▼
  HybridRetriever.retrieve(mode="hybrid", tenant_id, role)
   ├─ Dense Search (VectorStore.search with RBAC + tenant filter)
   └─ Sparse Search (BM25Retriever over authorized chunks)
        │
        ▼ [Reciprocal Rank Fusion (RRF)]
  LexicalCrossReranker.rerank()
        │
        ├─ Empty hits? ──► Safe Refusal (grounded=False, no hallucination)
        ▼
  build_rag_context() -> [1] Evidence... [2] Evidence...
        │
        ▼
  ModelRouter + LLMGateway.generate(system=_RAG_SYSTEM_PROMPT)
        │
        ▼
  extract_citations() -> RAGQueryResponse (answer + Citation[] + telemetry)
```

---

## Data Flow
1. Caller sends `POST /api/v1/rag/ingest` with documents carrying `source`, `content`, `tenant_id`, and `allowed_roles`.
2. `RAGService.ingest()` cleans, extracts markdown sections, chunks with overlap, embeds chunks, and stores `VectorRecord`s.
3. Caller sends `POST /api/v1/rag/query` with `X-User-Role: USER` and `query`.
4. `HybridRetriever` runs dense + BM25 search restricted to chunks matching `tenant_id` and `USER in allowed_roles`.
5. `LexicalCrossReranker` rescores candidates; `build_rag_context` builds numbered evidence blocks; `LLMGateway` generates a cited response; `extract_citations()` maps `[1]` back to exact `source` and `snippet`.

---

## Files Created
- `app/schemas/rag.py` — `DocumentInput`, `IngestRequest/Response`, `Citation`, `RAGQueryRequest/Response`, `RAGStatsResponse`.
- `app/vector/__init__.py` — Vector package exports.
- `app/vector/ingestion.py` — `clean_text`, `parse_document`, `compute_content_hash`, `ParsedDocument`, `DocumentSection`.
- `app/vector/chunking.py` — `chunk_document`, `DocumentChunk`, `ChunkMetadata`.
- `app/vector/embeddings.py` — `BaseEmbedder`, `DeterministicHashEmbedder`, `OllamaEmbedder`.
- `app/vector/store.py` — `BaseVectorStore`, `InMemoryVectorStore`, `QdrantRESTVectorStore`, `VectorRecord`, `SearchHit`.
- `app/vector/hybrid.py` — `BM25Retriever`, `reciprocal_rank_fusion`, `HybridRetriever`.
- `app/vector/reranker.py` — `BaseReranker`, `LexicalCrossReranker`.
- `app/services/rag.py` — `RAGService`, `build_rag_context`, `extract_citations`, backend factories.
- `app/routers/rag.py` — `/api/v1/rag/ingest`, `/api/v1/rag/query`, `/api/v1/rag/stats`.
- `tests/unit/test_phase6_rag.py` — Phase 6 unit & API test suite.
- `docs/phase-reports/phase-6.md` — This phase report.

---

## Files Modified
- `app/config/settings.py` — Added `vector_db_type`, `qdrant_url`, `qdrant_collection`, `embedder_type`, `embedding_model`, `embedding_dimension`, `rag_chunk_size`, `rag_chunk_overlap`.
- `app/schemas/__init__.py` — Exported RAG schemas.
- `app/services/__init__.py` — Exported `RAGService`.
- `app/routers/__init__.py` — Exported `rag_router`.
- `app/main.py` — Mounted `rag_router`.

---

## Important Classes
- `RAGService` (`app/services/rag.py`): End-to-end ingestion and grounded query coordinator.
- `HybridRetriever` & `BM25Retriever` (`app/vector/hybrid.py`): Dense + sparse retrieval and RRF fusion.
- `LexicalCrossReranker` (`app/vector/reranker.py`): Cross-feature precision reranker.
- `InMemoryVectorStore` & `QdrantRESTVectorStore` (`app/vector/store.py`): Vector storage backends with RBAC and tenant payload filtering.
- `DeterministicHashEmbedder` & `OllamaEmbedder` (`app/vector/embeddings.py`): Embedding backends.

---

## Important Functions
- `parse_document()` & `clean_text()` (`app/vector/ingestion.py`): Normalizes and sections documents.
- `chunk_document()` (`app/vector/chunking.py`): Overlap chunking preserving provenance metadata.
- `reciprocal_rank_fusion()` (`app/vector/hybrid.py`): Combines dense and BM25 ranks.
- `build_rag_context()` & `extract_citations()` (`app/services/rag.py`): Builds numbered evidence prompts and maps `[n]` citations back to sources.

---

## Error Handling
- **Empty/Unreadable Document**: `parse_document()` raises `ValueError` on empty post-clean text.
- **Invalid Chunk Config**: `chunk_document()` validates `chunk_size >= 50` and `0 <= chunk_overlap < chunk_size`.
- **Empty Retrieval / Unauthorized Corpus**: `RAGService.query()` returns `grounded=False` with `retrieved_count=0` and explicit insufficient-evidence disclaimer rather than calling the LLM to guess.

---

## Tests
- **Ruff Lint & Format**: `All checks passed!`, `57 files already formatted`.
- **Pytest + Coverage**: `66 passed in 5.19s`, **87% total coverage** across `app/` (`94%` on `services/rag.py`, `95%` on `vector/hybrid.py`, `92%` on `vector/reranker.py`).

---

## Commands
```bash
# Run lint, format, and unit test suite
.\.venv\Scripts\python.exe -m ruff check app tests scripts
.\.venv\Scripts\python.exe -m ruff format --check app tests scripts
.\.venv\Scripts\python.exe -m pytest tests/unit -v --cov=app --cov-report=term-missing
```

---

## Deployment & CI/CD
- `VECTOR_DB_TYPE=inmemory` and `EMBEDDER_TYPE=hash` allow all 66 unit tests to run cleanly in GitHub Actions CI without external containers or model downloads.
- In production/Docker Compose, set `VECTOR_DB_TYPE=qdrant` and `EMBEDDER_TYPE=ollama` to connect to Qdrant and local Ollama embeddings.

---

## Failure Scenarios
1. **Unauthorized Access to Admin Docs**:
   - `USER` querying for `ADMIN`-only documents gets 0 hits because `allowed_roles` filtering occurs inside retrieval; response returns `grounded=False` with zero data leakage.
2. **Cross-Tenant Data Bleed**:
   - `tenant_id` filtering isolates each tenant's chunks at search time.
3. **Missing Evidence / Out-of-Scope Query**:
   - Reranker drops zero-overlap noise and `RAGService` refuses to hallucinate.

---

## Trade-offs
1. **`QdrantRESTVectorStore` (`httpx`) vs Heavy `qdrant-client` SDK**:
   - *Trade-off*: Implements core Qdrant REST endpoints explicitly.
   - *Gain*: Zero extra dependency footprint in slim Docker/CI builds while remaining 100% wire-compatible with Qdrant servers.
2. **`DeterministicHashEmbedder` Default vs Heavy `sentence-transformers` at Boot**:
   - *Trade-off*: Hash embeddings rely on token/trigram overlap rather than deep semantic synonyms unless `EMBEDDER_TYPE=ollama` is enabled.
   - *Gain*: Instant startup, zero 90MB+ PyTorch/HuggingFace downloads in CI, and hybrid BM25+reranker preserves high accuracy.

---

## What I Learned
- Why RBAC and tenant filtering must be enforced **inside** the vector/BM25 retrieval query rather than post-filtering LLM outputs.
- How Reciprocal Rank Fusion (RRF) merges incomparable dense cosine scores (`[0, 1]`) and unbounded BM25 scores cleanly using ranks (`1 / (60 + rank)`).
- Why deterministic hash embeddings + pure-Python BM25 keep CI lightning fast while keeping production Qdrant/Ollama adapters pluggable.

---

## 60-Second Interview Explanation
> *"In Phase 6, I built the complete RAG subsystem end-to-end: document cleaning and markdown section parsing, overlap chunking that preserves source/section/character offsets and RBAC metadata, pluggable embedders and vector stores (InMemory for fast CI and a Qdrant REST backend for production), and Hybrid Retrieval combining dense cosine search with pure-Python Okapi BM25 via Reciprocal Rank Fusion (RRF), followed by a cross-feature reranker. Crucially, tenant and RBAC role filters are applied at retrieval time so unauthorized documents never reach the prompt context. Finally, `RAGService` constructs numbered evidence blocks, asks the LLM to cite claims inline as `[1]`, `[2]`, maps those tags back to `Citation` provenance objects, and returns an explicit insufficient-evidence response rather than hallucinating if retrieval comes back empty."*

---

## Interview Questions
1. **Q: Why use Hybrid Search (Dense + BM25) instead of vector similarity alone?**
   - *A*: Dense embeddings capture semantic meaning well, but often struggle with exact tokens like policy years (`2026`), error codes, or acronyms (`SLA`). Combining dense vectors with BM25 lexical search via RRF gets the best of both worlds.
2. **Q: How does Reciprocal Rank Fusion (RRF) combine dense and sparse results?**
   - *A*: Dense cosine scores and BM25 scores are on completely different mathematical scales. RRF ignores raw scores and sums `1 / (k + rank)` (with `k=60`) across both ranked lists, rewarding documents that rank well in either or both.
3. **Q: Where do you enforce document-level RBAC and tenant isolation?**
   - *A*: Inside `VectorStore.search()` and `VectorStore.list_chunks()` via payload filters (`tenant_id`, `allowed_roles`) *before* reranking or prompt assembly, preventing unauthorized context injection.
4. **Q: Why chunk section-by-section instead of blindly splitting every 500 characters?**
   - *A*: Blind character slicing breaks headings away from their body text and mixes unrelated sections. Section-aware chunking attaches the exact markdown heading to every chunk's `section` metadata.
5. **Q: What does the reranker add on top of initial retrieval?**
   - *A*: Initial retrieval casts a wider net (`top_k * 2` or `3`); the reranker scores query term coverage, ordered bigram proximity, and header overlap to boost the sharpest evidence chunks to the top and drop irrelevant hits.
6. **Q: How does `RAGService` prevent hallucinations when nothing relevant is retrieved?**
   - *A*: If `hits` is empty after retrieval/reranking, `RAGService` skips LLM generation completely and returns `grounded=False` with a clear insufficient-evidence message.
7. **Q: How are citations verified and returned to the UI?**
   - *A*: `build_rag_context()` labels each chunk `[1]`, `[2]`, and `extract_citations()` parses `[n]` markers from the generated answer and maps them back to exact `doc_id`, `source`, `section`, `snippet`, and score.
8. **Q: Why use UUIDv5 for Qdrant point IDs in `QdrantRESTVectorStore`?**
   - *A*: Qdrant requires point IDs to be integers or valid UUIDs, whereas human-readable chunk IDs look like `doc-123::chunk-0`. Hashing `chunk_id` via `uuid.uuid5` gives a deterministic UUID while preserving the readable `chunk_id` in payload.
9. **Q: Why use `DeterministicHashEmbedder` in CI?**
   - *A*: Avoids downloading multi-hundred-MB PyTorch/HuggingFace weights on every CI job while still producing L2-normalized vectors for vector math and pipeline testing.
10. **Q: How does Phase 6 prepare for Phase 7 (RAG Evaluation)?**
    - *A*: `RAGQueryResponse` already returns `retrieved_count`, `citations` (with `doc_id` and `source`), and `grounded`, giving Phase 7 everything needed to compute Recall@K, MRR, nDCG, groundedness, and citation accuracy!

---

## Understanding Checklist
- [x] I understand the full RAG pipeline from ingestion and chunking to citations.
- [x] I understand why Hybrid Search (Dense + BM25 + RRF) outperforms dense-only retrieval.
- [x] I understand how reranking improves precision@K before context construction.
- [x] I understand why tenant and RBAC filtering happen during retrieval, not after generation.
- [x] I understand how `[1]`, `[2]` citations trace claims back to source chunks.

---

## Known Limitations
- Retrieval quality evaluation metrics (Recall@K, MRR, nDCG, groundedness) are scheduled for **Phase 7**.
- Groundedness verification and automatic query-reformulation self-healing loops arrive in **Phase 8–10**.

---

## Next Phase
**Phase 7 — RAG Evaluation**:
- Create an evaluation dataset (`question`, `expected answer`, `expected sources`, `evidence/keywords`).
- Implement automated Retrieval metrics (`Recall@K`, `MRR`, `nDCG`) and Generation metrics (`groundedness`, `answer relevance`, `citation correctness`) and record baseline results.
