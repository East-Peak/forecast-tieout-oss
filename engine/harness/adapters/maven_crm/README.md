# Maven CRM adapter

Maps the Maven Analytics "CRM Sales Opportunities" dataset (a fictitious company, public domain) to
harness extracts, to test the harness on data its own generator did not write. The files are not in
this repository; get them from Maven Analytics by that dataset name and keep them elsewhere.

## Mapping assumptions (details in `convert.py`)

- Created is `engage_date`; closed is `close_date`. A deal closing after the as-of date is open then.
- Prospecting rows have no date and are left out.
- Open deals, and lost deals, carry the product's list price; a won deal carries `close_value`.
- Segment is the owning agent's regional office, and the AE team is the same office.
- Agents are AEs with an assumed start of 2016-01-01 (no roster dates exist).
- No leads, campaigns, stage history or plan exist; the engine reports them unavailable.

## Run

    python -m engine.harness.scripts.second_shape <dataset folder> --as-of 2017-06-30 2017-09-30 --draws 30

As-of dates must be month ends. Results rest on about 14 months of history (closes begin 2017-03-01),
so read them as a test of the shape, not of accuracy.
