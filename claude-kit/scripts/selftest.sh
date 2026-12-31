#!/usr/bin/env bash
# selftest.sh - bootstrap a throwaway project and assert the output is clean.
#
# Guards the property that makes the kit safe to use on public repos: nothing it writes
# into a project may contain an absolute path, another project's name, or a personal
# branch. Run after any change to the installers or to a file they copy.
#
# Usage: bash scripts/selftest.sh

set -uo pipefail

KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="$(mktemp -d)"
PROJ="$WORK/sample-project"
FAILURES=0

cleanup() { rm -rf "$WORK"; }
trap cleanup EXIT

pass() { printf "  ✅ %s\n" "$1"; }
fail() { printf "  ❌ %s\n" "$1"; FAILURES=$((FAILURES + 1)); }

mkdir -p "$PROJ"
git -C "$PROJ" init -q

printf "\n=== bootstrapping into %s ===\n" "$PROJ"
if ! bash "$KIT_DIR/claude-init.sh" "$PROJ" >"$WORK/init.log" 2>&1; then
    printf "claude-init.sh failed:\n"; cat "$WORK/init.log"; exit 1
fi

check_clean() {
    local label="$1"

    # Absolute home paths. MEMORY_ROOT legitimately expands to one, but it is only ever
    # substituted into files written outside the repo, so .claude/ must have none.
    if grep -rn '/Users/' "$PROJ/.claude" >"$WORK/hits" 2>/dev/null; then
        fail "$label: absolute paths in .claude/"; sed 's/^/       /' "$WORK/hits"
    else
        pass "$label: no absolute paths"
    fi

    if grep -rniE 'stitchub|xlent|dev-snad|\bsnad\b|escrow|paystack' "$PROJ/.claude" >"$WORK/hits" 2>/dev/null; then
        fail "$label: foreign project/person/product names"; sed 's/^/       /' "$WORK/hits"
    else
        pass "$label: no foreign names"
    fi

    # Only the sed-managed tokens must be gone; audit-prompt.md keeps its
    # deliberately LLM-filled placeholders.
    if grep -rnE '\{\{(PROJECT_ROOT|PROJECT_NAME|MEMORY_ROOT|ANCHOR_FILE|RULES_PATH|SKILLS_DIR|TEMPLATES_DIR|AGENT_TARGET|MEMORY_DIR_HINT)\}\}' "$PROJ/.claude" >"$WORK/hits" 2>/dev/null; then
        fail "$label: unsubstituted tokens"; sed 's/^/       /' "$WORK/hits"
    else
        pass "$label: all tokens substituted"
    fi
}

printf "\n=== after claude-init.sh ===\n"
check_clean "init"
if [ "$(grep -c 'kit-managed above — project rules below' "$PROJ/.claude/rules.md")" = 1 ] \
    && [ "$(grep -c 'Add project-specific rules below' "$PROJ/.claude/rules.md")" = 1 ]; then
    pass "init: rules.md has the sentinel and one guide comment"
else
    fail "init: rules.md lacks the sentinel or has extra guide comments"
fi
cp "$PROJ/.claude/rules.md" "$WORK/rules-after-init.md"

printf "\n=== scanner behaviour ===\n"
HOOK="$PROJ/.claude/scripts/x-precommit.sh"

# Negative control: 'escrow' was an XLent-only rule and must no longer block anyone.
mkdir -p "$PROJ/src"
printf 'export const escrowStatus = "held";\n' > "$PROJ/src/payments.ts"
git -C "$PROJ" add -A >/dev/null 2>&1
# Assert on the absence of a P-01/escrow finding rather than the exit code, so an
# unrelated violation elsewhere in the tree cannot mask or fake this result.
(cd "$PROJ" && bash "$HOOK") >"$WORK/escrow.log" 2>&1
if grep -qiE 'P-01|escrow' "$WORK/escrow.log"; then
    fail "escrow still reported"; grep -iE 'P-01|escrow' "$WORK/escrow.log" | sed 's/^/       /'
else
    pass "escrow code no longer reported (P-01 removed)"
fi

# Positive control: the scanner must still catch a real violation, proving the P-01
# deletion did not break the surrounding control flow.
printf 'export const note = "em\xe2\x80\x94dash";\n' > "$PROJ/src/bad.ts"
git -C "$PROJ" add -A >/dev/null 2>&1
if (cd "$PROJ" && bash "$HOOK") >"$WORK/q13.log" 2>&1; then
    fail "scanner did NOT catch a Q-13 violation - control flow may be broken"
    sed 's/^/       /' "$WORK/q13.log"
else
    pass "scanner still catches Q-13"
fi

# expect <label> <found|clean> <rule> <file> <content>: scan one staged file for one rule.
expect() {
    local label="$1" want="$2" rule="$3" file="$4" got=clean
    mkdir -p "$PROJ/$(dirname "$file")"
    printf '%b' "$5" > "$PROJ/$file"
    git -C "$PROJ" add -f "$file"
    (cd "$PROJ" && NO_COLOR=1 bash "$HOOK") >"$WORK/scan.log" 2>&1
    grep -A1 "$rule " "$WORK/scan.log" | grep -qF "$file" && got=found
    if [ "$got" = "$want" ]; then pass "$label"; else fail "$label (wanted $want, got $got)"; fi
    git -C "$PROJ" rm -qf --cached "$file"; rm -f "$PROJ/$file"
}
expect "conflict marker blocked" found Q-21 src/a.swift '<<<<<<< HEAD\nlet a = 1\n'
expect "leftover branch name blocked" found Q-21 src/a.swift 'let a = 1\nfeature/login\n'
expect "indented leftover main blocked" found Q-21 src/a.swift 'let a = 1\n        main\n'
expect "ordinary code isn't a conflict" clean Q-21 src/a.swift 'let main = 1\nmain()\n'
expect "secret in UserDefaults blocked" found SW-01 src/a.swift 'UserDefaults.standard.set(t, forKey: "authToken")\n'
expect "shell string blocked" found SW-02 src/a.swift 'let shell = "/bin/sh"\n'
expect "try! flagged in app code" found SW-03 src/a.swift 'let a = try! load()\n'
expect "try! fine in tests" clean SW-03 Tests/ATests.swift 'let a = try! load()\n'
expect "console.log flagged" found Q-03 src/a.ts 'console.log(1)\n'
expect "console.log fine in tests" clean Q-03 src/a.test.ts 'console.log(1)\n'
expect "ellipsis blocked by default" found Q-13 src/a.swift 'let a = "Scan…"\n'

mkdir -p "$PROJ/.github"
printf 'allow_ai_coauthor=1\ncommit_subject=warn\nq13_allow_ellipsis=swift\n' > "$PROJ/.github/x-check.conf"
printf 'CRITICAL\tP-01\tDelete outside Remover\t\\.swift$\ttrashItem\\(\tRemover\\.swift$\tUse Remover.\n' > "$PROJ/.github/x-check.patterns"
expect "ellipsis allowed by setting" clean Q-13 src/a.swift 'let a = "Scan…"\n'
expect "setting leaves other characters blocked" found Q-13 src/a.swift 'let a = "Scan — now…"\n'
expect "project pattern blocks" found P-01 src/a.swift 'x.trashItem(at: u)\n'
expect "project pattern honours its exception" clean P-01 src/Remover.swift 'x.trashItem(at: u)\n'

cp "$HOOK" "$WORK/commit-msg"
message() {
    printf '%b' "$4" > "$WORK/msg"; local got=allowed
    (cd "$PROJ" && NO_COLOR=1 bash "$WORK/commit-msg" "$WORK/msg") >/dev/null 2>&1 || got=blocked
    if [ "$got" = "$2" ]; then pass "$1"; else fail "$1 (got $got)"; fi
}
message "co-author allowed by setting" allowed - 'fix: x\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n'
message "plain subject allowed by setting" allowed - 'Fix the thing\n'
message "story id still blocked" blocked - 'fix: E3-S7 thing\n'
rm -rf "$PROJ/.github"
message "co-author blocked by default" blocked - 'fix: x\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n'
message "plain subject blocked by default" blocked - 'Fix the thing\n'

if bash "$PROJ/.claude/scripts/install-workflows.sh" root >"$WORK/wf.log" 2>&1 \
    && [ -f "$PROJ/.github/scripts/verified_tree.sh" ] && [ -f "$PROJ/.github/workflows/x-check.yml" ]; then
    pass "workflow installs right after init"
else
    fail "workflow install after init"; tail -3 "$WORK/wf.log" | sed 's/^/       /'
fi
rm -rf "$PROJ/.github"

printf "\n=== after claude-sync.sh ===\n"
if ! bash "$KIT_DIR/claude-sync.sh" "$PROJ" >"$WORK/sync.log" 2>&1; then
    fail "claude-sync.sh failed"; sed 's/^/       /' "$WORK/sync.log"
else
    check_clean "sync"
    if cmp -s "$PROJ/.claude/rules.md" "$WORK/rules-after-init.md"; then
        pass "sync right after init leaves rules.md unchanged"
    else
        fail "sync right after init changed rules.md"; diff "$WORK/rules-after-init.md" "$PROJ/.claude/rules.md" | head -20 | sed 's/^/       /'
    fi
fi

printf "\n=== re-sync keeps one guide comment and the project rules ===\n"
RULES="$PROJ/.claude/rules.md"
GUIDE='<!-- Add project-specific rules below. Anything below the sentinel survives sync runs. -->'
# Mimic a project hit by the old bug: extra guide comments above a project rule.
printf '\n%s\n\n%s\n\n### X-01 - Sample project rule\n\nKeep me.\n' "$GUIDE" "$GUIDE" >> "$RULES"
for run in 1 2; do
    if ! bash "$KIT_DIR/claude-sync.sh" "$PROJ" >"$WORK/resync.log" 2>&1; then
        fail "re-sync $run failed"; sed 's/^/       /' "$WORK/resync.log"; continue
    fi
    comments="$(grep -c 'Add project-specific rules below' "$RULES")"
    rules="$(grep -c '^### X-01' "$RULES")"
    if [ "$comments" = 1 ] && [ "$rules" = 1 ]; then
        pass "re-sync $run: one guide comment, project rule kept"
    else
        fail "re-sync $run: $comments guide comment(s), $rules copy/copies of the project rule"
    fi
    [ "$run" = 1 ] && cp "$RULES" "$WORK/rules-after-1.md"
done
if cmp -s "$RULES" "$WORK/rules-after-1.md"; then
    pass "a second re-sync changes nothing"
else
    fail "a second re-sync changed rules.md"; diff "$WORK/rules-after-1.md" "$RULES" | sed 's/^/       /'
fi

printf "\n"
if [ "$FAILURES" -eq 0 ]; then
    printf "✅ selftest passed\n\n"; exit 0
fi
printf "❌ selftest failed (%s check(s))\n\n" "$FAILURES"; exit 1
