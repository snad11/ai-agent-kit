"""Unit tests for pm_sync.py: parser, status merge, rewrite, planning and status table. No network."""
import contextlib, io, sys, tempfile, unittest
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

CFG = {"pm": "clickup", "clickup": {"default_list": "L1"},
       "tags": {"areas": ["backend", "frontend"], "types": ["feature", "bug"], "repos": ["api", "web"]},
       "assignees": {"backend": "42", "frontend": ""}}


def task(name, status, parent=None, **kw):
    return {"name": name, "status": status, "parent": parent, "tags": kw.get("tags", []),
            "assignees": kw.get("assignees", []), "depends_on": kw.get("depends_on", []),
            "links": kw.get("links", []), "description": kw.get("description", "")}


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
        ops, warnings = ps.plan([self.file], mapping, {}, CFG, self.st)
        create = next(a for a in ops if a["op"] == "create" and a["story"]["id"] == "E28-S1")
        self.assertEqual(create["tags"], ["backend", "feature"])
        self.assertEqual(create["assignees"], ["42"])
        self.assertTrue(any("made-up" in w for w in warnings))
        self.assertTrue(any("nobody-known" in w for w in warnings))
        self.assertIn(("depend", "E28-S1", "E28-S2"), [(a["op"], a.get("sid"), a.get("other")) for a in ops])
        self.assertIn(("link", "E28-S1", "E29-S1"), [(a["op"], a.get("sid"), a.get("other")) for a in ops])

    def test_plan_links_existing_tasks_and_only_adds(self):
        mapping = {"E28": "epic28", "E29": "list:123", "E28-S1": "t1", "E28-S2": "t2",
                   "E29-S1": "t3", "E29-S2": "t4"}
        tasks = {"t1": task("E28-S1 Switch registry", "parked", "other", tags=["backend", "hand-added"],
                            assignees=["7"], depends_on=["t2"]),
                 "t2": task("E28-S2 App reads switches", "in review", "epic28"),
                 "t3": task("E29-S1 Signup", "needs decision", links=["t1"]),
                 "t4": task("E29-S2 Switcher", "to do")}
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

    def test_card_description_carries_steps_and_hash(self):
        _, stories = ps.parse_backlog(self.file)
        text, digest = ps.card_description(stories[0], self.file)
        self.assertIn("**Acceptance**", text)
        self.assertIn("**How to test**\n\n1. Start", text)
        self.assertTrue(text.endswith(f"backlog-sync: {digest}"))
        self.assertIn("not written yet", ps.card_description(stories[1], self.file)[0])

    def test_plan_describes_only_when_story_text_changed(self):
        mapping = {"E28": "epic28", "E28-S1": "t1"}
        _, stories = ps.parse_backlog(self.file)
        cfg = {**CFG, "sync": {"dependencies": False, "links": False}}
        current = ps.card_description(stories[0], self.file)[0]
        tasks = {"t1": task("E28-S1 Switch registry", "to do", "epic28", tags=["backend", "feature"],
                            assignees=["42"], description=current)}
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
