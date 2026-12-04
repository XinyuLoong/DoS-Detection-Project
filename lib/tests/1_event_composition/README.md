# 1_event_composition

Level 1. Measures how much of each time window is repetition of the same events.

`1_time_dist` flags busy time bins, but it cannot tell a bin that is busy
because many different events happen (for example a distributed flood, or a
normal busy period) from a bin full of one or a few repeated events (an exact
flood). This test counts only the repetition.

## Algorithm

1. Split timestamps into fixed-width bins with `tlib.make_time_bins()`, the
   same bins as `1_time_dist`.
2. For each bin: `RepeatedRows = Rows - UniqueEvents`, where `UniqueEvents` is
   the number of distinct event patterns (`event_column_list`) in the bin.
3. Score the per-bin repeated-row counts with `tlib.clustering_outlier_score()`.
4. If the score exceeds `ec_anom_cutoff_score` and the outlier cluster has more
   repetition, merge its bins into time windows with `tlib.outlier_time_windows()`
   (as `1_time_dist` does) and report each window as a suspicious `time_window`
   unit. Each unit also names the most frequent event in the window. Window rows
   are selected with `tlib.rows_in_window()`, so a window that ends at the last
   bin edge keeps the rows on that edge, as the binning does.

## Parameters (`etc/t_config.yaml`)

| Parameter | Meaning |
| --- | --- |
| `ec_anom_cutoff_score` | Anomaly score threshold. |
| `time_bin` | Time bin size in seconds; reduced for short time ranges, as in `1_time_dist`. |

## Results

| Kind | Name | Content |
| --- | --- | --- |
| metric | `anomaly_score` | Clustering outlier score of repeated rows per bin. |
| metric | `repeated_row_ratio` | Repeated rows / all rows, over all bins. |
| feature | `time_bin`, `bin_edges`, `bin_repeated_rows` | Binning and per-bin values. |
| feature | `clustering` | Same structure as `1_time_dist`. |
| table | `event_composition_df` | All bins: `BinStart`, `Rows`, `UniqueEvents`, `RepeatedRows`. |
| table | `suspicious_window_df` | One row per suspicious window: `Start`, `End`, `Rows`, `RepeatedRows`. |
| suspicious unit | `time_window` | `start`, `end`, `index_list`, `top_event`, `top_event_count`; measure `repeated_rows`. |
| artifacts | `profile_1_event_composition_<stage>.png/.csv` | Rows and repeated rows per bin; `event_composition_df`. |

Skipped, with a warning, when there is no real timestamp column, all
timestamps are equal, or there are fewer than 3 bins. A skipped result has no
`anomaly_score`. When all bins have the same repeated-row count, the test
completes with `anomaly_score` 0, a warning, and no suspicious units.

`RepeatedRows` is the total number of extra copies in a bin over all events,
not the count of one event. It tends to rise with `Rows` in any busy period
where common events scale up together, so this test is not fully independent of
`1_time_dist`; whether to replace it with a per-event concentration measure will
be decided after level 2 is tested on real data.

A window flagged by `1_time_dist` but not by this test is busy without being
repetitive, which is the pattern a distributed flood is expected to show.
