# 1_inter_arrival

Level 1. Measures how fast each event pattern repeats.

`1_event_uniqueness` counts occurrences regardless of time: 1000 rows spread
over a month and 1000 rows within one minute look the same to it. This test
separates the two by looking at the gaps between consecutive occurrences.

## Algorithm

1. Group rows by `event_column_list`, sort each group by timestamp, and take
   the median gap between consecutive occurrences (`MedianGap`). An empty
   field is part of the event pattern (`dropna=False`), as in the time tests.
2. Keep event patterns with at least `ia_min_occurrences` rows.
3. `Rate = 1 / max(MedianGap, ia_gap_floor)`. Timestamps are whole seconds in
   the current data, so a burst gives gaps of 0 and the floor keeps the rate finite.
4. Score the rates with `tlib.clustering_outlier_score()`, as
   `1_event_uniqueness` does with occurrence counts.
5. If the score exceeds `ia_anom_cutoff_score` and the outlier cluster has the
   higher rate, report each of its events as a suspicious `event` unit.

## Parameters (`etc/t_config.yaml`)

| Parameter | Meaning |
| --- | --- |
| `ia_anom_cutoff_score` | Anomaly score threshold. |
| `ia_min_occurrences` | Minimum rows for an event pattern to be analyzed (integer >= 2). |
| `ia_gap_floor` | Smallest median gap used for the rate, in timestamp units (> 0). |

## Results

| Kind | Name | Content |
| --- | --- | --- |
| metric | `anomaly_score` | Clustering outlier score of the rates. |
| metric | `analyzed_event_count` | Event patterns with enough occurrences. |
| metric | `min_median_gap` | Smallest median gap among analyzed events. |
| feature | `clustering` | Same structure as `1_event_uniqueness`. |
| table | `inter_arrival_df` | Event columns, `Occurrences`, `MedianGap`, `Rate`. |
| table | `suspicious_event_df` | Rows of `inter_arrival_df` in the outlier cluster. |
| suspicious unit | `event` | `values` and `occurrences` of the event; measure `median_gap`. |
| artifacts | `profile_1_inter_arrival_<stage>.png/.csv` | Occurrences vs median gap; `inter_arrival_df`. |

Skipped, with a warning, when there is no real timestamp column or when fewer
than 3 event patterns have enough occurrences. A skipped result has no
`anomaly_score`. When all rates are equal, the test completes with
`anomaly_score` 0, a warning, and no suspicious units.
