# Spec: step 4 — your own knowledge first

Rules and practice questions for PLAN step 4. They were written before the code that implements them.

## Contract

1. **Search before the answer.** For a local model question (not a cloud model), before the model is called Sakura
   gathers matching material from:
   - explicit user/project notes (`memories`, never sensitive or expired; project notes from the current folder or an
     active project),
   - the explicit opt-in local document index, when roots are granted, and
   - text project files under the current folder and declared active projects.
   The search is bounded (file count, file size, total bytes, depth and a short wall-clock budget), skips symlinks,
     hidden/build/cache folders and sensitive paths, and never reads outside those roots. Notes are matched on every
     question; indexed documents and project files are searched for knowledge-seeking questions (decide/agree/note/
     policy/where/find/explain/why/how and similar), so imperative commands and greetings do not inject project files.
     Piped text stays the subject of its question; unrestricted document/MCP set still unchanged. If the session forbids
     `memory.search`, `docs.search` or `files.search`, that source is skipped.
2. **Sources show path, line and date.** Every gathered source carries a date (`YYYY-MM-DD`: note update date, file
   modification date for files/documents) and a location: note id/scope, document `path:start-end`, project file
   `path:line`. The prompt gives them to the local model in a fenced untrusted-data block with a trusted instruction to
   use them first, cite path:line (or note id) and date, and not answer the user's own decisions or project facts from
   general knowledge when a source has them. The answer output lists the gathered local sources under `local sources:`
   with path, line and date; JSON includes `local_sources`. With no matches no block is added and no sources are shown.
3. **A model may suggest a note; approval saves it.** Built-in `memory.save` takes multiline `content` and is a
   `modify` capability. A model call therefore returns `approval_required` and saves nothing. Only after the exact
   argument digest is approved does execution add a normal user note (`source=model`); an independent verifier reads
   the saved note back. Denied or expired approvals save nothing. The system prompt says `memory.save` exists and waits
   for approval.
4. **Style, language and active projects.** Config gains `[assistant]` with:
   - `language`: `"auto"` (mirror the question's language, English or Nepali), `"english"` or `"nepali"`;
   - `style`: `"concise"` (default; answer first, brief), `"normal"` or `"detailed"`;
   - `active_projects`: up to 20 absolute (or `~`) project folder paths.
   The local system prompt states the language/style instructions and lists active projects. Active projects are also
   used for project-note filtering and project-file retrieval. Cloud models get only language/style, never active
   project paths, notes, files or other local facts. The 4K prompt reserve was widened (to a tenth) so the extra
   built-in capability and prompt lines do not push short conversation histories out of a 4K context.

## Practice questions (not a held-out set)

`scripts/questions/step4-practice.json` contains practice material for retrieval, note suggestions, and style/language
checks used while building.

## Live retrieval smoke (25 December 2026)

In the throwaway-homed gateway run recorded in `SPEC-step5.md`, a user note added with `sakura memory add` answered a
local-model question from a neutral working folder: the answer contained the note's launch code, the output listed
`local sources: note 1 (user)` with its date, provenance showed the local `llama-cpp-local` model and no tool calls,
and no unrelated project files were shown.

### Document-index embeddings, refresh and removal live check (25 December 2026)

No neural embedding model is installed on this machine and the running llama.cpp server rejects embeddings, so a
real local loopback OpenAI-compatible embeddings service was configured in a fresh throwaway config
(`[models.providers.embed-local]` at `127.0.0.1:18081/v1`, catalog `local-embed-v1`, role `embeddings =
"local-embed-v1"`) with deterministic synonym-group vectors. Sakura's real HTTP client, batching, vector storage,
hybrid ranking, refresh and removal code paths all ran against that live loopback endpoint:

- `sakura docs add ROOT --embeddings --json`: indexed 2 documents, vectors 2, `vectors_added=2`,
  `embeddings_enabled=true`, `warnings=[]`. `docs status` showed `configured=true`, model `local-embed-v1`,
  `vector_models={"local-embed-v1": 2}`; `docs verify` was `ok=True` (2 roots/documents/chunks/vectors).
- **Hybrid search:** query `quantum` returned 1 result (`nebula.md`) with `mode=hybrid`, `embeddings.used=true`,
  `status=ok`, `matches=["vector"]` despite no shared FTS word; the same query with `--no-embeddings` returned 0
  (`mode=fts`).
- **Refresh:** after editing `nebula.md` (new token `QUASARFRESH`, old `dusk` removed), deleting `garden.md` and adding
  `orchid.md`, `sakura docs refresh --json` reported `indexed=1 updated=1 unchanged=0 removed=1 documents=2 vectors=2
  vectors_added=2 embeddings_enabled=true warnings=[]`; `docs verify` passed; searches returned `QUASARFRESH=1`,
  `dusk=0`, `tulip=0`, and hybrid `quantum` again found updated `nebula.md`.
- **Removal:** `sakura docs remove ROOT --json` reported `documents_removed=2 chunks_removed=2 vectors_removed=2`;
  `docs list` was empty, `docs search quantum` returned 0 and `docs verify` stayed `ok=True` with roots/documents/
  chunks/vectors all 0.
- The loopback service logged 9 requests, all model `local-embed-v1` on `/v1/embeddings`.
