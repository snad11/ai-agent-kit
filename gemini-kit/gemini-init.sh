#!/usr/bin/env bash
# gemini-init.sh — install the Gemini CLI kit into a target project.
#
# GENERATED FILE — do not edit by hand.
# Source: agent-kit/templates/kit-init.sh.template + agent-kit/kits.manifest
# Regenerate: bash agent-kit/kit-scaffold.sh
#
# Usage:
#     bash gemini-init.sh [target-project-path]
#     bash gemini-init.sh .
#
# Emits:
#     .gemini/rules.md            rules (universal baseline + detected stack modules)
#     GEMINI.md           anchor file the agent reads, with memory cloned in
#     .gemini/commands/  (toml commands generated from the shared skills)
#
# Does NOT: commit, modify source code, install dependencies, or run tests.

set -e

RED=$'\033[0;31m'; YELLOW=$'\033[0;33m'; GREEN=$'\033[0;32m'
BLUE=$'\033[0;34m'; NC=$'\033[0m'; BOLD=$'\033[1m'

KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_INPUT="${1:-.}"

if [ "$TARGET_INPUT" = "--help" ] || [ "$TARGET_INPUT" = "-h" ]; then
    cat <<EOF
${BOLD}gemini-init.sh${NC} — install the Gemini CLI kit into a target project

${BOLD}Usage:${NC}
    bash gemini-init.sh [target-path]

${BOLD}Emits:${NC}
    .gemini/rules.md
    GEMINI.md
    .gemini/commands/  (toml commands generated from the shared skills)

${BOLD}Examples:${NC}
    bash $KIT_DIR/gemini-init.sh
    bash $KIT_DIR/gemini-init.sh /path/to/project

${BOLD}After running:${NC}
    Reference @$KIT_DIR/BOOTSTRAP.md in Gemini CLI to finish the
    conversational phases (context, audits, memory).
EOF
    exit 0
fi

[ -d "$TARGET_INPUT" ] || { printf '%sTarget does not exist or is not a directory: %s%s\n' "$RED" "$TARGET_INPUT" "$NC" >&2; exit 1; }
TARGET="$(cd "$TARGET_INPUT" && pwd)"
PROJECT_NAME="$(basename "$TARGET")"

if [ "$KIT_DIR" = "$TARGET" ]; then
    printf '%sRefusing to install the kit into itself.%s\n' "$RED" "$NC" >&2
    exit 1
fi

MEMORY_KEY="$(printf '%s' "$TARGET" | sed 's|/|-|g')"
MEMORY_ROOT="$HOME/.agents/projects/${MEMORY_KEY}/memory"
export TARGET PROJECT_NAME MEMORY_ROOT
export AGENT_TARGET="gemini"

printf '\n%sGemini CLI kit%s\n' "$BOLD" "$NC"
printf '  Kit:      %s\n' "$KIT_DIR"
printf '  Project:  %s\n' "$TARGET"
printf '  Memory:   %s\n\n' "$MEMORY_ROOT"

. "$KIT_DIR/scripts/_subst.sh"
. "$KIT_DIR/scripts/_detect_stacks.sh"

# ============================================================
# Directories
# ============================================================
mkdir -p "$(dirname "$TARGET/.gemini/rules.md")"
mkdir -p "$(dirname "$TARGET/GEMINI.md")"
mkdir -p "$TARGET/.gemini"
mkdir -p "$TARGET/.gemini/commands"

# ============================================================
# Scripts (agent-agnostic: precommit, hooks, workflow installers)
# ============================================================
printf '%sCopying scripts...%s\n' "$BOLD" "$NC"
SCRIPTS_DIR="$TARGET/.gemini/scripts"
mkdir -p "$SCRIPTS_DIR"
for script in x-precommit.sh install-hooks.sh install-workflows.sh clone-memory.sh; do
    [ -f "$KIT_DIR/scripts/$script" ] || continue
    subst_copy "$KIT_DIR/scripts/$script" "$SCRIPTS_DIR/$script"
    chmod +x "$SCRIPTS_DIR/$script"
    printf '  %sok%s scripts/%s\n' "$GREEN" "$NC" "$script"
done

mkdir -p "$TARGET/.gemini/workflows"
subst_copy "$KIT_DIR/workflows/x-check.yml" "$TARGET/.gemini/workflows/x-check.yml"
printf '  %sok%s workflows/x-check.yml\n' "$GREEN" "$NC"

mkdir -p "$TARGET/.gemini/templates"
subst_copy "$KIT_DIR/templates/audit-prompt.md" "$TARGET/.gemini/templates/audit-prompt.md"
# install-workflows.sh copies this into .github/scripts; without it the workflow install fails.
mkdir -p "$TARGET/.gemini/templates/ci"
subst_copy "$KIT_DIR/templates/ci/verified_tree.sh" "$TARGET/.gemini/templates/ci/verified_tree.sh"
printf '  %sok%s templates/audit-prompt.md\n' "$GREEN" "$NC"

# PM sync engine, backlog templates and the pm-sync workflow (read by /x-backlog).
mkdir -p "$SCRIPTS_DIR/pm" "$TARGET/.gemini/templates/pm"
cp "$KIT_DIR/scripts/pm/pm_sync.py" "$SCRIPTS_DIR/pm/pm_sync.py"
for f in "$KIT_DIR/templates/pm"/*; do subst_copy "$f" "$TARGET/.gemini/templates/pm/$(basename "$f")"; done
subst_copy "$KIT_DIR/workflows/pm-sync.yml" "$TARGET/.gemini/workflows/pm-sync.yml"
printf '  %sok%s scripts/pm, templates/pm, workflows/pm-sync.yml\n\n' "$GREEN" "$NC"

# ============================================================
# Rules
# ============================================================
printf '%sBuilding rules...%s\n' "$BOLD" "$NC"
RULES_OUT="$TARGET/.gemini/rules.md"
STACKS="$(detect_stacks)"

build_rules_to() {
    local out="$1"
    local backup=""
    [ -f "$out" ] && { backup="${out}.bak.$(date +%Y%m%d-%H%M%S)"; cp "$out" "$backup"; }
    subst_copy "$KIT_DIR/rules/rules-baseline.md" "$out"
    if [ -n "${STACKS:-}" ]; then
        while IFS= read -r stack; do
            [ -z "$stack" ] && continue
            local module="$KIT_DIR/rules/${stack}.md"
            if [ -f "$module" ]; then
                printf '\n---\n\n' >> "$out"
                cat "$module" >> "$out"
                printf '  %sok%s appended %s\n' "$GREEN" "$NC" "$stack"
            else
                printf '  %swarn%s no module for %s\n' "$YELLOW" "$NC" "$stack"
            fi
        done <<< "$STACKS"
    fi
    # The sync keeps only what sits below this sentinel; without it, rules added before the first sync are lost.
    printf '\n---\n\n%s\n\n%s\n' '<!-- kit-managed above — project rules below -->' \
        '<!-- Add project-specific rules below. Anything below the sentinel survives sync runs. -->' >> "$out"
    [ -n "$backup" ] && printf '  %sbacked up prior rules to %s%s\n' "$BLUE" "$backup" "$NC"
    # Explicit success: on a fresh install $backup is empty, so the test above
    # returns 1 and would become this function's exit status under `set -e`.
    return 0
}
build_rules_to "$RULES_OUT"
printf '  %sok%s .gemini/rules.md\n\n' "$GREEN" "$NC"

# ============================================================
# Commands / skills
# ============================================================
printf '%sGenerating slash commands...%s\n' "$BOLD" "$NC"
mkdir -p "$TARGET/.gemini/commands"
for skill_dir in "$KIT_DIR/skills"/*/; do
    [ -d "$skill_dir" ] || continue
    name="$(basename "$skill_dir")"
    src="$skill_dir/SKILL.md"
    [ -f "$src" ] || continue
    tmp="$(mktemp)"; subst_copy "$src" "$tmp"
    # Read the description AFTER substitution, or tokens leak into the TOML.
    desc="$(sed -n 's/^description: *//p' "$tmp" | head -1)"
    # Strip YAML frontmatter; the body becomes the command prompt.
    body="$(sed '1{/^---$/!q;}; 1,/^---$/d' "$tmp")"
    {
        printf 'description = "%s"\n\n' "$(printf '%s' "$desc" | sed 's/"/\\"/g')"
        printf 'prompt = """\n%s\n"""\n' "$body"
    } > "$TARGET/.gemini/commands/${name}.toml"
    rm -f "$tmp"
    printf '  %sok%s .gemini/commands/%s.toml\n' "$GREEN" "$NC" "$name"
done
printf '\n'

# ============================================================
# Memory baseline
# ============================================================
printf '%sSeeding memory baseline...%s\n' "$BOLD" "$NC"
mkdir -p "$MEMORY_ROOT"
if [ ! -f "$MEMORY_ROOT/feedback_seniority_and_workflow.md" ]; then
    subst_copy "$KIT_DIR/templates/feedback_seniority_and_workflow.md" "$MEMORY_ROOT/feedback_seniority_and_workflow.md"
    printf '  %sok%s seeded feedback_seniority_and_workflow.md\n\n' "$GREEN" "$NC"
else
    printf '  %sskip%s already present\n\n' "$YELLOW" "$NC"
fi

# ============================================================
# Anchor + memory clone
# ============================================================
printf '%sGenerating GEMINI.md...%s\n' "$BOLD" "$NC"
subst_copy "$KIT_DIR/templates/GEMINI.md.template" "$TARGET/GEMINI.md"
if ls "$MEMORY_ROOT"/*.md >/dev/null 2>&1; then
    bash "$SCRIPTS_DIR/clone-memory.sh" "$TARGET/GEMINI.md" "$MEMORY_ROOT" >/dev/null || \
        printf '  %swarn%s memory clone skipped\n' "$YELLOW" "$NC"
fi
printf '  %sok%s GEMINI.md (memory cloned)\n\n' "$GREEN" "$NC"


# ============================================================
# Plan-mode hook
# ============================================================
printf '%sPlan-mode hook...%s\n' "$BOLD" "$NC"
printf '  %snote%s this agent exposes no UserPromptSubmit hook; the context\n' "$BLUE" "$NC"
printf '       script is available but not auto-registered.\n\n'

# ============================================================
# Summary
# ============================================================
RULES_COUNT="$(grep -c '^### ' "$RULES_OUT" || true)"

cat <<EOF
${GREEN}${BOLD}OK gemini-init complete${NC}

${BOLD}Installed at:${NC}
  ${TARGET}/GEMINI.md
  ${TARGET}/.gemini/rules.md
  ${TARGET}/.gemini/scripts/

${BOLD}Summary:${NC}
  Agent:      Gemini CLI
  Rules:      ${RULES_COUNT}
  Stacks:     ${STACKS:-universal only}
  Memory key: ${MEMORY_KEY}

${BOLD}Note:${NC} Custom commands are TOML with prompt/description; reload with /commands reload

${BOLD}Next steps:${NC}
  1. Finish the bootstrap conversationally — reference:
     ${BLUE}@${KIT_DIR}/BOOTSTRAP.md${NC}
  2. Install git hooks:  bash ${TARGET}/.gemini/scripts/install-hooks.sh all
  3. Stage CI workflow:  bash ${TARGET}/.gemini/scripts/install-workflows.sh all
EOF
