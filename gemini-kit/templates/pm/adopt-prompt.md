# Connect this project's backlog to ClickUp

Paste everything below the line into Claude Code (or your agent) at the project root. Fill in the three lines, or leave any of them blank and the agent asks.

---

Connect this project's backlog to our ClickUp board.

- Workspace: <Glavion | TechNation | other>
- App: <app name as it appears in ClickUp, e.g. AlphaSpace, Soda, Tails, Whistler>
- I work on: <frontend | backend | mobile | a folder such as webapp or vienna | all>

Do it in this order and stop at each question:

1. **Update the kit in this project.** Find which kit installed it (`.claude/` means claude-kit, `.agents/` means agent-kit; the kits live in `~/Projects/ai/`). Before syncing, check that `.claude/rules.md` (or the agent's rules file) contains the line `<!-- kit-managed above — project rules below -->`. If it doesn't, stop and show me the project-specific rules that a sync would drop, and wait for my answer. Otherwise run the kit's sync script on this folder, e.g. `bash ~/Projects/ai/claude-kit/claude-sync.sh .`, and confirm the `/x-backlog` skill and `scripts/pm/pm_sync.py` are now installed.
2. **Run `/x-backlog adopt <workspace> <app> <what I work on>`** with the values above. It must:
   - use the backlogs that already exist (any format: dated files, one `BACKLOG.md`, sprint files) and not move or rename them;
   - match cards that already exist in ClickUp instead of creating duplicates;
   - create cards only for stories that are not done yet;
   - copy the space's own statuses, lists and tags, and add review and QA statuses only if they are missing and I say yes;
   - assign me only to the stories in my part, and nobody else;
   - show me the dry run before applying anything, and never print or store my token in chat.
3. **End with the adopt report** (space and list, cards matched, created and skipped, cards assigned to me, the status table) and the next steps it suggests.
