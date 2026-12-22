# MarketWorld

MarketWorld is a reproducible agent benchmark built around a deterministic, event-driven market simulation.

It evaluates complete participating systems through one external protocol and one controlled experimental environment. Participants may use any internal architecture, tools, Harnesses, or sub-agents; the benchmark standardizes the interface, permissions, market rules, experiment conditions, evidence, and scoring.

## Project status

This repository is a clean implementation. It intentionally does not import or copy source code, databases, archives, or generated artifacts from earlier implementations.

The first delivery is backend-first. The web interface follows after the domain model and participant contract are stable.

## Design principles

- **Deterministic experiments:** seeded scenarios, explicit simulated time, stable event ordering, replayable state transitions.
- **Modular monolith:** clear domain boundaries without premature microservices.
- **Transactional correctness:** integer-denominated ledgers, atomic market mutations, idempotent participant requests, durable receipts.
- **Information integrity:** observations are permission-scoped and tied to a specific market revision.
- **Auditable evidence:** compact event records and content hashes; archive only closed, complete runs.
- **Reproducibility over cleverness:** explicit rules, versioned schemas, independent verification.
- **Storage discipline:** Runtime, Archive, and Scratch have distinct lifecycles; avoid duplicating large payloads and state.
- **Independent evaluation:** publish multi-dimensional metrics; any composite score is optional and never the only ranking.

## Initial technology choices

- Python 3.12
- FastAPI and Pydantic v2
- SQLAlchemy 2 and Alembic
- SQLite for the initial single-node authoritative store
- NumPy, SciPy, and Polars where they provide measurable value
- Pytest, Ruff, and mypy
- TypeScript + React for the later web client

Redis, Kafka, Kubernetes, and microservices are deliberately out of scope until measured requirements justify them.

## Intended domain boundaries

- `simulation`: deterministic discrete-event kernel and simulated clock
- `market`: instruments, order book, matching, settlement, fees, and ledgers
- `participants`: identity, permissions, observations, actions, and receipts
- `scenarios`: exogenous events, information channels, shocks, and scenario configuration
- `evidence`: interaction journal, hashes, run manifests, and verification
- `storage`: transactional persistence, migrations, snapshots, and archive lifecycle
- `evaluation`: metric definitions, independent dimensions, and optional composite score
- `experiments`: run orchestration and reproducible configuration
- `api`: versioned external participant protocol

## Development sequence

1. Establish contracts, package structure, deterministic primitives, and CI.
2. Implement and test the simulation kernel.
3. Implement market mechanics and accounting invariants.
4. Implement participant protocol and transactional evidence.
5. Implement scenarios, information asymmetry, and adversarial events.
6. Implement evaluation, archive/restore, and benchmark certification.
7. Build the React operator interface.

The initial performance target is to support an accelerated 30-simulated-day experiment in approximately one wall-clock hour on a documented reference environment. This is a measured target, not an assumption or a guarantee.

## Repository hygiene

Never commit credentials, local databases, run archives, caches, virtual environments, or generated benchmark outputs. Use `.env.example` for configuration templates and keep real secrets outside Git.

## License

Original project material is licensed under [MIT + NO CLAUDE (MITNC-1.0)](LICENSE). Third-party materials retain their own licenses.
