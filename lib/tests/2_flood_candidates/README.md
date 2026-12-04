# 2_flood_candidates

Level 2. Combines the suspicious units of four level 1 tests into flood
candidates. A single level 1 signal has an ordinary explanation (a heartbeat,
a startup burst, a peak hour); a candidate is reported only when the
combination of signals named by a flood type is present.

## Evidence

Each kind of evidence comes from one level 1 test, set in
`params.evidence_tests`:

| Kind | Default test | Unit read | Answers |
| --- | --- | --- | --- |
| `count` | `1_event_uniqueness` | `event` | which event (occurs very often) |
| `rate` | `1_inter_arrival` | `event` | which event (repeats very fast) |
| `volume` | `1_time_dist` | `time_window` | when (busy window) |
| `repetition` | `1_event_composition` | `time_window` | when (repetitive window) |

A level 1 test that is missing or not `completed` gives no evidence of its
kind, with a warning; it is never treated as a negative result. The test is
skipped only when no evidence of any kind is available. The level 1 test names
are read from the YAML, never from the code, and every one of them must be
listed in `info.dependencies`.

## Algorithm

1. **Event evidence.** Events flagged by the `count` and `rate` tests are
   matched by their `values`; two empty values count as equal.
2. **Linking events to windows.** For each flagged event and each `volume` or
   `repetition` window:

   ```
   enrichment = (event rows in window / window rows) / (event rows / all rows)
   ```

   The event is linked to the window, and gains that window's kind of evidence,
   when `enrichment >= link_min_enrichment`. An ordinary event that grows with
   a peak hour keeps its usual share, so its enrichment stays near 1. An event
   can only reach `1 / (its share of all rows)`, so with the default 2.0 an
   event making up more than half the data cannot be linked; such an event is
   normally flagged by both event tests.
3. **Event candidates.** Every flood type that lists `count` or `rate` is
   checked against each event's evidence; an event with at least one matching
   type is a candidate.
4. **Window candidates.** For every flood type with only `volume` and/or
   `repetition`, the candidate windows are the times where all its kinds hold
   (the intersection of the merged windows of those kinds). This needs both
   window tests to use the same time bins; if their `time_bin` or `bin_edges`
   features differ, no window candidates are made, with a warning. Window rows
   are selected with `tlib.rows_in_window()`.
5. **Cross-references.** One attack can give both an event candidate and a
   window candidate. Both are reported: the event lists its linked windows,
   and the window lists the linked event candidates. Grouping them into one
   attack is left to a severity test.

A candidate can match several flood types; all of them are listed.

## Parameters (`etc/t_config.yaml`)

| Parameter | Meaning |
| --- | --- |
| `evidence_tests` | Level 1 test for each of `count`, `rate`, `volume`, `repetition`. |
| `link_min_enrichment` | Minimum enrichment for linking an event to a window (finite, > 0). Default 2.0. |
| `flood_types` | Name → list of evidence kinds. A candidate gets the type when it has every listed kind. |

Default flood types:

| Type | Evidence | Meaning |
| --- | --- | --- |
| `event_flood` | count + rate | An event occurs very often and very fast. |
| `window_flood` | volume + repetition | A time window is busy and full of repeats. |
| `dominant_flood` | count + volume | A frequent event makes up a busy window. |
| `burst_flood` | rate + volume | A fast event floods a busy window. |

`flood_types` is the sensitivity setting: add, remove, or edit combinations.
For example `strict: [count, rate, volume, repetition]` alone reports only
candidates with all four kinds of evidence, and adding
`rate_repeat: [rate, repetition]` also reports fast events in repetitive but not
busy windows.

## Results

| Kind | Name | Content |
| --- | --- | --- |
| metric | `candidate_count`, `event_candidate_count`, `window_candidate_count` | Numbers of candidates. |
| feature | `flood_type_counts` | Number of candidates of each configured flood type. |
| table | `flood_candidate_df` | One row per candidate: `UnitType`, `FloodTypes`, `Evidence`, `EvidenceCount`, `Rows`, `Start`, `End`, `MaxEnrichment`, event columns. |
| suspicious unit | `event` | `values`, `occurrences`, `flood_types`, `evidence`, `windows` (each with `kind`, `start`, `end`, `event_rows`, `window_rows`, `enrichment`); measure `evidence_count`. |
| suspicious unit | `time_window` | `start`, `end`, `index_list`, `flood_types`, `evidence`, `linked_events`; measure `evidence_count`. |
| artifact | `profile_2_flood_candidates_<stage>.csv` | `flood_candidate_df`. |

The unit types are the same as at level 1, so later levels and trimming can read
level 1 and level 2 units the same way. For an event unit, `Start`/`End` in the
table span its linked windows.
