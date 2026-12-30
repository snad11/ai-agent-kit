"""Keep the backlog files (source of truth) and the project's PM board (mirror) in step.

Reads specs/pm.json (or $PM_CONFIG). Backlog files come from its "backlog_files" globs
(default <backlog_dir>/20*.md). A story is a `### ` or `#### ` heading starting with a story id
("story_id" regex, default E<n>-S<m>); epics are `## Epic <n>: Title` or `## E<n> Title`.
Fenced code blocks are skipped. Per story it:
  - matches an existing PM task by its story id tag (e1-s2), by an old "E1-S2 title" name, or by
    its exact title,
  - otherwise creates the task (subtask of its epic task); a Done or Cancelled story with no
    task gets none unless sync.create_done is true,
  - names the card with the plain story title and keeps the story id as a tag only: people reading
    the board never see ids, file paths or sync marks in a title or description,
  - pushes the name and the parent epic,
  - merges the status: the side further along wins, a status marked "wins" (Cancelled) wins on
    either side, nothing moves backwards unless --prefer backlog is given,
  - adds the story's **Tags:**, **Assignee:**, **Depends on:** and **Links:** to the task.
    It only ever adds: tags, people and links set by hand in the PM stay,
  - writes the card description from the story: the usage story (or **Goal:** line), its
    Given / When / Then lines and its **How to test** steps; a usage story, Given line or
    **Touches:** line wrapped over several lines is read in full. When that text changes in the file (a
    hash in the map file under "<id>#text" tells), the next sync rewrites it. A card somebody else
    wrote is marked "theirs" there: its title and description are never touched.
A status pulled from the PM rewrites only that story's status line in the backlog file.

Usage (run from the project root):
  python3 -I <scripts>/pm/pm_sync.py status                 counts per backlog + next stories
  python3 -I <scripts>/pm/pm_sync.py sync                   dry run: print the planned changes
  python3 -I <scripts>/pm/pm_sync.py sync --apply           make the changes
  python3 -I <scripts>/pm/pm_sync.py sync --file <backlog>  limit to one backlog file
  python3 -I <scripts>/pm/pm_sync.py sync --prefer backlog  push backlog statuses even backwards
  python3 -I <scripts>/pm/pm_sync.py tag-pr <story> <repo> <number>   tag a task pr-<repo>-<n>

The API token comes from $CLICKUP_TOKEN or the macOS Keychain service named in pm.json.
It is never printed or written.
"""
import argparse, datetime, hashlib, json, os, re, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

DEFAULT_CONFIG = "specs/pm.json"

# Used when pm.json has no "statuses" list. rank orders "further along"; wins beats every rank.
DEFAULT_STATUSES = [
    {"box": "p", "label": "Parked", "pm": "parked", "rank": 0},
    {"box": "!", "label": "Needs decision", "pm": "needs decision", "rank": 1},
    {"box": " ", "label": "Not done", "pm": "to do", "rank": 2, "aliases": ["blocked"]},
    {"box": "~", "label": "In progress", "pm": "in progress", "rank": 3},
    {"box": "r", "label": "In review", "pm": "in review", "rank": 4},
    {"box": "q", "label": "QA", "pm": "qa", "rank": 5},
    {"box": "x", "label": "Done", "pm": "done", "rank": 6},
    {"box": "-", "label": "Cancelled", "pm": "closed", "rank": 7, "wins": True},
]

DEFAULT_STORY_ID = r"E\d+-S\d+"
# "## Epic 28: title", "## Epic 3 - title", "### Epic 22 execution order", "## E0 Foundations"
EPIC_RE = re.compile(r"^#{2,3} (?:Epic\s+(\d+)|E(\d+))\b\s*[:\-\u2013]?\s*(.*?)\s*$")
EPIC_OF_RE = re.compile(r"^E(\d+)-S\d+$")
HEADING_RE = re.compile(r"^(#{1,6}) ")
STATUS_RE = re.compile(r"^- \[(.)\] \*\*([^*]+)\*\*(.*)$")
FIELD_RE = re.compile(r"^\*\*(Goal|Touches|Tags|Assignee|Depends on|Links):\*\*\s*(.*)$")
HOW_TO_TEST_RE = re.compile(r"^\*\*How to test( it)?:?\*\*:?\s*$", re.I)
BLOCK_END_RE = re.compile(r"^(\*\*[^*]+\*\*|#{1,6} )")
ACCEPT_RE = re.compile(r"^- (Given|When|Then)\b")
# A wrapped usage story, Given line or Touches list ends at a blank line, a field, a heading or a fence.
CONT_END_RE = re.compile(r"^(\s*$|\*\*|#{1,6} |\s*```)")
OLD_SYNC_LINE = "backlog-sync:"  # footer that older versions wrote on the cards they own
THEIRS = "theirs"
RANGE_RE = re.compile(r"\b(E\d+)-S(\d+) to (?:E\d+-)?S(\d+)\b")
STORY_RE = ID_RE = None


def configure(cfg):
    """Build the story patterns from pm.json "story_id" (a regex for one story id)."""
    global STORY_RE, ID_RE
    pattern = cfg.get("story_id") or DEFAULT_STORY_ID
    STORY_RE = re.compile(rf"^(#{{3,4}}) ((?:{pattern}))\s*[-\u2013:]\s*(.*?)\s*$")
    ID_RE = re.compile(rf"(?<![\w-])(?:{pattern})(?![\w-])")


configure({})


class Statuses:
    """The project's status table: backlog checkbox char <-> PM status name, with merge ranks."""

    def __init__(self, rows=None):
        rows = rows or DEFAULT_STATUSES
        self.by_box = {r["box"]: r for r in rows}
        self.by_pm = {}
        for r in rows:
            self.by_pm[r["pm"].lower()] = r
            for a in r.get("aliases", []):
                self.by_pm[a.lower()] = r

    def pm(self, box):
        return self.by_box[box]["pm"].lower()

    def label(self, box):
        return self.by_box[box]["label"]

    def merge(self, backlog_status, pm_status, prefer=None):
        """Decide one sync step for a status pair. Returns ("push"|"pull", status) or None."""
        b, c = backlog_status.lower(), (pm_status or "").lower()
        rb, rc = self.by_pm.get(b), self.by_pm.get(c)
        if b == c or (rb is not None and rb is rc):
            return None
        if prefer == "backlog":
            return ("push", b)
        if rb and rb.get("wins"):
            return ("push", b)
        if rc and rc.get("wins"):
            return ("pull", rc["pm"].lower())
        if rc is None:
            return ("push", b)
        if rb["rank"] > rc["rank"]:
            return ("push", b)
        if rc["rank"] > rb["rank"]:
            return ("pull", rc["pm"].lower())
        return None


def split_list(value):
    """Split a field value like "`frontend`, feature" into clean items; "none" and "-" mean empty."""
    items = [v.strip().strip("`").strip() for v in re.split(r"[,;]", value)]
    return [v for v in items if v and v.lower() not in ("none", "-", "n/a")]


def continues(kind, line):
    """True when a line carries on the wrapped story, Given line or Touches list above it.

    A new bullet starts the next Given line and ends a story sentence, but Touches lists paths
    as bullets, so there a bullet still belongs to the field.
    """
    if CONT_END_RE.match(line):
        return False
    if kind == "story":
        return not line.lstrip().startswith("- ")
    if kind == "accept":
        return not line.startswith("- ")
    return True


def parse_backlog(path):
    """Return epics {E<n>: title} and stories [{id, title, epic, box, line_no, story, fields...}]."""
    lines = Path(path).read_text().splitlines()
    epics, stories, current, level = {}, [], None, 0
    reading_test = fence = outer_fence = False
    cont = None  # "story", "accept" or "touches": the field a wrapped line still belongs to
    for i, line in enumerate(lines):
        if cont and current and not reading_test:
            if continues(cont, line):
                if cont == "accept":
                    current["accept"][-1] += " " + line.strip()
                else:
                    current[cont] += " " + line.strip()
                continue
            cont = None
        if not reading_test and line.lstrip().startswith("```"):
            outer_fence = not outer_fence
            continue
        if outer_fence:
            continue
        m = STORY_RE.match(line)
        if m:
            sid = m.group(2)
            e = EPIC_OF_RE.match(sid)
            current, level = {"id": sid, "title": m.group(3), "epic": f"E{e.group(1)}" if e else "",
                              "box": None, "line_no": None, "story": "", "goal": "", "touches": "", "tags": [],
                              "assignee": [], "depends_on": [], "links": [], "accept": [],
                              "how_to_test": None}, len(m.group(1))
            stories.append(current)
            reading_test = fence = False
            continue
        m = EPIC_RE.match(line)
        if m:
            key = f"E{m.group(1) or m.group(2)}"
            title = re.sub(r"\s*execution order$", "", m.group(3), flags=re.I).strip(" :-\u2013")
            if title and not epics.get(key):
                epics[key] = title
            else:
                epics.setdefault(key, "")
        h = HEADING_RE.match(line)
        if h and current and len(h.group(1)) <= level:
            current, reading_test = None, False
            continue
        if not current:
            continue
        if reading_test:
            if line.lstrip().startswith("```"):
                fence = not fence
            if fence or line.lstrip().startswith("```") or not BLOCK_END_RE.match(line):
                current["how_to_test"].append(line)
                continue
            reading_test = False
        if HOW_TO_TEST_RE.match(line):
            current["how_to_test"], reading_test, fence = [], True, False
            continue
        if ACCEPT_RE.match(line):
            current["accept"].append(line)
            cont = "accept"
            continue
        s = STATUS_RE.match(line)
        if s and current["line_no"] is None:
            current["box"], current["line_no"] = s.group(1), i
            continue
        f = FIELD_RE.match(line)
        if f:
            key, value = f.group(1), f.group(2)
            if key == "Goal":
                current["goal"] = value
            elif key == "Touches":
                current["touches"], cont = line, "touches"
            elif key == "Tags":
                current["tags"] = split_list(value)
            elif key == "Assignee":
                current["assignee"] = split_list(value)
            elif key == "Depends on":
                current["depends_on"] = ID_RE.findall(value)
            elif key == "Links":
                current["links"] = ID_RE.findall(value)
        elif line.startswith("As ") and not current["story"]:
            current["story"], cont = line, "story"
    for s in stories:
        if s["how_to_test"] is not None:
            s["how_to_test"] = "\n".join(s["how_to_test"]).strip("\n") or None
    for key, title in epics.items():
        epics[key] = title or f"Epic {key[1:]}"
    return epics, stories


def id_tag(sid):
    """The tag that ties a PM card to its story or epic; the only place the id appears in the PM."""
    return sid.lower()


def text_key(sid):
    """Map-file key holding the hash of the card text last written, or THEIRS."""
    return f"{sid}#text"


def card_description(story):
    """The PM card text for a story, in words any reader can follow, and its hash."""
    goal = story["goal"][:1].upper() + story["goal"][1:]
    parts = [story["story"] or goal or story["title"]]
    if story["accept"]:
        parts.append("**Acceptance**\n\n" + "\n".join(story["accept"]))
    parts.append("**How to test**\n\n" + (story["how_to_test"] or "Not written yet."))
    text = "\n\n".join(parts)
    return text, hashlib.sha1(text.encode()).hexdigest()[:10]


def execution_order(path):
    """Story ids in the order of the file's `## Execution order` table, ranges expanded."""
    order, inside = [], False
    for line in Path(path).read_text().splitlines():
        if line.startswith("## "):
            inside = line.strip().lower() == "## execution order"
            continue
        if not inside or not line.startswith("|"):
            continue
        cells = line.split("|")
        text = "|".join(cells[1:3]) if len(cells) > 3 else line
        text = RANGE_RE.sub(lambda m: ", ".join(f"{m.group(1)}-S{n}" for n in
                                                range(int(m.group(2)), int(m.group(3)) + 1)), text)
        for sid in ID_RE.findall(text):
            if sid not in order:
                order.append(sid)
    return order


def rewrite_status(path, line_no, label, box, pm_name, today):
    lines = Path(path).read_text().splitlines(keepends=True)
    end = "\n" if lines[line_no].endswith("\n") else ""
    lines[line_no] = f"- [{box}] **{label}** (synced from {pm_name} {today})" + end
    Path(path).write_text("".join(lines))


def repo_tags(touches, repos):
    return [r for r in repos if f"{r}/" in touches]


def resolve_tags(story, cfg):
    """Tags this story should carry, limited to the tags the project agreed on in pm.json."""
    tags = cfg.get("tags", {})
    allowed = {t.lower() for group in tags.values() for t in group}
    good = [t.lower() for t in story["tags"] if t.lower() in allowed]
    bad = [t for t in story["tags"] if t.lower() not in allowed]
    return good, bad


def touched_folders(touches):
    """Top folders named in a **Touches:** line: "`webapp/src/x`, `backend/app`" -> [webapp, backend]."""
    return list(dict.fromkeys(p.strip("./").split("/")[0].lower()
                              for p in re.findall(r"`([^`]+)`", touches) if p.strip("./")))


def resolve_assignees(story, cfg):
    """PM user ids for the story's **Assignee:** keys, from the pm.json assignees map.

    A story with no **Assignee:** line takes the entries for its tags and touched folders, so
    {"webapp": "<my id>"} assigns you to the webapp stories only, and "*" to every such story.
    Missing or empty entries assign nobody.
    """
    people = {k.lower(): v for k, v in cfg.get("assignees", {}).items()}
    ids, unknown = [], []
    if not story["assignee"]:
        for key in [t.lower() for t in story["tags"]] + touched_folders(story["touches"]) + ["*"]:
            value = people.get(key)
            if value not in (None, ""):
                ids.extend(str(v) for v in (value if isinstance(value, list) else [value]))
        return list(dict.fromkeys(ids)), []
    for key in story["assignee"]:
        value = people.get(key.lower())
        if value in (None, ""):
            unknown.append(key)
        else:
            ids.extend(value if isinstance(value, list) else [value])
    return [str(i) for i in ids], unknown


class ClickUp:
    """The few ClickUp REST v2 calls the sync needs."""

    name = "ClickUp"

    def __init__(self, cfg):
        self.cfg = cfg
        self.token = os.environ.get("CLICKUP_TOKEN") or self._keychain(cfg.get("token_keychain_service"))
        if not self.token:
            raise SystemExit("No ClickUp token: set CLICKUP_TOKEN or store one in the Keychain service "
                             "named by clickup.token_keychain_service in pm.json")

    @staticmethod
    def _keychain(service):
        if not service:
            return ""
        r = subprocess.run(["security", "find-generic-password", "-s", service, "-w"],
                           capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else ""

    def api(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        for attempt in range(6):
            req = urllib.request.Request(f"https://api.clickup.com/api/v2{path}", data=data, method=method,
                                         headers={"Authorization": self.token, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    raw = r.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as e:
                if e.code == 429 or e.code >= 500:
                    time.sleep(int(e.headers.get("Retry-After") or 0) or 5 * (attempt + 1))
                    continue
                raise SystemExit(f"{method} {path} -> {e.code} {e.read()[:300]!r}")
        raise SystemExit(f"{method} {path} -> gave up after retries")

    def all_tasks(self):
        found, page = {}, 0
        team, space = self.cfg["team"], self.cfg["space"]
        while True:
            r = self.api("GET", f"/team/{team}/task?space_ids[]={space}&include_closed=true&subtasks=true&page={page}")
            for t in r.get("tasks", []):
                found[t["id"]] = {
                    "name": t["name"], "status": t["status"]["status"].lower(), "parent": t.get("parent"),
                    "tags": [g["name"].lower() for g in t.get("tags", [])],
                    "assignees": [str(a["id"]) for a in t.get("assignees", [])],
                    "depends_on": [d["depends_on"] for d in t.get("dependencies", [])
                                   if d.get("task_id") == t["id"]],
                    "links": [x for l in t.get("linked_tasks", [])
                              for x in (l.get("task_id"), l.get("link_id")) if x and x != t["id"]],
                    "description": t.get("text_content") or t.get("description") or "",
                }
            if r.get("last_page", True) or not r.get("tasks"):
                return found
            page += 1

    def create_task(self, list_id, body):
        return self.api("POST", f"/list/{list_id}/task", body)["id"]

    def update_task(self, task_id, body):
        self.api("PUT", f"/task/{task_id}", body)

    def add_tag(self, task_id, tag):
        self.api("POST", f"/task/{task_id}/tag/{urllib.parse.quote(tag)}")

    def add_assignees(self, task_id, ids):
        self.api("PUT", f"/task/{task_id}", {"assignees": {"add": [int(i) if i.isdigit() else i for i in ids]}})

    def add_dependency(self, task_id, depends_on):
        self.api("POST", f"/task/{task_id}/dependency", {"depends_on": depends_on})

    def add_link(self, task_id, other):
        self.api("POST", f"/task/{task_id}/link/{other}")


ADAPTERS = {"clickup": ClickUp}


def norm(text):
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def find_task(key, title, tasks, taken):
    """An existing PM task for a story or epic with no mapping: id tag, then old id-first name, then title."""
    free = {tid: t for tid, t in tasks.items() if tid not in taken}
    for tid, t in free.items():
        if id_tag(key) in t.get("tags", []):
            return tid
    for tid, t in free.items():
        if t["name"] == key or t["name"].startswith(f"{key} "):
            return tid
    want = norm(title)
    for tid, t in free.items():
        if want and norm(t["name"]) == want:
            return tid
    return None


def written_by_sync(task, title):
    """True when a matched card's text came from this sync, so it is safe to rewrite."""
    text = task.get("description", "")
    return OLD_SYNC_LINE in text or (norm(task["name"]) == norm(title) and "how to test" in text.lower())


def done_boxes(statuses):
    return {b for b, r in statuses.by_box.items()
            if b in ("x", "-") or r.get("wins") or r["pm"].lower() in ("done", "complete", "completed", "closed")}


def leftover_ids(story, text):
    """Warn about story ids in what the card shows; people reading the board can't look them up."""
    found = list(dict.fromkeys(ID_RE.findall(f"{story['title']}\n{text}")))
    return [f"{story['id']}: the card text mentions {', '.join(found)}; say it in plain words"] if found else []


def plan(files, mapping, tasks, cfg, statuses, prefer=None):
    """Build the list of actions without touching anything."""
    sync = {"tags": True, "assignees": True, "dependencies": True, "links": True, "description": True,
            "create_done": False, **cfg.get("sync", {})}
    actions, warnings, all_stories = [], [], {}
    finished = done_boxes(statuses)
    taken = {v for v in mapping.values() if v in tasks}
    has_card, skipped_done = set(k for k, v in mapping.items() if v in tasks), 0
    for f in files:
        epics, stories = parse_backlog(f)
        for s in stories:
            all_stories[s["id"]] = s
        epic_ops = {}
        for s in stories:
            if s["box"] is None:
                continue
            if s["box"] not in statuses.by_box:
                warnings.append(f"{s['id']}: status [{s['box']}] is not in pm.json statuses")
                continue
            want_status = statuses.pm(s["box"])
            tags, bad_tags = resolve_tags(s, cfg)
            people, bad_people = resolve_assignees(s, cfg)
            warnings += [f"{s['id']}: tag '{t}' is not in pm.json tags; add it there and in the PM" for t in bad_tags]
            warnings += [f"{s['id']}: assignee '{p}' is not in pm.json assignees" for p in bad_people]
            if not s["how_to_test"] and s["box"] not in ("x", "-"):
                warnings.append(f"{s['id']}: no How to test block; testers will not know how to check it")
            text, digest = card_description(s)
            theirs = mapping.get(text_key(s["id"])) == THEIRS
            tid = mapping.get(s["id"])
            if not tid or tid not in tasks:
                found = find_task(s["id"], s["title"], tasks, taken)
                if found:
                    taken.add(found)
                    has_card.add(s["id"])
                    actions.append({"op": "adopt", "sid": s["id"], "id": found, "name": tasks[found]["name"],
                                    "theirs": not written_by_sync(tasks[found], s["title"])})
                    continue
                if s["box"] in finished and not sync["create_done"]:
                    skipped_done += 1
                    continue
                has_card.add(s["id"])
                warnings += leftover_ids(s, text)
                actions.append({"op": "create", "story": s, "status": want_status, "file": f,
                                "tags": [id_tag(s["id"])] + (tags if sync["tags"] else []),
                                "assignees": people if sync["assignees"] else []})
                continue
            t = tasks[tid]
            if not theirs:
                warnings += leftover_ids(s, text)
                if t["name"] != s["title"]:
                    actions.append({"op": "rename", "id": tid, "sid": s["id"], "name": s["title"]})
            epic_ref = mapping.get(s["epic"], "")
            if epic_ref and not epic_ref.startswith("list:") and t["parent"] != epic_ref:
                actions.append({"op": "reparent", "id": tid, "sid": s["id"], "parent": epic_ref})
            step = statuses.merge(want_status, t["status"], prefer)
            if step and step[0] == "push":
                actions.append({"op": "push", "id": tid, "sid": s["id"], "status": step[1], "was": t["status"]})
            elif step:
                row = statuses.by_pm[step[1]]
                actions.append({"op": "pull", "sid": s["id"], "file": f, "line_no": s["line_no"],
                                "box": row["box"], "label": row["label"], "was": want_status, "status": step[1]})
            if sync["description"] and not theirs and mapping.get(text_key(s["id"])) != digest:
                actions.append({"op": "describe", "id": tid, "sid": s["id"], "story": s})
            for tag in [id_tag(s["id"])] + (tags if sync["tags"] else []):
                if tag not in t.get("tags", []):
                    actions.append({"op": "tag", "id": tid, "sid": s["id"], "tag": tag})
            if sync["assignees"]:
                missing = [p for p in people if p not in t.get("assignees", [])]
                if missing:
                    actions.append({"op": "assign", "id": tid, "sid": s["id"], "assignees": missing})
        # An epic gets a card once any of its stories has one.
        for epic in dict.fromkeys(st["epic"] for st in stories if st["epic"] and st["id"] in has_card):
            if epic in epic_ops:
                continue
            card = tasks.get(mapping.get(epic, ""))
            if card:
                if card["name"].startswith(f"{epic} "):
                    actions.append({"op": "rename", "id": mapping[epic], "sid": epic, "name": epics.get(epic, epic)})
                if id_tag(epic) not in card.get("tags", []):
                    actions.append({"op": "tag", "id": mapping[epic], "sid": epic, "tag": id_tag(epic)})
            if epic in has_card or epic in mapping:
                continue
            found = find_task(epic, epics.get(epic, ""), tasks, taken)
            if found:
                taken.add(found)
                epic_ops[epic] = {"op": "adopt", "sid": epic, "id": found, "name": tasks[found]["name"]}
            else:
                epic_ops[epic] = {"op": "create_epic", "epic": epic, "title": epics.get(epic, epic), "file": f}
            has_card.add(epic)
        actions = list(epic_ops.values()) + actions
    # Dependencies and links point at other stories, so they are planned once every story is known.
    for sid, s in all_stories.items():
        if sid not in has_card:
            continue
        for kind, refs in (("dependencies", s["depends_on"]), ("links", s["links"])):
            if not sync[kind]:
                continue
            for other in refs:
                if other == sid:
                    continue
                if other not in all_stories and other not in mapping:
                    warnings.append(f"{sid}: {kind} names {other}, which is in no backlog")
                    continue
                if other not in has_card:
                    continue
                have = tasks.get(mapping.get(sid, ""), {}).get("depends_on" if kind == "dependencies" else "links", [])
                if mapping.get(other) and mapping.get(other) in have:
                    continue
                if kind == "links":
                    back = tasks.get(mapping.get(other, ""), {}).get("links", [])
                    if mapping.get(sid) and mapping.get(sid) in back:
                        continue
                actions.append({"op": "depend" if kind == "dependencies" else "link", "sid": sid, "other": other})
    if skipped_done:
        warnings.append(f"{skipped_done} done or cancelled stories have no card and get none "
                        "(set sync.create_done to true to create them)")
    return actions, warnings


def apply(actions, mapping, cfg, adapter, today, map_file):
    statuses_first = cfg.get("statuses", DEFAULT_STATUSES)[0]["pm"]
    default_list = cfg[cfg["pm"]].get("default_list")
    repos = cfg.get("tags", {}).get("repos", [])
    for a in [a for a in actions if a["op"] == "create_epic"]:
        mapping[a["epic"]] = adapter.create_task(default_list, {
            "name": a["title"], "status": statuses_first, "tags": ["epic", id_tag(a["epic"])]})
        save_mapping(map_file, mapping)
    for a in actions:
        op = a["op"]
        if op == "adopt":
            mapping[a["sid"]] = a["id"]
            if a.get("theirs"):
                mapping[text_key(a["sid"])] = THEIRS
            save_mapping(map_file, mapping)
        elif op == "create":
            s = a["story"]
            ref = mapping.get(s["epic"], "")
            text, digest = card_description(s)
            body = {"name": s["title"], "status": a["status"],
                    "tags": sorted(set(a["tags"] + repo_tags(s["touches"], repos))),
                    "markdown_description": text}
            if a["assignees"]:
                body["assignees"] = [int(i) if i.isdigit() else i for i in a["assignees"]]
            list_id = default_list
            if ref.startswith("list:"):
                list_id = ref[5:]
            elif ref:
                body["parent"] = ref
            mapping[s["id"]] = adapter.create_task(list_id, body)
            mapping[text_key(s["id"])] = digest
            save_mapping(map_file, mapping)
        elif op == "rename":
            adapter.update_task(a["id"], {"name": a["name"]})
        elif op == "reparent":
            adapter.update_task(a["id"], {"parent": a["parent"]})
        elif op == "describe":
            text, digest = card_description(a["story"])
            adapter.update_task(a["id"], {"markdown_description": text})
            mapping[text_key(a["sid"])] = digest
            save_mapping(map_file, mapping)
        elif op == "push":
            adapter.update_task(a["id"], {"status": a["status"]})
        elif op == "pull":
            rewrite_status(a["file"], a["line_no"], a["label"], a["box"], adapter.name, today)
        elif op == "tag":
            adapter.add_tag(a["id"], a["tag"])
        elif op == "assign":
            adapter.add_assignees(a["id"], a["assignees"])
        elif op == "depend":
            adapter.add_dependency(mapping[a["sid"]], mapping[a["other"]])
        elif op == "link":
            adapter.add_link(mapping[a["sid"]], mapping[a["other"]])


def describe(a):
    op = a["op"]
    if op == "create_epic":
        return f"create epic   {a['epic']} {a['title']}"
    if op == "create":
        extra = "".join([f" tags={','.join(a['tags'])}" if a["tags"] else "",
                         f" assignees={','.join(a['assignees'])}" if a["assignees"] else ""])
        return f"create        {a['story']['id']} {a['story']['title']} [{a['status']}]{extra}"
    if op == "adopt":
        return f"match card    {a['sid']} -> existing task {a['id']} \"{a['name']}\"" + (
            " (title and text kept)" if a.get("theirs") else "")
    if op == "rename":
        return f"rename        {a['sid']} -> {a['name']}"
    if op == "reparent":
        return f"reparent      {a['sid']} -> epic task {a['parent']}"
    if op == "describe":
        return f"describe      {a['sid']} (card text differs from the backlog)"
    if op == "push":
        return f"push status   {a['sid']} PM {a['was']} -> {a['status']}"
    if op == "pull":
        return f"pull status   {a['sid']} backlog {a['was']} -> {a['status']}"
    if op == "tag":
        return f"add tag       {a['sid']} {a['tag']}"
    if op == "assign":
        return f"assign        {a['sid']} {','.join(a['assignees'])}"
    if op == "depend":
        return f"depends on    {a['sid']} waits on {a['other']}"
    return f"link          {a['sid']} <-> {a['other']}"


def load_config(path):
    p = Path(path)
    if not p.is_file():
        raise SystemExit(f"No PM config at {p}. Run the kit's PM setup (BOOTSTRAP, PM phase) first.")
    cfg = json.loads(p.read_text())
    cfg.setdefault("backlog_dir", "specs/backlogs")
    cfg.setdefault("map_file", str(p.with_name("pm-map.json")))
    configure(cfg)
    return cfg


def save_mapping(path, mapping):
    Path(path).write_text(json.dumps(mapping, indent=1, sort_keys=True) + "\n")


def backlog_files(cfg, only=None):
    """The backlog files: pm.json "backlog_files" globs, or <backlog_dir>/20*.md."""
    if only:
        return [Path(only).resolve()]
    patterns = cfg.get("backlog_files") or [f"{cfg['backlog_dir']}/20*.md"]
    found = {p for pattern in patterns for p in Path(".").glob(pattern) if p.is_file()}
    return sorted(found)


def cmd_status(cfg, files):
    """Print one row per backlog with counts per status, then the next open stories in order."""
    statuses = Statuses(cfg.get("statuses"))
    groups = [("Open", {" "}), ("Needs decision", {"!"}), ("In progress", {"~"}), ("In review", {"r"}), ("QA", {"q"}),
              ("Done", {"x"}), ("Parked", {"p"}), ("Cancelled", {"-"})]
    print("| Backlog | " + " | ".join(g for g, _ in groups) + " | Next up |")
    print("|---|" + "---|" * len(groups) + "---|")
    for f in files:
        _, stories = parse_backlog(f)
        boxes = {s["id"]: s["box"] for s in stories}
        counts = [sum(1 for b in boxes.values() if b in chars) for _, chars in groups]
        order = [sid for sid in execution_order(f) if boxes.get(sid) in (" ", "~")]
        order += [s["id"] for s in stories if s["box"] in (" ", "~") and s["id"] not in order]
        nxt = ", ".join(order[:3]) or "-"
        print(f"| {f.name} | " + " | ".join(str(c) for c in counts) + f" | {nxt} |")
    unknown = {s["box"] for f in files for s in parse_backlog(f)[1]} - set(statuses.by_box) - {None}
    if unknown:
        print(f"\nStatus chars not in pm.json: {', '.join(sorted(unknown))}")


def cmd_sync(cfg, files, apply_changes, prefer):
    pm = cfg.get("pm", "none")
    if pm == "none":
        print("pm.json says pm=none: the backlog files are the only tracker. Nothing to sync.")
        return 0
    if pm not in ADAPTERS:
        print(f"pm.json says pm={pm}: no sync adapter yet, so the backlog files are the tracker. "
              "Update that board by hand or through its MCP server.")
        return 0
    statuses = Statuses(cfg.get("statuses"))
    mapping = json.loads(Path(cfg["map_file"]).read_text()) if Path(cfg["map_file"]).is_file() else {}
    adapter = ADAPTERS[pm](cfg[pm])
    actions, warnings = plan(files, mapping, adapter.all_tasks(), cfg, statuses, prefer)
    for a in actions:
        print(describe(a))
    for w in warnings:
        print(f"warning       {w}")
    print(f"{len(actions)} change(s){'' if apply_changes else ' planned (dry run; add --apply)'}")
    if apply_changes and actions:
        apply(actions, mapping, cfg, adapter, datetime.date.today().isoformat(), cfg["map_file"])
        save_mapping(cfg["map_file"], mapping)
        print("applied")
    return 0


def cmd_tag_pr(cfg, story, repo, number):
    pm = cfg.get("pm", "none")
    if pm not in ADAPTERS:
        print(f"pm={pm}: nothing to tag.")
        return 0
    mapping = json.loads(Path(cfg["map_file"]).read_text()) if Path(cfg["map_file"]).is_file() else {}
    tid = mapping.get(story)
    if not tid:
        raise SystemExit(f"{story} has no PM task yet; run sync --apply first")
    pattern = cfg.get("git", {}).get("pr_tag", "pr-<repo>-<n>")
    tag = pattern.replace("<repo>", repo.lower()).replace("<n>", str(number))
    ADAPTERS[pm](cfg[pm]).add_tag(tid, tag)
    print(f"tagged {story} ({tid}) {tag}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Backlog files <-> PM board sync")
    ap.add_argument("--config", default=os.environ.get("PM_CONFIG", DEFAULT_CONFIG))
    sub = ap.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("status")
    st.add_argument("--file")
    sy = sub.add_parser("sync")
    sy.add_argument("--apply", action="store_true")
    sy.add_argument("--file")
    sy.add_argument("--prefer", choices=["backlog"])
    tp = sub.add_parser("tag-pr")
    tp.add_argument("story")
    tp.add_argument("repo")
    tp.add_argument("number", type=int)
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    if args.cmd == "status":
        cmd_status(cfg, backlog_files(cfg, args.file))
        return 0
    if args.cmd == "sync":
        return cmd_sync(cfg, backlog_files(cfg, args.file), args.apply, args.prefer)
    return cmd_tag_pr(cfg, args.story, args.repo, args.number)


if __name__ == "__main__":
    sys.exit(main())
