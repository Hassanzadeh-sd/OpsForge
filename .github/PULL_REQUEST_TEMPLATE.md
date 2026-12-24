# Summary

What does this change do in one or two sentences?

## Motivation

Which operations problem does this solve, or which roadmap milestone does it
advance? Link the issue or the docs/ROADMAP.md item.

## Changes

- What changed, file by file for anything non-obvious.

## Safety review (leave items in, tick what applies)

- [ ] No credentials, tokens, kubeconfigs or internal URLs added to source, fixtures, docs or logs.
- [ ] Read-only boundaries respected: adapters stay read-only; mutations only through the OpsJob approval chain and the action webhook.
- [ ] v1 API, adapter and plugin contracts stayed additive (or a parallel v2 was added).
- [ ] New commands or endpoints come from a fixed whitelist with validated parameters.
- [ ] Recovery is proven by fresh evidence, not by API success or exit codes.

## Tests

How was this verified? Paste the commands and results.

```text
python -m pytest tests
cd frontend/modern && npm run build
```

- [ ] `make verify` (or the equivalent commands) is green.
- [ ] New behavior has tests, including failure, timeout and redaction paths.
