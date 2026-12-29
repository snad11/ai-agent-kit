# {{PROJECT_NAME}} backlogs

> **These files are the source of truth.** Every epic and story, its order and its status live here. The PM board named in `specs/pm.json` (if any) is the mirror: same stories, same statuses. Keep them in step with the sync below; never change a status only in the PM.

Each backlog is a file for one area of work: the stories that deliver it, their execution order, and what turned up along the way. Work the newest open backlog first, then go back to older open ones.

**Start here:** open the newest open backlog and scroll to its `## Execution order`.

## Index

| Backlog | Area | Created | Status | Stories done |
|---|---|---|---|---|

## Conventions

- **Add work with `/x-backlog <what you want>`.** It appends to the backlog that owns the area, or opens a new dated file `YYYY-MM-DD-<slug>.md`, rewrites the execution order, updates this index and syncs the PM.
- **Numbering is global.** Epics and stories continue from the previous backlog (next free: E1), so an id never means two things.
- **Ids stay out of the code.** `E1-S1` is fine in `specs/`; it never goes into code, comments, tests, docs or commit messages (Q-17, Q-18). On the PM board it is only a tag (`e1-s1`): card titles and text use plain words, because people there don't have these files.
- **A product decision updates the backlog that owns the area:** a dated `## Update YYYY-MM-DD: product decisions` section with the decisions, the stories they change and any new stories.
- **Tags and assignees** come only from `specs/pm.json` (`tags`, `assignees`). A story with a tag or person not listed there keeps it in the file; the sync warns and leaves it off the PM until someone adds it to `pm.json` and the PM.
- **Story status** is the checkbox line right under the story heading:

  | Line | Meaning | PM status |
  |---|---|---|
  | `- [ ] **Not done**` | ready to start | to do |
  | `- [~] **In progress**` | being worked on | in progress |
  | `- [r] **In review**` | PR open | in review |
  | `- [q] **QA**` | merged into the integration branch | qa |
  | `- [x] **Done** (YYYY-MM-DD, committed <sha> on <branch>)` | committed | done |
  | `- [!] **Needs decision**` | waits on a product decision | needs decision |
  | `- [p] **Parked**` | later phase | parked |
  | `- [-] **Cancelled**` | dropped or a duplicate | closed |

  The PM column is the default; `specs/pm.json` `statuses` holds this project's real names.

## Sync with the PM

```bash
# <scripts> is the kit scripts folder: .agents/scripts or .claude/scripts
python3 -I <scripts>/pm/pm_sync.py status          # counts per backlog and what's next
python3 -I <scripts>/pm/pm_sync.py sync            # dry run: list what would change
python3 -I <scripts>/pm/pm_sync.py sync --apply    # create tasks, push names, statuses, tags, people, links; pull newer statuses
python3 -I <scripts>/pm/pm_sync.py tag-pr E1-S1 <repo> <pr number>   # link a story to its pull request
```

- The status that is further along wins, on either side. Cancelled wins on either side. Nothing moves backwards; to move a story back on purpose, add `--prefer backlog`.
- The sync only adds tags, assignees, dependencies and links. What someone set by hand in the PM stays.
- The card description comes from the story: the usage story, its Given / When / Then lines and its **How to test** steps. Keep ids and file paths out of those parts; blockers belong in the status line. The backlog owns this text, so when it changes in the file the next sync rewrites the card. A card someone else wrote keeps its own title and text. Put discussion in PM comments, not in the description.
- Every story has a **How to test** block above its QA checklist: where to start, numbered actions with what should appear, and one failure case. It is a plan when the story is written; `/x-implement` replaces it with the real steps at Done, and the sync puts them on the card. A story without one still syncs, with a warning.
- **Depends on** becomes a "waiting on" dependency in the PM; **Links** becomes a task link.
- When a pull request opens or merges, the `pm-sync` workflow moves tasks tagged `pr-<repo>-<n>` (map in the `PM_BRANCH_STATUS` repo variable).
- Run the sync at the start of a session and after every status change.
- Backlogs in another shape (one `specs/BACKLOG.md`, sprint files, `#### E1-S2 - Title` headings, other ids) sync too: list them in `pm.json` `backlog_files` and set `story_id`. `/x-backlog adopt` works these out and matches the cards that already exist.
- Stories already Done or Cancelled get no new card (`sync.create_done` turns that on). A story with no **Assignee:** line goes to the `pm.json` `assignees` entry for its tags or for the folders in its **Touches:** line (`"*"` for every story), so each person is assigned only their own part.

## Closing a backlog

A backlog is done when every story is ticked `Done`, or moved to a later backlog with a note on its status line. Then set its header to `**Status:** Done (YYYY-MM-DD)` and its row above to `Done YYYY-MM-DD`.
