# Third-party notices

Sim Coach's own code and documents are under the MIT License in `LICENSE`. This file lists the parts of
this repository that come from others, under their own terms.

## OpenStreetMap data

The corner names and track outlines used for automatic corner naming are derived from OpenStreetMap.

**© OpenStreetMap contributors.** The data is available under the Open Database License (ODbL) 1.0:
<https://www.openstreetmap.org/copyright>, <https://opendatacommons.org/licenses/odbl/1-0/>.

This covers these files, which stay under the ODbL rather than the MIT License:

- `analysis/data/osm/relation-38566.json` and `analysis/data/osm/relation-9291096.json`
- `docs/reference/tools/corners/rel38566.json`, `rel9291096-imola.json` and `rel284565-monza.json`
- `analysis/data/osm-tracks.json`
- the corner-name tables built from them: `analysis/data/imolaams2-imola-gp-2005-names.json`,
  `analysis/data/monza-2020-corner-names.json`, `analysis/data/nordschleife-2025-24hr-names.json` and
  `docs/reference/nordschleife-corner-table.json`

The command `python -m analysis.gazetteer add` fetches more of this data on request; what it stores is
under the same terms. The Nordschleife's corner positions were also checked against the section table
of the German Wikipedia article "Nordschleife"; that table itself is not included.

## SecondMonitor

Some notes in `docs/reference/` quote short excerpts of SecondMonitor's source code, with links to it, to
explain how Automobilista 2's shared memory behaves. No SecondMonitor code is part of the app.

> MIT License — Copyright (c) 2023 Matus Celko
> <https://gitlab.com/winzarten/SecondMonitor>

## Game telemetry headers

Some notes in `docs/reference/` quote single lines of the Project CARS 2 / Automobilista 2 shared-memory
and UDP headers (field names, units and ranges) to document what each field means. Those headers are
© their respective owners and are not included in this repository; `docs/reference/tools/verify.sh`
downloads the header from its public source when it is run, for `shm_probe.c` to measure.

## Names

Automobilista 2, SimHub and the other product names mentioned in this repository are trademarks of their
respective owners. Sim Coach is an independent project and is not affiliated with or endorsed by them.
