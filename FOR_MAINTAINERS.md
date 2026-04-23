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

## Scenario integration tests (deferred)

`tests/test_scenarios/` is intentionally empty. The scenario-integration
tests documented in the original pilot plan predate the actual-working admin
token bootstrap flow (see `ARCHITECTURE.md` § "Token bootstrap"). They need
a rewrite using the offline admin-token pattern and the correct CLI flag
forms before they'll pass. Tracked as follow-up.

## Plan amendments

`docs/superpowers/plans/2026-04-23-bess-pilot.md` in the meta-repo has the
full list of 17 amendments captured from live Checkpoint #1 and #2 runs —
required reading when extracting this repo's patterns for the other 7
reference architectures.
