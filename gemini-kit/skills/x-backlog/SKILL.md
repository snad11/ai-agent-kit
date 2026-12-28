---
name: x-backlog
description: Turn a plain explanation into backlog stories (new dated backlog or appended to the one that owns the area), keep the execution order and index current, and mirror it all to the project's PM (ClickUp by default) with statuses, tags, assignees, dependencies and links. Also sets up the PM connection, syncs, links stories and shows progress.
argument-hint: "<what you want> | setup | adopt [workspace] [app] [my parts] | sync | status | link <story> <story> [blocks|relates] | pr <story> <repo> <number>"
allowed-tools: [Read, Edit, Write, Bash, Grep, Glob]
---

# /x-backlog: backlog files first, PM board as the mirror

The backlog files are the source of truth. The PM board (ClickUp, or whatever `specs/pm.json` names) mirrors them. Statuses, tags, assignees and links belong to the user's PM setup: read them from there and from `pm.json`, never invent them.

## What the board shows

People who read the board have never seen the backlog files. A card's title and text use plain words only:

- **Title:** the story title alone, naming what the user gets ("Use a saved card with a security check"). Never an epic or story id.
- **Text:** the usage story, its Given / When / Then lines and **How to test**. No story, epic or issue ids, no backlog paths, no "see the backlog file". Write "once the backend confirms how a saved card is charged", not "once B-30 is closed".
- **Id:** a lowercase tag on the card (`e12-s3`). That tag is for us and the sync; it is the only place the id appears.
- **Cards someone else wrote** keep their title and text. Only status, tags, people and links sync.

## Paths

- Config: `{{PROJECT_ROOT}}/specs/pm.json` (template: `{{TEMPLATES_DIR}}/pm/pm.json`). No config means no PM yet: run **setup** first, or work files-only if the user says so.
- Backlogs: the `backlog_files` globs in `pm.json` (default `specs/backlogs/20*.md`), index `README.md` in `backlog_dir`. Stories are `### ` or `#### ` headings that start with a story id (`story_id` regex, default `E<n>-S<m>`).
- Sync engine: `scripts/pm/pm_sync.py` in the kit scripts folder (`.agents/scripts`, `.claude/scripts` or the agent's own). Run it from `{{PROJECT_ROOT}}` as `python3 -I "$(ls .*/scripts/pm/pm_sync.py | head -1)"`, called `pm_sync` below.
- Templates: `{{TEMPLATES_DIR}}/pm/backlogs-README.md`, `{{TEMPLATES_DIR}}/pm/backlog.md`.

## Pick the mode from $ARGUMENTS

| First word | Mode |
|---|---|
| `setup` | Connect a PM and write `pm.json` (new project) |
| `adopt` | Connect a project that already has backlogs, and maybe a ClickUp space, without duplicating anything |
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
   - `### E<n>-S<m> - <title>` then the status line `- [ ] **Not done**`. The title becomes the card title: plain words, no ids, no internal names
   - usage story `As a <role>, I want <goal>, so that <benefit>.` and 1 to 3 Given / When / Then lines, one of them the error case (W-07). These lines and **How to test** go on the card, so follow "What the board shows"; keep ids and blockers in the status line, `**Depends on:**` and `**Prompt**`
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
   - No token stored (the engine says so): use the PM's MCP tools instead, one call per new story (ClickUp: `clickup_create_task` with name = the story title only, the lowercase story id as a tag, `markdown_description` = the usage story, Given / When / Then lines and How to test, parent = the epic task, status, tags, assignees; then `clickup_add_task_dependency` / `clickup_add_task_link`), and write each new task id into `map_file` under the story id. Keep MCP use to this run's stories: the MCP server has a daily call limit.
   - `pm` is a tool with no adapter yet (Linear, Jira, ...): say the files are updated and the board needs the same stories by hand or through that tool's MCP server.
8. **Report** in this shape and nothing longer:

   ```
   Backlog: <file> (new | appended)
   | Story | Title | Area | Depends on | PM |
   |---|---|---|---|---|
   | E12-S1 | ... | backend | - | [<title>](<task url>) |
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

## Mode: adopt

For a project that already has backlogs. Arguments, all optional: workspace (`Glavion`, `TechNation`, ...), app name, and the parts the user works on (`frontend`, `backend`, `mobile`, a folder such as `webapp`, or `all`). Ask for any that are missing, in one question. The goal: every story not yet done has a card, cards that already exist are matched instead of duplicated, and the user is assigned only to their own part, so a supervisor sees their work on the board.

1. **Read the backlogs.** Find the backlog files (`specs/backlogs/20*.md`, `specs/BACKLOG.md`, sprint files ...) and the story heading form (`### E1-S2 - Title`, `#### E1-S2 - Title`, other ids such as `ADD-18`). Propose `backlog_files` and, when ids are not `E<n>-S<m>`, `story_id` (a regex, e.g. `(?:E\d+-S\d+|ADD-\d+)`). Write them into a draft `specs/pm.json` with `"pm": "none"` and run `pm_sync status`: every file shows its counts. A file with 0 stories that should have some means the format is not matched yet; fix the globs or `story_id` before going on. No backlog at all: say so and offer **add work** to start one.
2. **Workspace and space.** One `clickup_get_workspace_hierarchy` call (MCP; pass `workspace_id` when the account has several). Pick the workspace the user named and the space whose name matches the app. No such space: show the sibling spaces in that workspace and ask before creating one; when the user agrees, create it with the same lists, statuses and tags as the sibling they pick.
3. **Copy what is there.** Read that space's lists (the one holding app work becomes `default_list`), statuses, tags and members. Build `statuses` from the space's own status names, mapped onto the backlog boxes (`[ ]` open, `[~]` in progress, `[r]` review, `[q]` QA, `[x]` done, `[-]` cancelled, `[!]` needs decision, `[p]` parked) with ranks in the board's order. If the board has no review or QA status, offer to add `in review` and `qa` (after a yes; `space_status` operator, or the user adds them in ClickUp) and add their rows. Tags go into `tags` as they are; never add a tag the board does not have without asking.
4. **Token.** One Keychain entry per workspace, shared by its projects: `clickup-<workspace>` (for example `clickup-glavion`). If `security find-generic-password -s clickup-<workspace> -w >/dev/null` fails, tell the user to create a personal token in ClickUp (Settings, Apps, API token) and store it themselves with `security add-generic-password -a "$USER" -s clickup-<workspace> -w` (it prompts; never paste the token in chat). Bulk work runs through `pm_sync` and this token, not the MCP: the MCP allows about 100 calls a day.
5. **Who you are.** `clickup_get_user` gives the user's id. Write `assignees` with that id for the parts they work on only: the area tags (`frontend`, `backend`) and the top folders their stories touch (`webapp`, `backend`, `vienna`), or `"*"` when every story in these backlogs is theirs (check a few `**Touches:**` lines; paths like `src/...` mean the backlog belongs to one app, so use `"*"` if that app is theirs). Never assign anyone else; leave other parts empty. Set `mcp_scope` (step 2 of setup) only if the MCP server is not connected yet.
6. **Preview, then apply.** Set `"pm": "clickup"` and the `clickup` block (team, space, default_list, `token_keychain_service`), then run `pm_sync sync` (dry run). Report the counts: `match card` (existing cards adopted, by story id tag, by an old id-first name or by exact title; `title and text kept` means someone else wrote the card and the sync never rewrites it). Read the open stories' titles and card text first and fix any `card text mentions` warning. A backlog that links a card by URL is a match too: put the task id in `map_file` under the story id, and `"<id>#text": "theirs"` when someone else wrote it. Then report, `create` (open work with no card), done stories left without a card, `describe`, `assign`. Wait for a yes, then `pm_sync sync --apply`, then run `pm_sync sync` once more: matched cards now get their id tag, status and assignee (and title and description when the sync wrote them), and a third dry run should plan 0 changes.
7. **Then offer**, one line each: How to test blocks for open stories that lack them (the sync lists them); the `pm-sync` workflow per repo (setup step 8); a `specs/backlogs/README.md` index if the project has none.
8. **Report** in this shape and nothing longer:

   ```
   Workspace / space / list: <names>
   Backlog files: <n> files, <open> open stories, <done> done
   Cards: <matched> matched, <created> created, <skipped> done left without a card
   Assigned to you: <n> (<parts>)
   Status: <the pm_sync status table>
   Next: <warnings to fix, or "none">
   ```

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
- No story, epic or issue ids in a card's title or text; the id is a tag.
- Tags and assignees only from `pm.json` (the story id tag is added by the sync and is not listed there). Never remove a tag, person or link someone set in the PM.
- Never print, store or ask for a token in chat.
- Use the user's words for features; plain language in stories.
