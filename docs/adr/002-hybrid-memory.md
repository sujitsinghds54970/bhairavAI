# ADR 002: Use hybrid memory retrieval

- **Status:** Accepted
- **Decision date:** 2026-10-31

## Context

Semantic similarity is useful for recalling related facts, but by itself may
miss exact terms, ignore structured constraints, or rank stale information
above current context. The platform needs retrieval that balances meaning,
metadata, lexical matching, and recency.

## Decision

Use PostgreSQL as the durable memory store, with pgvector embeddings for
semantic retrieval, relational metadata filters, `pg_trgm` for fuzzy lexical
matching, and recency-aware ranking. Retrieval combines these signals according
to the use case and records enough provenance to explain selected memories.

## Consequences

- PostgreSQL remains the source of truth for durable memory records.
- `pgvector` and `pg_trgm` are enabled by the local database initialization
  script.
- Ranking and retention policies need tests and ongoing evaluation.
- Embeddings are one retrieval signal, not a substitute for authorization or
  user-visible provenance.
