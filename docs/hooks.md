# DSDD early hooks

Hooks give an agent an early warning while it edits or starts a session. They
are optional support. The deterministic operations still validate every
protected write, plan, integration, and delivery, so a missing, disabled, or
failing hook never becomes a way to bypass a mandatory check.

## Shared behaviour

| Behaviour | What it does | Blocks? |
| --- | --- | --- |
| Before an edit | Rejects direct agent writes to clearly harness-owned files. | Yes, for those paths only |
| After an edit | Parses a spec-module or proposal delta and shows new grammar diagnostics. | No |
| Session start or resume | Names the product and shows the status query. | No |
| Publication commands | Not installed. This is not a DSDD policy and the upstream attribution rule was not ported. | — |
| Harness version | Never enforced by a hook. The recorded version in `product.yaml` is informational. | No |

The protected paths are defined in `src/dsdd/hooks.py`:

- `product.yaml`
- `specs/_map.yaml` and `specs/_points.yaml`
- frozen `propose/<ref>/propose.yaml` and `propose/<ref>/spec-deltas/`
- `release/<delivery>/release.yaml`
- `docs/plans/<proposal>/<task>/plan.yaml` and `findings.yaml`
- `contracts.lock`

Ambiguous files are deliberately not protected. A path is considered only when
the product root can be identified from the working directory (or
`DSDD_PRODUCT_ROOT`); outside that root the hook stays silent.

The post-edit check reports diagnostics only when the result changes. Its small
cache lives under `${XDG_CACHE_HOME:-~/.cache}/dsdd/hooks` or
`DSDD_HOOK_STATE`. Incomplete drafts are allowed; closing the operation still
runs the core validation.

The session notice reads only the manifest needed to name the product. It does
not fetch, load the full operation state, or inspect product repositories.

## Claude Code

`scripts/hook.py claude` reads the hook JSON on stdin and emits Claude Code's
hook-specific JSON. `scripts/install_hooks.py` merges these entries without
replacing existing settings:

- `PreToolUse` for `Edit|Write|MultiEdit|NotebookEdit`: deny protected paths.
- `PostToolUse` for the same tools: report spec and delta diagnostics.
- `SessionStart` for `startup|resume`: add the light session context.

Install against an explicit settings file:

```sh
python3 scripts/install_hooks.py --claude-settings "$CLAUDE_SETTINGS"
```

Use `--dry-run --json` to inspect the merge first. The merge is idempotent and
preserves unrelated hooks, including an existing `PreToolUse` Bash command. If
a hook process fails or the installation is removed, the core checks remain.

The command records the Python interpreter and hook path used at installation
time. Re-run the installer if the DSDD checkout or its environment moves.
A real Claude Code session is only claimed after the compatibility check in
§5 of the follow-up plan has been run.

## OpenCode

`scripts/opencode_plugin.js` is a template for `.opencode/plugins/dsdd-hooks.js`.
Install it with:

```sh
python3 scripts/install_hooks.py --opencode-root /path/to/product
```

Passing only `--opencode-root` leaves Claude settings untouched; passing only
`--claude-settings` leaves OpenCode untouched. The installer never overwrites
an existing plugin file. The template calls the
same `scripts/hook.py` checks and uses `tool.execute.before` and
`tool.execute.after`. It also attempts a best-effort session notice from the
plugin event bus. OpenCode versions differ in plugin hook names and event
payloads; verify the installed version before relying on the adapter. The
deterministic checks remain authoritative regardless of the plugin result.

## Codex

No early editor or session hook is assumed for Codex. Use the normal skills and
the deterministic operations; the core still protects harness-owned files and
validates drafts. This is a documented limitation, not a claim of compatibility.

## Tests

`tests/test_hooks.py` covers protected-path decisions, the `product.yaml`
exception for ordinary files, delta and spec diagnostics with deduplication,
session context, Claude merge preservation and idempotence, and the OpenCode
no-overwrite rule. These are fixture tests of the adapter logic; they do not
prove that a particular agent version invokes the events.
