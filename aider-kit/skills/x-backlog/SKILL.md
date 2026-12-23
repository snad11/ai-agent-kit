---
name: x-backlog
description: Turn a plain explanation into backlog stories (new dated backlog or appended to the one that owns the area), keep the execution order and index current, and mirror it all to the project's PM (ClickUp by default) with statuses, tags, assignees, dependencies and links. Also sets up the PM connection, syncs, links stories and shows progress.
argument-hint: "<what you want> | setup | sync | status | link <story> <story> [blocks|relates] | pr <story> <repo> <number>"
allowed-tools: [Read, Edit, Write, Bash, Grep, Glob]
---

# /x-backlog: backlog files first, PM board as the mirror

The backlog files are the source of truth. The PM board (ClickUp, or whatever `specs/pm.json` names) mirrors them. Statuses, tags, assignees and links belong to the user's PM setup: read them from there and from `pm.json`, never invent them.

## Paths

- Config: `{{PROJECT_ROOT}}/specs/pm.json` (template: `{{TEMPLATES_DIR}}/pm/pm.json`). No config means no PM yet: run **setup** first, or work files-only if the user says so.
- Backlogs: `backlog_dir` from `pm.json` (default `specs/backlogs/`), index `README.md` in that folder.
- Sync engine: `scripts/pm/pm_sync.py` in the kit scripts folder (`.agents/scripts`, `.claude/scripts` or the agent's own). Run it from `{{PROJECT_ROOT}}` as `python3 -I "$(ls .*/scripts/pm/pm_sync.py | head -1)"`, called `pm_sync` below.
- Templates: `{{TEMPLATES_DIR}}/pm/backlogs-README.md`, `{{TEMPLATES_DIR}}/pm/backlog.md`.

## Pick the mode from $ARGUMENTS

| First word | Mode |
|---|---|
| `setup` | Connect a PM and write `pm.json` |
| `sync` | Two-way status sync |
| `status` | Progress table |
| `link` | Link two stories |
| `pr` | Tie a story to its pull request |
| anything else | **Add work**: the text is the explanation |

---

## Mode: add work (the default)

1. **Read** `pm.json`, the backlog index and every open backlog's header and `## Execution order`. Find the next free epic and story numbers: the highest `E<n>` across all backlog files, plus one. Numbering is global.
2. **Pick the file.**
   - The explanation fits an open backlog's area (same feature, same screens, same API): append there under a dated `## Update YYYY-MM-DD` section, or add stories to an existing epic.
   - The user named a backlog or an epic (`add to E12 ...`, `add to 2026-12-23-docker.md ...`): use it.
   - Otherwise create `YYYY-MM-DD-<slug>.md` from the backlog template and add its row to the index (create the index from its template if there is none).
   - Ask one question only when two open backlogs fit equally.
3. **Read the code it touches** (Grep first) so the Facts, Touches and Prompt are true. Keep it short; this is planning, not implementation.
4. **Write the stories**, one per user-visible outcome and one per area when the work crosses areas. Each story block, in this order:
   - `### E<n>-S<m> - <title>` then the status line `- [ ] **Not done**`
   - usage story `As a <role>, I want <goal>, so that <benefit>.` and 1 to 3 Given / When / Then lines, one of them the error case (W-07)
   - `**Depends on:**` story ids this one waits on, or `none`
   - `**Touches:**` repo paths
   - `**Tags:**` from `pm.json` `tags` only: one area (frontend, backend, ...) and one type (feature, bug, upgrade, ...)
   - `**Assignee:**` a key of `pm.json` `assignees` (usually the area). Leave it out when the map has no one for that area; never guess a person
   - `**Links:**` related stories that do not block (optional)
   - `**Prompt**`, `**Tests:**`
   - `**How to test**` (required, every story, UI tweaks and cleanups included): numbered steps with the start command or environment and the entry point (URL, screen or endpoint), each action with the exact label and what should appear, and one failure case with its expected error. Web: URL + clicks. Backend: a Postman or curl request with the expected status and key fields. Mobile: screens + taps. Cleanup or refactor: what to open to see that nothing changed. Steps are a plan now; `/x-implement` replaces them with the real ones at Done (W-09)
   - `**QA checklist**`
5. **Split by area and link.** When the same outcome needs backend and frontend work, write one story per area. The frontend story gets `**Depends on:** <backend story>` when it needs the API first, otherwise `**Links:**`. Contract changes go backend first.
6. **Rewrite the execution order** of the file: table `| Order | Story | Area | Depends on | Why now |`, dependencies before dependents, quick independent stories early, stories waiting on a decision in a `Blocked` row. Update the epic's own order table if the file has one, the header's `(x of N stories done)` and the index row.
7. **Mirror to the PM** when `pm` is not `none`:
   - Run `pm_sync sync` (dry run) and show the planned lines. On the first sync of the session, wait for the user's go; after that, apply directly when the plan only creates and links this run's stories.
   - Then `pm_sync sync --apply`.
   - No token stored (the engine says so): use the PM's MCP tools instead, one call per new story (ClickUp: `clickup_create_task` with name `E<n>-S<m> <title>`, parent = the epic task, status, tags, assignees; then `clickup_add_task_dependency` / `clickup_add_task_link`), and write each new task id into `map_file` under the story id. Keep MCP use to this run's stories: the MCP server has a daily call limit.
   - `pm` is a tool with no adapter yet (Linear, Jira, ...): say the files are updated and the board needs the same stories by hand or through that tool's MCP server.
8. **Report** in this shape and nothing longer:

   ```
   Backlog: <file> (new | appended)
   | Story | Title | Area | Depends on | PM |
   |---|---|---|---|---|
   | E12-S1 | ... | backend | - | [E12-S1 <title>](<task url>) |
   Missing in the PM: tag `ci-cd` (add it in the space), no assignee for `frontend` (add the person to pm.json assignees).
   Next: /x-implement E12-S1
   ```

## Mode: setup

Ask one question at a time and wait for each answer. Read live values from the PM; do not make them up.

1. **Which PM?** `none`, `clickup` (default), `linear`, `jira`, `github-projects`, or another the user names. Only ClickUp syncs today; any other choice is written to `pm.json` and the backlog files stay the tracker until an adapter exists. Say so plainly.
2. **Connect the MCP server (ClickUp)** and ask the scope:
   - **This project only**, for a client with its own ClickUp account: `claude mcp add --scope local --transport http clickup https://mcp.clickup.com/mcp` (only this user, this folder) or `--scope project` (writes `.mcp.json`, shared with the team through git).
   - **Whole machine**, one account for everything: `claude mcp add --scope user --transport http clickup https://mcp.clickup.com/mcp`.
   - Check `claude mcp list` first. If a machine-wide `clickup` exists and the user picks this project, say the project entry takes over here and the other projects keep the machine one.
   - Other agents: use that agent's MCP config file with the same URL, at project or user level.
   - The user signs in through the browser prompt; never ask for a password or token in chat.
3. **Bulk sync token (optional, recommended).** The MCP server has a daily call limit, so the sync engine uses the REST API. Ask the user to create a personal token in ClickUp (Settings, Apps) and store it themselves, so it never passes through the chat:
   `security add-generic-password -s clickup-<project> -a "$USER" -w`
   On Linux or CI, the engine reads `CLICKUP_TOKEN` from the environment instead.
4. **Where the tasks go.** Read the hierarchy (`clickup_get_workspace_hierarchy`) and let the user pick workspace, space and the default list. Offer to create a list only if they ask.
5. **Statuses.** Read the list's statuses (`list_status` through `clickup_execute_operator`). Show them next to the backlog status lines (`[ ]`, `[~]`, `[r]`, `[q]`, `[x]`, `[!]`, `[p]`, `[-]`) and ask: map to theirs, add the missing ones in ClickUp themselves, or let you add them (only on a clear yes). Write the result to `statuses` with ranks in the order work moves.
6. **Tags and people.** Read the space tags and the workspace members. Propose areas (frontend, backend, mobile, ci-cd) and types (feature, bug, upgrade, chore). Ask the user to create the missing tags and to name who owns each area, or to let you create the tags. Write `tags` and the `assignees` map (area or nickname to member id). People are only those the user names.
7. **Backlog folder.** Default `specs/backlogs/`; the user may pick another. Create it with the index template if it does not exist.
8. **Git link.** Offer the `pm-sync` workflow: `bash "$(ls .*/scripts/install-workflows.sh | head -1)" all` stages it with `x-check.yml` when `pm.json` says `clickup`. Show the default map (PR opened to `in review`, merged into `development` to `qa`, merged into `production` to `done`) and ask for their branch names. The user sets, per repo: secret `CLICKUP_TOKEN`, variable `CLICKUP_TEAM_ID`, and `PM_BRANCH_STATUS` when the map differs.
9. **Write `pm.json`** from the template with the answers, show it, then run `pm_sync sync` (dry run) to prove the connection.

## Mode: sync

`pm_sync sync`, show the plan, then `pm_sync sync --apply` after the user's go (or straight away inside `/x-implement`, which asks for it). Pass `--prefer backlog` only when the user wants a status moved back. List the warnings (unknown tags or people) for the user to fix in `pm.json` or the PM. For each `no How to test block` warning, offer to write the missing block from the story and the code it touches, then sync again so the card gets it. `describe` lines mean the story text changed and the card description will be rewritten from the file.

## Mode: status

Run `pm_sync status` and print its table as is: one row per backlog with Open, Needs decision, In progress, In review, QA, Done, Parked, Cancelled and the next three stories from the execution order. Add one line naming the newest open backlog.

## Mode: link

`/x-backlog link E12-S3 E12-S4 blocks` means E12-S4 waits on E12-S3: add `E12-S3` to E12-S4's `**Depends on:**`. `relates` adds each to the other's `**Links:**`. Fix the execution order if a dependent now comes first, then sync.

## Mode: pr

`/x-backlog pr E12-S3 api 94`: run `pm_sync tag-pr E12-S3 api 94`. The `pm-sync` workflow then moves the task when that PR opens and merges. Set the story line to `- [r] **In review**`.

## Constraints

- Backlog first: never change a status, story or order only in the PM (W-10).
- Story ids stay in `specs/`. Never in code, comments, tests, docs, branch names or commit messages (Q-17, Q-18).
- Tags and assignees only from `pm.json`. Never remove a tag, person or link someone set in the PM.
- Never print, store or ask for a token in chat.
- Use the user's words for features; plain language in stories.
