# The demo seed: Track 1 data for a fresh clone

A fresh clone has an empty database. Without data, the profile of the demo building
answers 503 `data_not_loaded`, and Track 6 has no violations to work from. Loading the
whole city (`make ingest-all`) takes about an hour online. The `demo-seed` service loads
only the lots the demo needs, during `docker compose up`.

## What it loads

The lots are `DEMO_BBLS` in `.env`, comma-separated. When it is empty, the seed loads
these three:

| BBL | Lot | Why |
|---|---|---|
| 1008370012 | 55 W 35 St | The demo building: open HPD, ECB and DOB NOW violations |
| 1015590019 | The canary | The regression lot the tests are recorded from |
| 1010540054 | 440 W 45 St | The fallback demo |

For those lots, in order, it loads only what the database lacks:

1. **ACRIS document control codes**, if the table is empty. It is a reference table of
   126 rows, so it is loaded whole, and its source date is recorded.
2. **Building Footprints and PLUTO**, as a `--bbl` slice, for the lots PLUTO has no row
   for. Footprints come first, because the per-lot fetches find a lot's buildings by BIN.
3. **Every per-lot dataset** (`fetch_bbl`: violations, permits, ACRIS records) for the
   lots without a successful fetch of each.

It never fetches again what is already there. The API refreshes a lot when its profile
is opened online, after the data's time to live.

## A slice is not a load

A `--bbl` run of `ingest_footprints` or `ingest_pluto` writes the rows of those lots only.
Like a `--limit` run of the bulk jobs, it records no `source_as_of` (and, for PLUTO, no
release version). So after a seed:

- the profile's PLUTO and footprints sources say **not loaded**, honestly, instead of
  showing a date for a dataset that is mostly absent;
- every lot outside the slice answers **404**, as after a `--limit` run, because PLUTO
  counts as loaded but has no row for it;
- a later full load (`make ingest-all`) records the date as usual.

You can run a slice by hand:

    docker compose run --rm ingest python -m pipelines.ingest_pluto --no-dry-run --bbl 1008370012

`ingest_acris_codes` takes no `--bbl`: its rows have no lot.

## When it cannot load

The seed never stops `docker compose up`:

- **The data is there** (this laptop, every `up` after the first): it reads the database,
  logs `already loaded; no network used` and exits 0.
- **No network**: it makes one request to NYC Open Data. If that fails, it logs `NYC Open
  Data is not reachable (...); skipped` and exits 0 without writing anything. The profile
  fetches a lot the first time it is opened online.
- **Too slow**: after 600 s (`--timeout`) it stops, keeps what has loaded, and exits 0.

Each case is in `docker compose logs demo-seed`. The api waits for the seed to finish.
The bff and web do not depend on it.

`make demo-seed` runs the seed with `--strict`, which exits 1 when anything is still
missing. Use it to check a database by hand.

## Known gap, reported and left as it is

`ingest_pluto --limit N` still records `source_as_of` and the release version, unlike
the other bulk jobs. A capped PLUTO run therefore dates the whole dataset. The Track 2
handover also notes this gap. It is not changed here: the `--bbl` slice in the same file
records neither.

## Tests

`apps/api/tests/test_demo_seed.py` covers the following:

- `$where` interpolates only 10-digit lots, in each source's column type: PLUTO `bbl` is
  a number, footprints `base_bbl` and `mappluto_bbl` are text;
- a footprints or PLUTO slice writes the lot and leaves the date and the version empty;
- a seed on an empty database loads the canary. A second seed through a transport that
  fails every call makes no call. The profile answers 200 for the canary and 404 for its
  neighbour, still without a call;
- offline, the seed makes one request, writes nothing and logs why. It stops at its time
  budget;
- `main` exits 0 unless `--strict`, and 2 on a bad argument.

`apps/agents/tests/test_compose.py` checks the service:

- it gets the database login and no other secret;
- it is on the default network only and publishes no port;
- it runs after `migrate`, and the api waits for it.
