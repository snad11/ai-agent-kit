# <Project> backlog, YYYY-MM-DD: <area>

**Status:** Open (0 of N stories done)
**Created:** YYYY-MM-DD
**Repos:** `<repo>/` on `<branch>`
**Mirror:** <PM list or "none">. Epics are parent tasks, stories are subtasks.
**Sources:** <the request, issue, spec or audit this came from>

## What this file is

<Two or three sentences: what the user gets when this backlog is done.>

## Facts that shape the stories

- <What exists in the code today that the stories build on, with file paths.>

## Rules every story carries

- Usage story first (W-07); stay inside the story (Q-19).
- Tests with each story (W-02), run against the testing environment (W-05).
- How to test under every story: planned when the story is written, replaced with the real steps at Done (W-09). The PM card shows it.
- Story titles, usage stories, Given / When / Then lines and How to test appear on the PM card: plain words, no ids.

## Execution order

| Order | Story | Area | Depends on | Why now |
|---|---|---|---|---|
| 1 | E1-S1 | backend | - | <reason> |
| 2 | E1-S2 | frontend | E1-S1 | <reason> |

## Epic 1: <title>

### E1-S1 - <title>

- [ ] **Not done**

As a <role>, I want <goal>, so that <benefit>.

- Given <state> / When <user does X on screen Y> / Then <they see Z>.
- Given <error state> / When <...> / Then <...>.

**Depends on:** none
**Touches:** `<repo>/<path>/`
**Tags:** backend, feature
**Assignee:** backend
**Links:** E1-S2

**Prompt**

<What to build, where, what to reuse. Enough for /x-implement to lock scope.>

**Tests:** <what the tests assert>

**How to test**

1. Start: <command or environment>. Go to <URL / screen / endpoint>.
2. <Action with the exact label> -> expect <result>.
3. Failure case: <wrong input or missing data> -> expect <error message or state>.

**QA checklist**

- [ ] <observable check>
