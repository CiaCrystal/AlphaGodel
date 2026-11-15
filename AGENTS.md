# AGENTS.md — instructions for AI coding agents

You are working on **AlphaGodel** (see README.md). Follow this protocol in every session.

## 1. Before you start
1. Read `docs/handoff/HANDOFF.md` **completely**: current status, open tasks, recent decisions, known issues.
2. Read the design doc for the module you will touch (`docs/design/02_architecture.md` for interfaces).
3. Run `pytest -q` to confirm the tree is green before changing anything.

## 2. While working
- **Interfaces** live in `alphagodel/schemas.py` and the module docstrings. If you change one, update
  `docs/design/02_architecture.md` **and** add an entry to the HANDOFF decision log.
- **Protected kernel** (`alphagodel/core`, `tools`, `agents`, `meta`, `audit`): humans/dev agents may edit,
  but must run `python scripts/build_manifest.py` afterwards, otherwise real outer-loop runs abort.
  The *runtime* Meta-Agent may only edit genome slots — never weaken this.
- **Never** read `meta_valid` / `final_test` outside `core/composite.MetaScorer`, `audit/gap_curves.py` and
  `scripts/05_final_test.py`. Never run `05_final_test.py` before the `freeze` tag.
- **No paid LLM calls in tests.** Use `--mock` (MockBackend) and `--synthetic`. Real runs must be registered
  in `runs/REGISTRY.md` with their budget key.
- Keep `TODO(Px)` tags with the owner; remove them when done.
- Code style: type hints, docstrings stating the owner and status, no hard-coded paths (use configs +
  `alphagodel.config.resolve_path`).

## 3. Before you stop (mandatory)
1. `pytest -q` passes (or failures are explained in HANDOFF).
2. Update `docs/handoff/HANDOFF.md`:
   - module status table,
   - task board (move items, add new ones),
   - decision log (if you made a non-obvious choice),
   - append one entry to the **session log** using the template at the bottom of that file.
3. If you spent API budget, record it in `runs/REGISTRY.md` and the HANDOFF budget table.
