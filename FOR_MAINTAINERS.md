# For maintainers

Notes for maintaining this repo. End users don't need to read this.

## Refreshing the CI license-validated volume

The `smoke.yml` workflow needs a pre-validated InfluxDB 3 Enterprise
`influxdb-data` volume so CI does not require clicking a validation email on
every run.

To refresh:

1. On a workstation with a maintainer email: `make clean && make up`. Complete
   the validation click.
2. `docker run --rm -v influxdb3-ref-bess_influxdb-data:/src -v $PWD:/out alpine sh -c 'cd /src && tar cf /out/license-archive.tar .'`
3. `base64 -w0 license-archive.tar | pbcopy` (macOS) or
   `base64 -w0 license-archive.tar | xclip -selection clipboard` (Linux).
4. Set GitHub repo secret `INFLUXDB3_LICENSE_ARCHIVE_B64` to the paste.
5. Set GitHub repo secret `INFLUXDB3_ENTERPRISE_EMAIL` to the maintainer email.

Refresh when the license expires or its trial period needs renewal.

## Scenario integration tests

`tests/test_scenarios/` runs against a LIVE running stack (not a per-test
testcontainer). To run locally:

```bash
make up                              # stack must be up
./.venv/bin/pytest tests/test_scenarios -q -m scenario
```

The session-scoped fixture in `tests/conftest.py` reads the operator token
from inside the running `influxdb3` container. If the stack isn't up, all
scenario tests skip with a clear message.

The scenario tests are NOT wired into the main CI flow yet (`.github/
workflows/scenarios.yml` is still `if: false`). Wiring them in requires a
reusable stack-up step with license-volume restore — same pattern as
`smoke.yml`. Task for Phase 2 when this pilot becomes the template.

## Plan amendments

`docs/superpowers/plans/2026-04-23-bess-pilot.md` in the meta-repo has the
full list of 17 amendments captured from live Checkpoint #1 and #2 runs —
required reading when extracting this repo's patterns for the other 7
reference architectures.
