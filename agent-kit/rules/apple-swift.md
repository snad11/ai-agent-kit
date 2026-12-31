# Stack rules: Swift (macOS and iOS)

Appended to `rules.md` when the project has a `Package.swift` or an Xcode project.

### SW-01: Secrets go in the Keychain
**Status:** ACTIVE (CRITICAL, blocked by the hook and CI)
**Why:** `UserDefaults` is a plain file on disk.
**Detect:** `UserDefaults` or `@AppStorage` with a key naming a token, password, secret or API key.
**Fix:** use the Keychain through the Security framework.

### SW-02: Never build a shell command from a string
**Status:** ACTIVE (CRITICAL, blocked by the hook and CI)
**Why:** a file, network or sender name can contain `;` or `$()` and become a command.
**Detect:** `/bin/sh`, `/bin/bash` or `/bin/zsh` in Swift; AppleScript or JavaScript source that has values joined into it.
**Fix:** run the program directly with `Process` and an arguments array. Pass values to scripts as arguments.

### SW-03: No `try!` or `as!` in app code
**Status:** ACTIVE (WARNING). Tests may use them.
**Why:** each one is a crash waiting for unusual input.
**Fix:** use `do/catch`, `try?` or `as?`, and handle the failure where the person can see it.

### SW-04: No `print()` in app code
**Status:** ACTIVE (WARNING). Tests and command-line tools may use it.
**Fix:** use `Logger` from the `os` framework, and mark private values as private.

### SW-05: Slow work stays off the main thread
**Status:** ACTIVE (review)
**Detect:** disk, network or `Process` work inside a SwiftUI `body`, a computed view property or a `@MainActor` function without `Task.detached` or a background actor.
**Fix:** load once with `.task`, keep the result in the model, and show progress while it runs.

### SW-06: Report partial results
**Status:** ACTIVE (review)
**Why:** `compactMap` over `try?` hides failures, so 3 of 5 looks like success.
**Fix:** return what worked, what was skipped and what failed, and show all three.

### SW-07: Every interface change works for everyone
**Status:** ACTIVE (review)
**Detect:** icon-only buttons with no label, meaning carried by color alone, fixed text sizes, or layouts not checked in dark mode.
**Fix:** add accessibility labels, pair color with text or a symbol, use text styles, and check both appearances.

### SW-08: Public API in shared targets is documented and tested
**Status:** ACTIVE (review)
**Detect:** a new `public` function or type in a library target with no `///` summary or no test.
**Fix:** add one short summary and at least one normal and one failure test.
