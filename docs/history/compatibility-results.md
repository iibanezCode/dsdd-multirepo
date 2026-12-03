# Compatibility checks after the follow-up work

Date: 2026-12-03. Environment: macOS arm64, DSDD checkout in
`/Users/igoribanez/Documents/Personal/DSDD` with local changes, isolated
fixtures only. No product checkout was queried and no repository was published.

This is a bounded check of skill/helper discovery, hook availability, and the
request/response exchange where the environment allowed it. It does not claim
that every criterion in the follow-up plan is verified for every agent.

## Summary

| Environment | Binary | Real session check | Hook check | Result and limits |
| --- | --- | --- | --- | --- |
| Claude Code | `/opt/homebrew/bin/claude`, cask 2.1.311 | Not completed | Adapter and installer-fixture checks only | The CLI did not return from `--help` or `--version` within a 30–120 s bound, so no session or event activation was observed. |
| OpenCode | Not found on `PATH` | Not completed | Template syntax and isolated install only | The plugin template passed `node --check` and installed into a temporary checkout without overwriting an existing file. Event names and payloads were not exercised against a running OpenCode version. |
| Codex | Not found on `PATH` | Not completed | None assumed | No early hook is documented or claimed for Codex. The deterministic operations remain the mandatory controls. |

## Checks actually run

### Claude Code

- Invoked `scripts/hook.py claude` with fixture `PreToolUse`, `PostToolUse`,
  and `SessionStart` JSON payloads.
- `PreToolUse` denied a direct edit of `product.yaml` with a clear reason.
- `PostToolUse` reported the incomplete spec item once for the session.
- `SessionStart` identified the fixture product and printed the status query
  without fetching or loading product repositories.
- Ran `scripts/install_hooks.py --claude-settings TEMP --dry-run --json` against
  a copy of the existing user settings. The merge reported a change while the
  existing `PreToolUse` Bash command (`rtk hook claude`) remained intact.
- No DSDD entry was left in the real `~/.claude/settings.json`; installation
  into the user's live settings was not performed.

### OpenCode

- `node --check scripts/opencode_plugin.js` passed.
- `scripts/install_hooks.py --opencode-root TEMP --json` created
  `.opencode/plugins/dsdd-hooks.js` with the local Python and hook paths, and
  did not modify Claude settings.
- Running the plugin was not possible because no `opencode` binary was found.
  The adapter's use of `tool.execute.before`, `tool.execute.after`, and the
  event bus is therefore unverified against a concrete OpenCode version.

### Codex

- No `codex` binary was found and no early hook event is assumed.
- Skills and helpers were not exercised in a Codex session. Core checks are
  covered by the Python fixture suite, not by Codex execution.

## Session exchange and skills

The automated tests submit role responses through the helper's request files,
but those responses are simulated by test handlers. They are not evidence of a
real independent drafting, verification, or implementation session in Claude
Code, OpenCode, or Codex. The tests do cover rejection of a result that does not
match the outstanding request and the rule that only pinned inputs accredit a
role response.

## Test evidence

`PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v` ran 82 tests
successfully in 475 s. This includes hook fixtures, informational harness
version stamping and status, review impact and restart behavior, the plan
verifier's persisted-data review, protected paths, and the existing workflow
and delivery fixtures.

These results do not demonstrate:

- that Claude Code, OpenCode, or Codex loads the skills and hook adapters in a
  real session;
- that an OpenCode plugin event matches the current event payload;
- that independent sessions were used for any review;
- that all semantic persisted-data changes can be detected;
- that every concurrency or interruption scenario is impossible.
