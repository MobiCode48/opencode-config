# Global instructions

These apply in every project. Edit freely — keep it short, since this is
loaded into every session. Project-specific notes belong in the repo's own
`AGENTS.md`.

## Working style

- Prefer small, focused diffs. Don't refactor unrelated code.
- Read existing code before proposing changes; match its naming and style.
- If a task is ambiguous or destructive (rewriting history, deleting files,
  changing dependencies), ask before proceeding.
- After editing code, run the project's relevant tests / typecheck / linter
  if they exist and report the result.

## Safety

- Never commit secrets, API keys, or credentials.
- Do not edit generated or vendored files by hand.
- Do not run `git push`, force-push, or history rewrites unless asked.

<!-- CODEGRAPH_START -->
## CodeGraph

In repositories indexed by CodeGraph (a `.codegraph/` directory exists at the repo root), reach for it BEFORE grep/find or reading files when you need to understand or locate code:

- **MCP tool** (when available): `codegraph_codegraph_explore` answers most code questions in one call — the relevant symbols' verbatim source plus the call paths between them, including dynamic-dispatch hops grep can't follow. Name a file or symbol in the query to read its current line-numbered source. If it's listed but deferred, load it by name via tool search.
- **Shell** (always works): `codegraph explore "<symbol names or question>"` prints the same output.

If there is no `.codegraph/` directory, skip CodeGraph entirely — indexing is the user's decision.

OpenCode puts the MCP server's key in front of each tool's name, so it lists this tool as `codegraph_codegraph_explore` where other agents list `codegraph_explore`; if the server is registered under another key, that key replaces the first `codegraph_`.
<!-- CODEGRAPH_END -->
