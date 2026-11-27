## Summary

<!-- Briefly describe what this PR changes and why. -->

## Type of Change

- [ ] Bug fix
- [ ] New feature / clip style / preset
- [ ] Refactor / cleanup
- [ ] Documentation / website (`web/`)
- [ ] CI / tooling

## Verification

- [ ] `uv run pytest -q` passes
- [ ] `cd web && npx tsc --noEmit && npm run build` passes (if `web/` was touched)
- [ ] No stdout prints added to MCP or pipeline modules (stderr logging only)
- [ ] External binaries invoked via `argv` lists only (no `shell=True`)
- [ ] No API keys or secrets committed

## Notes / Screenshots

<!-- Optional before/after screenshots, sample clip specs, or reviewer notes. -->
