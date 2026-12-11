# Project Track — DoS Detection Project

## 1. Project Summary

This project detects DoS / DDoS flooding in large logs of timestamped events (CSV files or a MySQL table with about 200K records, built from real logs of MCS computers). It is supervised by Florin Manolache and extends the profiling part of TRIM, an existing framework that scores the information content of log records and trims low-information ones. TRIM's profiling originally ran only a very basic clustering analysis. The goal is to expand that into a stronger, multi-layer detection system.

The core idea is **layered detection**:
- **Level 1 tests** look at the data from one angle each, such as how often an event repeats or how dense the timestamps are.
- **Level 2 tests** (and higher) combine and cross-check lower-level results to reach a bigger-picture conclusion, such as whether a cluster of events is a real flood and how severe it is.

The work so far has focused on exact flooding, where the same event repeats in a burst. The planned extension to distributed flooding (DDoS) rests on one idea: run the same detection while ignoring one or two columns, and look for patterns that stay stable as columns are added or removed.

Synthetic attacks are injected into real background data to produce labeled datasets. These make it possible to measure how well the tests detect floods and to tune their parameters.

From an engineering perspective, the main deliverable is a modular framework. Detection tests can be dropped in at any level, and their results are passed to higher levels through a well-designed, documented API. The current result is an offline research prototype, not a real-time blocking system.

Background reading: the two TRIM papers, `trim-models-v2.pdf` and `trim-runs-v2.pdf`. 

---

## 2. Repository Walkthrough

### 2.1 Profiling code

| Path | Purpose |
| --- | --- |
| `bin/trim_profile.py` | Profiling entry point. Prepares the input, calls the runner, saves reports by data stage, and exposes the `-iter` iteration entry point and `-l` (list tests, check dependencies). Can run on its own or be called from `trim.py -p` |
| `bin/profile_runner.py` | Runs the profiling workflow. Builds the shared context (DataFrame, event columns, timestamp column, config, output directory), reads `profile_levels` from the config, loads each test module dynamically, checks it, enforces declared dependencies, and runs the tests level by level. Also lists all available tests for `-l` |
| `bin/profile_report.py` | Defines the standard `test_result` and the stage-level profile report, plus helper APIs for writing results and for reading lower-level results from higher-level tests |
| `bin/profile_iteration.py` | Wrapper for parameter iteration (tuning). Currently it runs the profiling workflow once |
| `bin/trim_lib.py` | Shared helpers used by the tests: event statistics, KMeans-based anomaly scoring (`clustering_outlier_score`), time binning (`make_time_bins`), outlier-window merging (`outlier_time_windows`) and window row selection (`rows_in_window`), verbose printing, and so on |
| `etc/trim_config.yaml` | Global configuration. The `profile.profile_levels` section sets which tests run at which level and in what order |
| `lib/tests/<test_name>/` | One folder per profiling test. `t_test.py` holds `get_info()` and `run(profile_context, profile_report, level_name)`; `t_config.py` loads and validates the config; `etc/t_config.yaml` holds the test's metadata (name, level, description, dependencies, iteration support) and parameters |
| `lib/tests/event_uniqueness/` | Level 1. Counts how often each event occurs and finds patterns that repeat unusually often |
| `lib/tests/time_dist/` | Level 1. Measures timestamp density per time bin and finds suspicious time windows |
| `lib/tests/row_dup/` | Level 1. Finds exact duplicate rows (same event and same timestamp) |
| `lib/tests/flood_score/` | Level 2. Combines repetition and time concentration (Occurrences / StdDev(timestamp)) to score flood candidates and recommend trimming |
| `lib/tests/1_event_uniqueness/`, `1_time_dist/` | Level 1. Based on `event_uniqueness` and `time_dist`, with the same output layout as the other `1_*` tests: only a minority cluster with the higher value is flagged, event units carry `occurrences`, `1_time_dist` windows carry `top_event`, and `time_dist_df` is one row per time bin |
| `lib/tests/1_inter_arrival/` | Level 1. Median gap between consecutive occurrences of each event; flags events that repeat at an unusually high rate |
| `lib/tests/1_event_composition/` | Level 1. Repeated rows (rows - distinct events) per time bin; flags windows dominated by repeated events, as opposed to windows that are only busy |
| `lib/tests/2_flood_candidates/` | Level 2. Combines the suspicious units of the four `1_*` tests into event and time-window flood candidates. The level 1 tests, the event-window link threshold, and the reported combinations (flood types) are set in its YAML |
| `lib/tests/_template/` | Template for a new test. Copy the folder and follow its README |

### 2.2 Synthetic data generation

| Path | Purpose |
| --- | --- |
| `input/data_generate.py` | Command-line entry point for generating a labeled synthetic dataset from a reference CSV |
| `bin/generation_runner.py` | Loads generator modules, resolves event groups, and builds one synthetic experiment. Writes a CSV and a JSON record of the effective parameters, seed, attack windows, and counts |
| `lib/generators/` | One folder per generator type (`normal`, `exact`, `distributed`; `normal` samples with or without replacement, `replace`), each with `g_config.py` (defaults) and `g_generate.py` (logic). Also holds `common.py` (shared helpers), `_template/`, and a README describing how to use them |
| `etc/generation_config/` | YAML experiment configurations. `_template.yaml` is the default; the other files are ready-made experiments |
| `tests/` | Unit tests for data generation (`test_generation.py`) and evaluation (`test_evaluation.py`) |

### 2.3 Evaluation on synthetic data

| Path | Purpose |
| --- | --- |
| `bin/trim_evaluate.py` | Evaluation entry point (`-e` experiment config, `-v`, `-iter`). Normal profiling has no labels; this entry point scores the tests on labeled synthetic data |
| `bin/evaluation_runner.py` | For every dataset and seed of an experiment: generates the data with `data_generate.py`, reads it with `trim_input`, runs the scheduled tests with `profile_runner` (or through `profile_iteration` with `-iter`), and scores each test's suspicious units against the injected attacks. Writes `runs.csv`, `attacks.csv`, `units.csv`, and `summary.csv` |
| `etc/experiment_config/` | Experiment configurations: reference data, seeds, the window hit threshold `hit_min_coverage`, and a list of datasets, each given by a generation config file or written inline. `_template.yaml` is the template; `e0_background.yaml` (false alarms on background only) and `e1_exact_flood.yaml` (single-event flood, rate x duration grid) are the first experiments |

Scoring works on unit types, not test names. An `event` unit hits an attack when its values equal one of the attack's events; a `time_window` unit hits an attack when it holds at least `hit_min_coverage` of the attack's rows (0.5 in the template). A window that holds fewer attack rows is ignored (`partial` in `units.csv`): it is neither a detection nor a false unit, and it is not counted in the unit totals. The main metrics are reported separately, because false positives matter more than missed small events:
- **Detection power** (P): detected attacks / injected attacks, pooled over seeds.
- **False alarms**: false units per run (`MeanFalseUnits`) and the share of runs with at least one false unit (`FalseAlarmRate`), measured best on background-only datasets.
- Secondary: unit precision, and for the hitting windows the coverage (attack rows found / attack rows) and purity (attack rows / window rows).

A skipped test gives no result, never a negative one. Row-level metrics are left for the trimming stage.

### 2.4 Other folders

| Folder | Purpose |
| --- | --- |
| `input/` | Reference datasets (`history_scram-*.csv`), small hand-made test CSVs, and the generated synthetic datasets with their JSON records |
| `output/` | Saved profiling and trimming results |
| `lib/models/` | TRIM information and trimming models (not part of profiling) |
| `lib/db/` | MySQL data interface |
| `helpers/` | Shell scripts for batch runs of TRIM model/strategy combinations |
| other `bin/trim*.py` | The other TRIM pipeline stages: config, input, filter, model, and output |

### 2.5 Quick start

```bash
# Profile a reference dataset
python3 bin/trim_profile.py -i history_scram-df.csv -t updated -v 1

# List all tests with their info and check dependencies (no data is read)
python3 bin/trim.py -l

# Generate synthetic data from an experiment config
python3 input/data_generate.py -i input/history_scram-0f.csv \
  --config etc/generation_config/generation_exact_two_events.yaml

# Profile synthetic data. Label columns must be excluded from the event definition.
python3 bin/trim_profile.py -i synthetic_exact_two_events.csv -t updated \
  -x truth_label -x attack_type -v 1

# Evaluate the scheduled tests on labeled synthetic data (etc/experiment_config/_template.yaml)
python3 bin/trim_evaluate.py -e _template -v 1
```

---

## 3. Requirements

### 3.1 Deliverables

- [ ] **Robust algorithm architecture**: easy to understand, maintain, and extend.
- [ ] **Modular code with clearly documented, robust APIs.**
- [ ] **A working development version** of the code with **several relevant test examples**.
- [ ] **A short write-up (up to 5 pages) in LaTeX** describing the project.


### 3.2 Framework and API

- Each test is a **standalone module** in the tests directory, with **one uniform API**. Adding, removing, or changing a test must not require changes elsewhere in the code. *(Done)*
- The runner reads the **list and order of tests from the config file or the command line**, finds each module, and runs it. *(Done)*
- The API must let the runner **ask a test for its info**: level, dependencies, and description. *(Done)*
- Each test has its **own config file**, following the model-config pattern. No hard-coded messages in `get_info()`. *(Done)*
- Keep a **reusable test template**. *(Done; revise it once the test system is finalized)*
- **Dependencies are declared in config.** A level-N test may need specific lower-level tests because it uses their results. *(Done: the runner exits if a dependency is missing, unscheduled, scheduled later, or cyclic, or a test is scheduled twice)*
- A **command-line option in `trim.py`** lists all available tests with their info and checks that dependencies are consistent, without running the tests. *(Done: `-l` in `trim.py` and `trim_profile.py`)*
- The API supports **multiple tests per level, multiple levels, and a way to signal iterations**. *(Hooks exist)*
- **Document all APIs properly.** *(Ongoing)*
- **Column exclusion must be easy** (`-x`), because distributed detection depends on it. *(Done)*
- **Keep the code stable.** Apply upstream TRIM fixes, normalize quotes (single → double), and review changes with `git diff`. *(Quote fixes applied but not committed; stability check done 2026-12-01, see Update 17)*

### 3.3 Detection design

- **Layered detection is the core idea.** Higher levels corroborate lower-level results. Add more levels where useful. Plain K-means is not the point; the value comes from adding structure and logic to detection.
- An outlier score does not need to measure **severity** in the first pass. Identify candidate flood clusters first, then rank them with a separate severity test.
- **False positives matter more than missing small events.** "Flooding" means something significant. Provide a **sensitivity parameter** so the trade-off can be tuned for other applications. Don't over-optimize at this stage.
- Level N+1 tests should separate causes that a single score mixes together. For example, FloodScore = Occurrences / StdDev(timestamp) cannot tell repetition apart from time concentration.
- Research directions:
  1. More creative level 1 tests.
  2. A **recursive** test structure, e.g. detecting multiple clusters instead of only the largest one.
  3. More level 2 tests that use richer level 1 results.
  4. Eventually, another level of tests.
  5. Later: reduce false negatives by adding a layer that **correlates small detected events** that have a lot in common, even when they are not grouped by timestamp.
- **DDoS detection** should be an extension of exact-flood detection. Run the procedure while ignoring one or two columns, or add columns while previously found clusters persist, and **observe the invariants**. Master exact-flood detection first.

### 3.4 Parameter iteration and evaluation

- The intended loop: test A (L1) → result → test B (L2) with parameters based on that result → re-run A with new parameters → … until **convergence**, meaning the results stop changing significantly.
- Build **automatic parameter tuning** into the main workflow. Select a configuration for each dataset using a predefined validation metric.
- Make the limits configurable: `N_max` (max iterations) and `E_min` (min error / improvement). Stop when either one is reached. **Always keep the best configuration found.**
- **Run from the top level.** A higher-level test triggers tuning of its dependencies in the right order. **Reuse saved tuning results** when the dataset and the relevant config have not changed.
- Iterate over each important parameter within a test.
- Build the **iteration structure first**. Do not try to find one parameter set that suits every dataset.
- **Use only synthetic anomalies first.** Evaluate tests with **detection power (P)**: inject anomalies at different noise levels and check that detection power follows the expected pattern.
- Open question: how to measure error on real logs, which have no labels. F1 only works on labeled synthetic data.

---

## 4. What Was Done

### A. Analysis and early experiments
- **Update 1:** Analysed the original profiling code and found two problems: (1) the KMeans outlier score does not reflect severity; (2) none of the existing metrics can detect distributed floods.
- **Update 2:** Labeled the reference datasets (0 ordinary / 1 mild / 2 severe / 3 distributed flood). Compared level-2 designs with precision, recall, FPR, and FNR:
  - E1: the original `flood_score`.
  - E2: the intersection of L1 results.
  - E3: a candidate score computed after trimming by `time_dist`.
  - E3.1: the same candidate score computed without L1 trimming.

  Finding: using L1 tests as hard filters drops true flood rows. E1 / E3.1 performed best.
- **Update 3:** Proposed the layered framework: standard test I/O, a shared result API, layered execution, and the roles of each level (L1 extract features, L2 corroborate, L3 dataset-specific tuning and severity).

### B. Profiling framework refactor
- **Update 4:** Split the single-file profiling code into an entry point (`trim_profile.py`), a runner (`profile_runner.py`), a result layer (`profile_report.py`), and the tests. Documented the refactor in `PROFILE_REFACTOR_LOG.md` and `report1_profile_structure_update.md`.
- **Update 5:** Standardized test results (`test_result`: score, details, evidence files, recommendations) and the stage-level profile report, with helpers that let higher-level tests read lower-level results.
- **Update 6:** Made tests standalone modules under `lib/tests/<test>/` with a uniform API (`get_info()`, `run(...)`). The runner loads tests dynamically and checks them.
- **Update 7:** Added layered execution configured by `profile_levels`: L1 runs `event_uniqueness`, `time_dist`, and `row_dup`; L2 runs `flood_score`.

### C. Test configuration and template
- **Update 8:** Gave each test its own config (`etc/t_config.yaml` and `t_config.py`). Moved metadata and test parameters out of the main YAML and added per-test validation.
- **Update 9:** Added runtime parameter overrides (`parameter_overrides` in the context) so iteration can pass parameters in.
- **Update 10:** Added a reusable test template (`lib/tests/_template/`) with a README.

### D. Synthetic data generation
- **Update 11:** Wrote the first labeled synthetic-data generator with three modes: normal background, exact flooding, and distributed flooding with shared fields.
- **Update 12:** Split the generator into modules: `lib/generators/<type>/`, `bin/generation_runner.py`, YAML experiment configs, event groups, and JSON generation records.
- **Update 13:** Revised the generator, added unit tests (`tests/test_generation.py`), and generated three datasets: normal, exact (1 event), and exact (2 events).

### E. Parameter iteration
- **Update 14:** Added `bin/profile_iteration.py` and the `-iter` entry point. It currently makes a single pass; the loop, evaluation, and stopping rules are not implemented.

### F. Code maintenance
- **Update 15:** Applied the upstream TRIM quote fixes (single → double quotes in f-strings) and small template improvements. *(Not committed yet)*
- **Update 17:** Stability check (2026-12-01): all modules compile; the 14 generation unit tests pass; `event_uniqueness`, `time_dist`, `row_dup`, `flood_score`, `1_event_uniqueness`, and `1_time_dist` give unchanged results on the 5 reference and 3 synthetic datasets; all tests skip cleanly on the small test CSVs, without a timestamp, and with equal timestamps; invalid parameters are rejected. Fixed `trim_profile.py` failing on its own with `KeyError: 'frac_totrim'` (it now sets defaults for the trim-only options). No f-string relies on Python 3.12 quote nesting.

### G. Level 1 tests and dependency checks
- **Update 16:** Finished the `1_*` level 1 set. Moved time binning and outlier-window merging from `1_time_dist` into `trim_lib` (`make_time_bins`, `outlier_time_windows`) and verified identical results. Unified `1_time_dist` naming with `1_event_uniqueness`. Implemented `1_inter_arrival` (per-event rate 1 / median gap) and `1_event_composition` (repeated rows per time bin); both reuse `clustering_outlier_score` and the result layout of the finished tests, and only flag a minority cluster with the higher value. On the synthetic data both find exactly the injected attacks; on `history_scram-df` `1_event_composition` does not flag the busy bins that `time_dist` flags, consistent with a distributed (non-repetitive) flood. Both tests were added to `profile_levels` level `l1`. Added dependency enforcement to the runner and the `-l` option.
- **Update 18:** Unified the outputs of the four `1_*` tests in preparation for level 2. `1_event_uniqueness` and `1_time_dist` now flag only a minority cluster with the higher value, like `1_inter_arrival` and `1_event_composition`. Event units of `1_event_uniqueness` and `1_inter_arrival` carry `occurrences`. `1_time_dist` windows carry `top_event` and `top_event_count`, like `1_event_composition`. `time_dist_df` is now one row per time bin (`BinStart`, `Rows`) instead of the raw timestamp column, and its CSV changes accordingly. `1_time_dist` and `1_event_composition` add a `suspicious_window_df` table, matching `suspicious_event_df`. Following the template, "no outlier cluster" (all values equal) is now `completed` with `anomaly_score` 0 and the usual tables and plots, while skipped results (no timestamp, equal timestamps, too few bins or events) no longer record `anomaly_score`. On the 3 synthetic datasets and `history_scram-df` the suspicious units are unchanged; edge cases (uniform values, a low-valued minority cluster, each skip branch) behave as described.
- **Update 19:** Two fixes in the `1_*` tests. (1) `1_event_uniqueness` and `1_inter_arrival` grouped events with the pandas default `dropna=True`, so rows with an empty event field were silently left out, while the time tests kept them. Both now use `dropna=False`, so an empty field is part of the event pattern in all four tests. Level 2 must treat two empty values as equal when it matches `values` to rows. (2) `1_time_dist` and `1_event_composition` selected window rows with `timestamp < end`, but `np.histogram` puts the last bin edge into the last bin, so a window ending there lost the rows on that edge (common with short data, where the bin width shrinks to 1). Both tests now use the new `tlib.rows_in_window()`, which keeps that edge. The four datasets give identical results; constructed cases confirm the fixes (an attack event with an empty field is now flagged by both event tests; a last-bin window keeps 900 of 900 rows instead of 600).
- **Update 20:** Added the level 2 test `2_flood_candidates`, created from `_template`. It reads which level 1 test supplies each kind of evidence (`count`, `rate`, `volume`, `repetition`) from its YAML and checks that each is a declared dependency. Events flagged by the count and rate tests are linked to volume and repetition windows when their enrichment (share in the window / share in all rows) is at least `link_min_enrichment` (2.0). The reported combinations are configured as `flood_types`; the defaults are `event_flood` (count + rate), `window_flood` (volume + repetition), `dominant_flood` (count + volume), and `burst_flood` (rate + volume). Editing `flood_types` is the sensitivity setting. Candidates reuse the level 1 unit types (`event`, `time_window`) with added fields, and an attack seen as both an event and a window candidate is reported twice with cross-references. Skipped level 1 tests count as no evidence. `profile_levels` now runs the four `1_*` tests at `l1` and `2_flood_candidates` at `l2`; `event_uniqueness`, `time_dist`, `row_dup`, and `flood_score` stay in `lib/tests` but are not scheduled. Results: `synthetic_exact_one_event` gives a `burst_flood` event and a `window_flood` window; `synthetic_exact_two_events` gives both attack events with `event_flood`, `dominant_flood`, and `burst_flood` plus their two `window_flood` windows; `synthetic_normal` and `history_scram-df` give no candidates (the `t68.rgt` background burst has only rate + repetition evidence, and the distributed flood in `history_scram-df` has busy windows without repetition). Custom combinations, different time bins in the two window tests, missing timestamps, an event with an empty field, and invalid configurations were checked.

### H. Evaluation
- **Update 21:** Added a separate evaluation entry point, `bin/trim_evaluate.py`, with `bin/evaluation_runner.py` and `etc/experiment_config/_template.yaml`. No existing file was changed. An experiment lists the reference data, the seeds, the window hit threshold (`hit_min_coverage`), and the datasets to generate (an existing generation config or one written inline). Each run reuses the existing code: `data_generate.py` generates the data, `trim_input.read_input_dataset()` reads it, `profile_runner.run_profile_tests()` runs the scheduled tests (through `profile_iteration.run_iteration()` with `-iter`, ready for the iteration loop), and the label columns are excluded as with `-x`. Each test is scored by unit type, so new tests are scored without changes: an event unit hits an attack by its values, and a window unit hits an attack when it holds at least `hit_min_coverage` of the attack's rows; a window below the threshold is ignored, so a window that only touches an attack counts neither as a detection nor as a false alarm. Metrics: detection power, false alarms (false units per run and false alarm rate), unit precision, and window coverage and purity. Outputs per experiment: the configurations used, per-run data and test outputs, and `runs.csv`, `attacks.csv`, `units.csv`, `summary.csv`. 13 unit tests cover matching (including the coverage threshold), scoring, summaries, config validation, and a small end-to-end run with and without `-iter`. First results (seeds 1–2 or 1–3): with 10,000 background rows, a 500-row exact attack and the two-event dataset are detected by `2_flood_candidates` in every run with no false units; on background-only data `1_inter_arrival` reports false units in every run (mostly `t68.rgt`) and `2_flood_candidates` none; a 300-row distributed attack is not detected at level 2, as expected.

---
- **Update 22:** First experiments. Added `replace` to the `normal` generator (default `true`, so existing configs are unchanged): with replacement, copied rows keep their timestamp, so copies of one event have zero gaps; in a trial with 38,500 background rows 6 of 7 `1_inter_arrival` false units came from such copies. Both experiments use half of `history_scram-0f` (38,500 rows) without replacement, 20 seeds, and `hit_min_coverage` 0.5; the same seed gives the same background in both. For scale, the instructor's `mf` flood is one event at about 696 rows per hour for 12 hours. `e0_background`: false alarm rate `1_event_uniqueness` 0, `1_inter_arrival` 1.0 (`t68.rgt` in 19 of 20 runs), `1_time_dist` 0.45, `1_event_composition` 0.80, `2_flood_candidates` 0.40; every level 2 false unit is the natural `t68.rgt` burst of 2024-08-13 06:00 (all 296 rows of that hour in the reference are two `t68.rgt` events). `e1_exact_flood` (rate 25, 50, 100, 200, 700 rows per hour x 1 or 12 hours): detection power of `2_flood_candidates` is 0, 0, 0.20, 0.65, 1.0 for 1 hour and 0, 0.15, 1.0, 1.0, 1.0 for 12 hours; `1_event_uniqueness` only detects the largest flood (8,400 rows). Detected windows cover 0.85–0.98 of the attack rows with purity 0.94–1.0; only 2 of 2,005 units were below the coverage threshold. The false alarm rate depends on the flood: a 700-per-hour flood becomes the only high cluster and hides the natural bursts (level 2 false alarm rate 0), while a 50–200-per-hour flood lowers the split so that natural busy hours are flagged too (up to 1.0). Some missed floods had `rate` and `repetition` evidence but no `volume` window, a combination that no default flood type includes. Outputs are large (about 820 MB for 200 runs), mostly the per-run CSV files. Decisions: the natural `t68.rgt` burst in the reference counts as a false alarm; `rate` + `repetition` is not added as a flood type; output size is left as is for now.

## 5. Current State and Known Issues

**In progress:**
- `profile_levels` runs the four `1_*` tests at `l1` and `2_flood_candidates` at `l2`. Next: the severity test (`2_flood_severity`), which also groups an attack's event and window candidates.
- `bin/trim_evaluate.py` scores the scheduled tests on labeled synthetic data. Experiments `e0_background` and `e1_exact_flood` are done (Update 22). Distributed floods are not considered yet.

## 6. Maintaining This Document

- Add new requirements to Section 3, and tick them or mark them *(Done)* when finished. Do not delete them.
- When a piece of work is finished, add it to Section 4 under the right category with the next update number.
- When new code files are added or files are modified, upddate them to Section 2.
