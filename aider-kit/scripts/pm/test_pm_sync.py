"""Unit tests for pm_sync.py: parser, status merge, rewrite, planning and status table. No network."""
import contextlib, io, os, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pm_sync as ps  # noqa: E402

FIXTURE = """# Test backlog

## Execution order

| Order | Story | Why now |
|---|---|---|
| 1 | E28-S2 | first |
| 2 | E28-S1, E29-S1 to E29-S2 | then |

## Epic 28: feature switches

### E28-S1 - Switch registry

- [ ] **Not done**

As an admin, I want switches, so that rollout is safe.

- Given a switch is off / When I open Settings / Then the screen is hidden.
- Given no permission / When I toggle / Then I see "Not allowed".

**Depends on:** E28-S2
**Touches:** `api/app/`, `web/src/`
**Tags:** backend, `feature`, made-up
**Assignee:** backend
**Links:** E29-S1

**Tests:** registry returns switches.

**How to test**

1. Start: `make up`. Go to http://localhost:3000/settings.
2. Click **Switches** -> expect the list of switches.

```
curl -s localhost:8000/switches
```

3. Failure case: sign in as a viewer and toggle -> expect "Not allowed".

**QA checklist**

- [ ] list shows

### E28-S2 - App reads switches

- [x] **Done** (2026-12-24, committed abc1234 on phase-2)

As a user, I want hidden screens.

**Depends on:** none

## Epic 29: accounts

### E29-S1 - Signup

- [!] **Needs decision**

As a new user, I want three starts.

**Assignee:** nobody-known

### E29-S2 - Switcher

- [ ] **Not done**

As a user, I want to switch.

## Rules

- [ ] not a story status
"""

OTHER = """# Delivery backlog

## How to use this file

```markdown
#### E9-S9 - Example only
- [ ] **Not done**
```

## Epic status

| Epic | Status |
|---|---|
| E0 | open |

## E0 Foundations

#### E0-S1 - Branch and backlog

- [x] **Done** (2026-09-28, mobile ef85a25)

#### E0-S2 - Login screen

- [ ] **Not done**

**Touches:** `webapp/src/app/`

## Epic 1: Platform upgrade

### Epic 1 execution order

#### E1-S1 - Upgrade the SDK

- [ ] **Not done**

**Touches:** `webapp/package.json`, `backend/composer.json`

#### ADD-18 - A shopper deletes their account

- [x] **Done 2026-12-03** (on `mall/s09`)
"""

WRAPPED = """# Wrapped backlog

#### E5-S1 - Change a phone with a code

- [ ] **Not done**

As a signed-in shopper, I want to change my phone with a code,
so that couriers can reach me
now that phone sign-in is gone.

- Given a valid code / When I confirm / Then the new phone is saved
  and every other device is signed out
  within a minute.
- Given a wrong code / When I confirm / Then I see "Code not valid".
- Given five wrong codes / When I try again / Then I am locked out
for ten minutes.

**Touches:** `specs/mall/plan.md` (refund row),
`docs/notes.md`; and:
- `backend/app/Services/OtpService.php`
  - new method `verify`

**How to test**

1. Ask for a code. The log shows it.

#### E5-S2 - Next story

- [ ] **Not done**

As a shopper, I want a second story, so that parsing goes on.
"""

CFG = {"pm": "clickup", "clickup": {"default_list": "L1"},
       "tags": {"areas": ["backend", "frontend"], "types": ["feature", "bug"], "repos": ["api", "web"]},
       "assignees": {"backend": "42", "frontend": ""}}


def task(name, status, parent=None, **kw):
    return {"name": name, "status": status, "parent": parent, "tags": kw.get("tags", []),
            "assignees": kw.get("assignees", []), "depends_on": kw.get("depends_on", []),
            "links": kw.get("links", []), "description": kw.get("description", "")}


class Board:
    """In-memory PM adapter."""

    name = "ClickUp"

    def __init__(self, tasks=None):
        self.tasks = tasks or {}

    def create_task(self, list_id, body):
        tid = f"n{len(self.tasks)}"
        self.tasks[tid] = task(body["name"], body["status"], body.get("parent"), tags=list(body["tags"]),
                               assignees=[str(i) for i in body.get("assignees", [])],
                               description=body.get("markdown_description", ""))
        return tid

    def update_task(self, tid, body):
        for key, value in body.items():
            self.tasks[tid]["description" if key == "markdown_description" else key] = value

    def add_tag(self, tid, tag):
        self.tasks[tid]["tags"].append(tag)

    def add_assignees(self, tid, ids):
        self.tasks[tid]["assignees"] += ids

    def add_dependency(self, tid, other):
        self.tasks[tid]["depends_on"].append(other)

    def add_link(self, tid, other):
        self.tasks[tid]["links"].append(other)


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.file = Path(self.dir.name) / "2026-12-24-test.md"
        self.file.write_text(FIXTURE)
        self.st = ps.Statuses()

    def tearDown(self):
        self.dir.cleanup()

    def test_parser_reads_epics_stories_status_and_fields(self):
        epics, stories = ps.parse_backlog(self.file)
        self.assertEqual(epics, {"E28": "feature switches", "E29": "accounts"})
        self.assertEqual([s["id"] for s in stories], ["E28-S1", "E28-S2", "E29-S1", "E29-S2"])
        self.assertEqual([s["box"] for s in stories], [" ", "x", "!", " "])
        s1 = stories[0]
        self.assertEqual(s1["tags"], ["backend", "feature", "made-up"])
        self.assertEqual(s1["assignee"], ["backend"])
        self.assertEqual(s1["depends_on"], ["E28-S2"])
        self.assertEqual(s1["links"], ["E29-S1"])
        self.assertEqual(stories[1]["depends_on"], [])
        self.assertEqual(ps.repo_tags(s1["touches"], ["api", "web", "other"]), ["api", "web"])
        self.assertTrue(s1["story"].startswith("As an admin"))

    def test_execution_order_expands_ranges(self):
        self.assertEqual(ps.execution_order(self.file), ["E28-S2", "E28-S1", "E29-S1", "E29-S2"])

    def test_merge_forward_wins_and_never_moves_back(self):
        m = self.st.merge
        self.assertEqual(m("done", "in review"), ("push", "done"))
        self.assertEqual(m("to do", "qa"), ("pull", "qa"))
        self.assertEqual(m("in progress", "to do"), ("push", "in progress"))
        self.assertIsNone(m("to do", "to do"))
        self.assertIsNone(m("to do", "blocked"))
        self.assertEqual(m("to do", "Some Custom"), ("push", "to do"))

    def test_merge_cancelled_wins_either_side(self):
        self.assertEqual(self.st.merge("done", "closed"), ("pull", "closed"))
        self.assertEqual(self.st.merge("closed", "done"), ("push", "closed"))

    def test_merge_prefer_backlog_moves_back(self):
        self.assertEqual(self.st.merge("to do", "done", prefer="backlog"), ("push", "to do"))

    def test_custom_status_table(self):
        st = ps.Statuses([{"box": " ", "label": "Todo", "pm": "backlog", "rank": 0},
                          {"box": "x", "label": "Done", "pm": "shipped", "rank": 1}])
        self.assertEqual(st.merge("backlog", "shipped"), ("pull", "shipped"))
        self.assertEqual(st.pm("x"), "shipped")

    def test_rewrite_changes_only_the_status_line(self):
        _, stories = ps.parse_backlog(self.file)
        before = self.file.read_text().splitlines()
        ps.rewrite_status(self.file, stories[0]["line_no"], "QA", "q", "ClickUp", "2026-12-24")
        after = self.file.read_text().splitlines()
        changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
        self.assertEqual(changed, [stories[0]["line_no"]])
        self.assertEqual(after[stories[0]["line_no"]], "- [q] **QA** (synced from ClickUp 2026-12-24)")

    def test_plan_creates_with_known_tags_and_assignees_and_warns_on_unknown(self):
        mapping = {"E28": "epic28", "E29": "list:123"}
        ops, warnings = ps.plan([self.file], mapping, {}, {**CFG, "sync": {"create_done": True}}, self.st)
        create = next(a for a in ops if a["op"] == "create" and a["story"]["id"] == "E28-S1")
        self.assertEqual(create["tags"], ["e28-s1", "backend", "feature"])
        self.assertEqual(create["assignees"], ["42"])
        self.assertTrue(any("made-up" in w for w in warnings))
        self.assertTrue(any("nobody-known" in w for w in warnings))
        self.assertIn(("depend", "E28-S1", "E28-S2"), [(a["op"], a.get("sid"), a.get("other")) for a in ops])
        self.assertIn(("link", "E28-S1", "E29-S1"), [(a["op"], a.get("sid"), a.get("other")) for a in ops])

    def test_plan_links_existing_tasks_and_only_adds(self):
        mapping = {"E28": "epic28", "E29": "list:123", "E28-S1": "t1", "E28-S2": "t2",
                   "E29-S1": "t3", "E29-S2": "t4"}
        tasks = {"t1": task("Switch registry", "parked", "other", tags=["e28-s1", "backend", "hand-added"],
                            assignees=["7"], depends_on=["t2"]),
                 "t2": task("App reads switches", "in review", "epic28", tags=["e28-s2"]),
                 "t3": task("Signup", "needs decision", links=["t1"], tags=["e29-s1"]),
                 "t4": task("Switcher", "to do", tags=["e29-s2"])}
        ops, _ = ps.plan([self.file], mapping, tasks, {**CFG, "sync": {"description": False}}, self.st)
        kinds = sorted((a["op"], a["sid"]) for a in ops)
        self.assertEqual(kinds, [("assign", "E28-S1"), ("push", "E28-S1"), ("push", "E28-S2"),
                                 ("reparent", "E28-S1"), ("tag", "E28-S1")])
        self.assertEqual(next(a for a in ops if a["op"] == "tag")["tag"], "feature")

    def test_plan_pulls_forward_status_and_creates_missing_epic(self):
        mapping = {"E28-S1": "t1"}
        tasks = {"t1": task("E28-S1 Switch registry", "qa")}
        ops, _ = ps.plan([self.file], mapping, tasks, {"sync": {"dependencies": False, "links": False}}, self.st)
        self.assertIn(("create_epic", "E28"), [(a["op"], a.get("epic")) for a in ops])
        pull = next(a for a in ops if a["op"] == "pull")
        self.assertEqual((pull["sid"], pull["box"], pull["label"]), ("E28-S1", "q", "QA"))

    def test_parser_reads_acceptance_and_how_to_test(self):
        _, stories = ps.parse_backlog(self.file)
        s1 = stories[0]
        self.assertEqual(len(s1["accept"]), 2)
        self.assertTrue(s1["how_to_test"].startswith("1. Start: `make up`"))
        self.assertIn("curl -s localhost:8000/switches", s1["how_to_test"])
        self.assertTrue(s1["how_to_test"].endswith('expect "Not allowed".'))
        self.assertNotIn("QA checklist", s1["how_to_test"])
        self.assertIsNone(stories[1]["how_to_test"])

    def test_card_description_carries_steps_and_nothing_local(self):
        _, stories = ps.parse_backlog(self.file)
        text, digest = ps.card_description(stories[0])
        self.assertIn("**Acceptance**", text)
        self.assertIn("**How to test**\n\n1. Start", text)
        for local in (digest, "backlog", str(self.file), "E28"):
            self.assertNotIn(local, text)
        self.assertTrue(ps.card_description(stories[1])[0].endswith("Not written yet."))
        goal = {**stories[1], "story": "", "goal": "hide unfinished screens."}
        self.assertTrue(ps.card_description(goal)[0].startswith("Hide unfinished screens."))

    def test_plan_describes_only_when_story_text_changed(self):
        _, stories = ps.parse_backlog(self.file)
        cfg = {**CFG, "sync": {"dependencies": False, "links": False}}
        mapping = {"E28": "epic28", "E28-S1": "t1", "E28-S1#text": ps.card_description(stories[0])[1]}
        tasks = {"t1": task("Switch registry", "to do", "epic28", tags=["e28-s1", "backend", "feature"],
                            assignees=["42"])}
        ops, _ = ps.plan([self.file], mapping, tasks, cfg, self.st)
        self.assertNotIn(("describe", "E28-S1"), [(a["op"], a.get("sid")) for a in ops])
        self.file.write_text(self.file.read_text().replace("expect the list of switches", "expect 3 switches"))
        ops, _ = ps.plan([self.file], mapping, tasks, cfg, self.st)
        self.assertIn(("describe", "E28-S1"), [(a["op"], a.get("sid")) for a in ops])

    def test_missing_how_to_test_warns_and_still_creates(self):
        ops, warnings = ps.plan([self.file], {"E29": "list:1"}, {}, CFG, self.st)
        self.assertIn("E29-S2", [a["story"]["id"] for a in ops if a["op"] == "create"])
        self.assertTrue(any(w.startswith("E29-S2: no How to test") for w in warnings))
        self.assertFalse(any(w.startswith("E28-S2: no How to test") for w in warnings))  # done
        self.assertFalse(any(w.startswith("E28-S1: no How to test") for w in warnings))

    def test_other_formats_four_hash_stories_e0_epics_fences_and_custom_ids(self):
        f = Path(self.dir.name) / "BACKLOG.md"
        f.write_text(OTHER)
        ps.configure({"story_id": r"(?:E\d+-S\d+|ADD-\d+)"})
        try:
            epics, stories = ps.parse_backlog(f)
        finally:
            ps.configure({})
        self.assertEqual([s["id"] for s in stories], ["E0-S1", "E0-S2", "E1-S1", "ADD-18"])
        self.assertEqual(epics, {"E0": "Foundations", "E1": "Platform upgrade"})
        self.assertEqual([s["box"] for s in stories], ["x", " ", " ", "x"])
        self.assertEqual(stories[3]["epic"], "")
        self.assertEqual(stories[1]["touches"], "**Touches:** `webapp/src/app/`")

    def _wrapped(self):
        f = Path(self.dir.name) / "wrapped.md"
        f.write_text(WRAPPED)
        return ps.parse_backlog(f)[1]

    def test_wrapped_story_and_acceptance_are_joined(self):
        s1 = self._wrapped()[0]
        self.assertEqual(s1["story"], "As a signed-in shopper, I want to change my phone with a code, "
                                      "so that couriers can reach me now that phone sign-in is gone.")
        self.assertEqual(s1["accept"], [
            "- Given a valid code / When I confirm / Then the new phone is saved and every other device "
            "is signed out within a minute.",
            '- Given a wrong code / When I confirm / Then I see "Code not valid".',
            "- Given five wrong codes / When I try again / Then I am locked out for ten minutes.",
        ])

    def test_wrapped_touches_feed_assignees(self):
        s1 = self._wrapped()[0]
        self.assertIn("backend", ps.touched_folders(s1["touches"]))
        self.assertTrue(s1["touches"].startswith("**Touches:** `specs/mall/plan.md`"))
        self.assertEqual(ps.resolve_assignees(s1, {"assignees": {"backend": "42"}}), (["42"], []))

    def test_continuation_stops_at_blank_field_and_heading(self):
        s1, s2 = self._wrapped()
        self.assertEqual(s1["how_to_test"], "1. Ask for a code. The log shows it.")
        self.assertNotIn("How to test", s1["touches"])
        self.assertEqual(s2["id"], "E5-S2")
        self.assertEqual(s2["story"], "As a shopper, I want a second story, so that parsing goes on.")

    def test_adopt_skip_done_and_default_assignee(self):
        f = Path(self.dir.name) / "BACKLOG.md"
        f.write_text(OTHER)
        cfg = {"assignees": {"webapp": "9"}, "sync": {"dependencies": False, "links": False}}
        tasks = {"t9": task("E0-S2 Login screen", "to do"), "e1": task("Platform upgrade", "to do")}
        ops, warnings = ps.plan([f], {}, tasks, cfg, self.st)
        got = [(a["op"], a.get("sid") or a.get("epic") or a["story"]["id"]) for a in ops]
        self.assertIn(("adopt", "E0-S2"), got)
        self.assertIn(("adopt", "E1"), got)
        self.assertIn(("create", "E1-S1"), got)
        self.assertNotIn(("create", "E0-S1"), got)  # done, no card
        self.assertIn(("create_epic", "E0"), got)  # E0-S2 has a card, so its epic needs one
        create = next(a for a in ops if a["op"] == "create")
        self.assertEqual(create["assignees"], ["9"])
        self.assertTrue(any("done or cancelled" in w for w in warnings))
        everyone = ps.resolve_assignees({"assignee": [], "tags": [], "touches": "`src/app/x.tsx`"},
                                        {"assignees": {"*": "5", "backend": "7"}})
        self.assertEqual(everyone, (["5"], []))

    def test_match_order_tag_then_old_name_then_title(self):
        tasks = {"a": task("Login", "to do"), "b": task("E1-S1 Login", "to do"),
                 "c": task("Anything", "to do", tags=["e1-s1"])}
        self.assertEqual(ps.find_task("E1-S1", "Login", tasks, set()), "c")
        self.assertEqual(ps.find_task("E1-S1", "Login", tasks, {"c"}), "b")
        self.assertEqual(ps.find_task("E1-S1", "Login", tasks, {"b", "c"}), "a")

    def test_warns_when_card_text_mentions_a_story_id(self):
        self.file.write_text(self.file.read_text().replace("so that rollout is safe", "so that E29-S1 is safe"))
        _, warnings = ps.plan([self.file], {}, {}, CFG, self.st)
        self.assertTrue(any(w.startswith("E28-S1: the card text mentions E29-S1") for w in warnings))

    def sync(self, board, mapping, cfg):
        """One plan + apply round against an in-memory board; returns the planned actions."""
        ops, _ = ps.plan([self.file], mapping, board.tasks, cfg, self.st)
        ps.apply(ops, mapping, cfg, board, "2026-12-28", Path(self.dir.name) / "map.json")
        return ops

    def test_board_shows_no_ids_and_settles(self):
        board, mapping, cfg = Board(), {}, {**CFG, "sync": {"create_done": True}}
        self.sync(board, mapping, cfg)
        for t in board.tasks.values():
            self.assertNotRegex(t["name"] + t["description"], r"E\d+|S\d+|backlog")
        by_tag = {tag: t["name"] for t in board.tasks.values() for tag in t["tags"]}
        self.assertEqual((by_tag["e28"], by_tag["e28-s1"]), ("feature switches", "Switch registry"))
        self.assertEqual(self.sync(board, mapping, cfg), [])
        # A lost map file is rebuilt from the tags without creating anything.
        mapping = {}
        self.assertEqual({a["op"] for a in self.sync(board, mapping, cfg)} - {"adopt", "depend", "link"}, set())
        self.assertNotIn(ps.THEIRS, mapping.values())
        self.sync(board, mapping, cfg)
        self.assertEqual(self.sync(board, mapping, cfg), [])

    def test_old_cards_lose_the_id_and_footer(self):
        board = Board({"e": task("E28 feature switches", "to do"),
                       "t": task("E28-S1 Switch registry", "to do", "e",
                                 description="old text\n\nbacklog-sync: 0123456789")})
        mapping = {}
        for _ in range(2):
            self.sync(board, mapping, CFG)
        self.assertEqual((board.tasks["e"]["name"], board.tasks["t"]["name"]), ("feature switches", "Switch registry"))
        self.assertNotIn("backlog-sync", board.tasks["t"]["description"])
        self.assertIn("e28-s1", board.tasks["t"]["tags"])
        self.assertEqual(self.sync(board, mapping, CFG), [])

    def test_a_teammates_card_keeps_its_title_and_text(self):
        board = Board({"t": task("switch  registry", "qa", description="Steps to reproduce")})
        mapping = {}
        for _ in range(3):
            self.sync(board, mapping, CFG)
        card = board.tasks["t"]
        self.assertEqual((card["name"], card["description"]), ("switch  registry", "Steps to reproduce"))
        self.assertIn("e28-s1", card["tags"])
        self.assertEqual(mapping["E28-S1#text"], ps.THEIRS)
        self.assertIn("- [q] **QA**", self.file.read_text())

    def test_backlog_files_globs(self):
        root = Path(self.dir.name)
        (root / "specs" / "mall" / "backlog").mkdir(parents=True)
        for name in ["specs/BACKLOG.md", "specs/mall/backlog/sprint-01.md", "specs/notes.md"]:
            (root / name).write_text("# x\n")
        cwd = Path.cwd()
        os.chdir(root)
        try:
            got = ps.backlog_files({"backlog_dir": "specs/backlogs",
                                    "backlog_files": ["specs/BACKLOG.md", "specs/mall/backlog/sprint-*.md"]})
        finally:
            os.chdir(cwd)
        self.assertEqual([p.as_posix() for p in got], ["specs/BACKLOG.md", "specs/mall/backlog/sprint-01.md"])

    def test_status_table(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ps.cmd_status({}, [self.file])
        row = out.getvalue().splitlines()[2]
        self.assertEqual(row, "| 2026-12-24-test.md | 2 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | E28-S1, E29-S2 |")

    def test_sync_without_adapter_is_files_only(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ps.cmd_sync({"pm": "linear"}, [self.file], False, None)
        self.assertIn("no sync adapter yet", out.getvalue())


if __name__ == "__main__":
    unittest.main()
