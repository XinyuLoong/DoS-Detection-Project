# DoS Detection Project

This project finds floods (DoS-like bursts of events) in stored logs of timestamped events. For the **profiling** part of TRIM, a framework that scores the information content of log rows and trims the low-information ones.

Note: This README is a guide for new users of the profiling code. For the project history,
requirements, and current status, see [project-track.md](project-track.md).

## Setup

The code is developed with Python 3.12. Install the packages:

```bash
python3 -m pip install pandas numpy scikit-learn matplotlib seaborn pyyaml
```

The trimming models also need `scipy` and `psutil`, and the MySQL interface needs `pymysql`. Run all commands in this guide from the project directory.

To check the installation, list the profiling tests with the following command. The last line should be `Dependency check: OK`:

```bash
python3 bin/trim_profile.py -l
```

## Intro to profiling

**Event.** An event is the combination of all columns except the timestamp and any columns you exclude. Two rows with the same values in these columns are the same event.

**Tests and levels.** Profiling runs a list of tests, level by level. Currently, it's structure is like:
- **Level 1** tests each look for one dimension of evidence in the data.
- **Level 2** tests combine the level 1 results. One kind of evidence can have a harmless cause, such as a busy hour, so `2_flood_candidates` reports a flood only when certain kinds occur together.
- **Higher Levels in the future**

The current structure:
```text
input CSV ──> level 1 tests                                level 2 test
              event_uniqueness    count       ──┐
              inter_arrival       rate        ──┼──>  flood_candidates ──> output/
              time_dist           volume      ──┤
              event_composition   repetition  ──┘
```

| Evidence | Test | Question |
| --- | --- | --- |
| `count` | event_uniqueness | Which events occur unusually often? |
| `rate` | inter_arrival | Which events repeat unusually fast? |
| `volume` | time_dist | Which time windows are unusually busy? |
| `repetition` | event_composition | Which time windows are full of repeated events? |

## Project code brief

| Path | Content |
| --- | --- |
| `bin/` | Programs to run, and the code that runs the tests |
| `etc/trim_config.yaml` | Main configuration, including which tests run |
| `etc/generation_config/` | Configurations for generating synthetic data |
| `etc/experiment_config/` | Configurations for experiments |
| `lib/tests/<test>/` | One folder per profiling test |
| `lib/generators/<type>/` | One folder per synthetic data generator |
| `lib/models/`, `lib/db/` | TRIM trimming models and MySQL interface |
| `input/` | Input datasets, including generated ones |
| `output/` | Results, one folder per run |
| `tests/` | Unit tests for data generation and experiments |

## Running the whole TRIM pipeline

`bin/trim.py` runs the full pipeline: read the data, filter it, profile it, trim it with a model, and write the result. This example removes 1,000 rows and profiles the data before and after:

```bash
python3 bin/trim.py -i history_scram-0f.csv -t updated -m event_statistical -n 1000 -o trimmed.csv -p
```

| Option | Meaning |
| --- | --- |
| `-i` | Input: a CSV file in `input/`, or `db` for the MySQL table |
| `-t` | Timestamp column |
| `-x` | Column to exclude from the event; repeat the option for several columns |
| `-f` | Filter to apply first. `map_toint` ("map to int") replaces each value in the event columns with an integer ID |
| `-p` | Profile the data before and after trimming |
| `-m` | Model: `event_age`, `event_statistical`, `event_time_resolution`, `class_statistical`, or `ideal_perception`. Without it, nothing is trimmed |
| `-s` | Trimming strategy: `event`, `block`, or `total` (default) |
| `-n`, `-c` | Number or fraction of rows to trim. If both are given, the larger amount is used |
| `-r` | Trim the rows with high information instead |
| `-d` | Delete duplicates first: `1` for rows, `2` for events |
| `-e` | Save the information evolution and the trimming history |
| `-o` | Output: a CSV file, or `db` (see the warning below) |
| `-l` | List the profiling tests, check their dependencies, and exit |
| `-v` | Amount of printed output, from `0` (default) to `3` |

> **Warning:** `-o db` deletes rows from the database table, by default without a
> backup. Check `lib/db/mysql/etc/db_config.yaml` first.

Each model has its own settings in `lib/models/<model>/etc/m_config.yaml`. The rest of this guide will focus on the profiling code.

## 1. Run profiling

`bin/trim_profile.py` runs profiling on one dataset, without trimming:

```bash
python3 bin/trim_profile.py -i history_scram-mf.csv -t updated -v 1
```

### Command-line options

| Option | Meaning |
| --- | --- |
| `-i` | Input: a CSV file in `input/` (give only the file name), an absolute path, or `db` for the MySQL table |
| `-t` | Timestamp column |
| `-x` | Column to exclude from the event; repeat the option for several columns |
| `-f` | Filter to apply first. For example, `map_toint` ("map to int") replaces each value in the event columns with an integer ID |
| `-v` | Amount of printed output: `0` almost none (default), `1` summary, `2` also opens each plot in a window, `3` everything |
| `-l` | List all tests, check their dependencies, and exit. No data is read |
| `-iter` | Run through the iteration wrapper. Parameter tuning is not implemented yet, so the result is the same as a normal run |
| `-o` | Accepted but not used. Results always go to `output/` |

**Always give `-t` if the data has timestamps.** Without it, the three tests that need
times are skipped, and the timestamp column is treated as part of the event, so
repeated events are no longer recognized.

**Use `-v 1` while you are learning.** With the default `-v 0`, nothing tells you that
a test was skipped. Skip messages and anomaly scores are printed but not saved to a
text file; the scores also appear in the plot titles.

**Use `-x` to change what counts as the same event.** For example, `-x source` treats
events from different sources as the same event if everything else is equal.

### Input requirements

- A CSV file with a header. Column names may contain only letters, digits, and `_`.
- Timestamps are integers in epoch seconds.
- No column is named `i_Dx`. TRIM adds a row index with this name.

### Read the results

Each run writes to its own folder, `output/<input name>__<yy-mm-dd-HH-MM>_total/`. Two
runs on the same input within the same minute share a folder, and the second replaces
the files of the first.

Each test writes a table named `profile_<test>_<stage>.csv`. Level 1 tests also write a plot with the same name (`.png`). `<stage>` means the data before or after trimming. A skipped test writes no files.

For example, the command at the start of this section, which profiles `history_scram-mf.csv`, creates:

```text
output/history_scram-mf__<yy-mm-dd-HH-MM>_total/
    profile_1_event_uniqueness_initial.csv, .png
    profile_1_inter_arrival_initial.csv, .png
    profile_1_time_dist_initial.csv, .png
    profile_1_event_composition_initial.csv, .png
    profile_2_flood_candidates_initial.csv
```

#### The final result

`profile_2_flood_candidates_initial.csv` is the table of the level 2 test `2_flood_candidates`. It has one row per flood candidate. If it has only a header, no flood was found.

In the `history_scram-mf.csv` example, it has two rows (some columns are left out here):

| UnitType | FloodTypes | Evidence | Rows | Start | End | source | field |
| --- | --- | --- | --- | --- | --- | --- | --- |
| event | event_flood;dominant_flood;burst_flood | count;rate;volume;repetition | 8657 | 1724536800 | 1724580000 | lvm0.sgzn.isa.kja | userlogin |
| time_window | window_flood | volume;repetition | 8270 | 1724536800 | 1724580000 | | |

Both rows describe the same flood. The `event` row says **what** floods: one login
event that occurs 8,657 times. The `time_window` row says **when**: 12 hours, with
8,270 rows of any event in that window.

The columns mean:

| Column | Meaning |
| --- | --- |
| `UnitType` | `event` or `time_window` |
| `FloodTypes` | Flood types that match, as defined in the test's configuration |
| `Evidence`, `EvidenceCount` | Kinds of evidence found, and how many |
| `Rows` | Rows of the event in the whole dataset, or all rows in the window |
| `Start`, `End` | Time range in epoch seconds |
| `MaxEnrichment` | How much more common the event is in its window than in the whole dataset |
| Event columns | The flooding event. Empty for a `time_window` row |

#### The level 1 results

To see why something was or was not reported, look at the level 1 plots and tables:

| File | Table content |
| --- | --- |
| `profile_1_event_uniqueness_initial` | How many events (`Events`) occur how many times (`Occurrences`). It does not name the events |
| `profile_1_inter_arrival_initial` | Each event with its median gap in seconds and its repeat rate, fastest first |
| `profile_1_time_dist_initial` | Rows per time bin |
| `profile_1_event_composition_initial` | Rows, distinct events, and repeated rows per time bin |

## 2. Configure profiling

The command line sets the input data and its columns ([Section 1](#1-run-profiling)). Everything else is set in YAML files:

| What we want to change | File to edit | Key |
| --- | --- | --- |
| Which tests run, and in what order | `etc/trim_config.yaml` | `profile.profile_levels` |
| The thresholds and parameters of a test | `lib/tests/<test>/etc/t_config.yaml` | `params` |
| Which kinds of evidence together count as a flood | `lib/tests/2_flood_candidates/etc/t_config.yaml` | `params.flood_types` |

These files apply to every run, including experiments. There is no separate configuration file for a single run, and a normal run does not save the settings it used.

### Choose the tests

`etc/trim_config.yaml` lists the tests of each level. They run from top to bottom:

```yaml
profile:
  profile_levels:
    - level: "l1"
      tests:
        - "1_event_uniqueness"
        - "1_inter_arrival"
        - "1_time_dist"
        - "1_event_composition"
    - level: "l2"
      tests:
        - "2_flood_candidates"
```

Each name is a folder in `lib/tests/`. Add a name to run a test, or remove it to leave the test out. A test must come after all tests that it depends on. `2_flood_candidates` depends on all four level 1 tests, so you cannot remove one of them while `2_flood_candidates` is in the list.

After a change, check the list with the floowing command. The last line should be `Dependency check: OK`:

```bash
python3 bin/trim_profile.py -l
```

### Set the test parameters

| Test | Parameter | Default | Meaning |
| --- | --- | --- | --- |
| `1_event_uniqueness` | `eu_anom_cutoff_score` | 20.0 | Score threshold |
| `1_inter_arrival` | `ia_anom_cutoff_score` | 7.0 | Score threshold |
| | `ia_min_occurrences` | 10 | Events with fewer rows are not analyzed |
| | `ia_gap_floor` | 1 | Gaps shorter than this many seconds count as this long |
| `1_time_dist` | `td_anom_cutoff_score` | 7.0 | Score threshold |
| | `time_bin` | 3600 | Length of a time bin in seconds |
| `1_event_composition` | `ec_anom_cutoff_score` | 7.0 | Score threshold |
| | `time_bin` | 3600 | Length of a time bin in seconds |
| `2_flood_candidates` | `link_min_enrichment` | 2.0 | An event is linked to a time window only if it is at least this many times more common there than in the whole dataset |
| | `flood_types` | 4 types | See [below](#choose-what-counts-as-a-flood) |
| | `evidence_tests` | The 4 level 1 tests | Which test supplies each kind of evidence |

- **Score threshold:** each level 1 test splits its values into two groups and scores how far the smaller group is from the rest. It reports the smaller group only if the score is above the threshold. A lower threshold reports more, including more false alarms.
- **Time bins:** give `1_time_dist` and `1_event_composition` the same `time_bin`. If they differ, `2_flood_candidates` reports no `time_window` rows. For data that covers less than about 10 bins, the tests shorten the bins automatically.

### Choose what counts as a flood

Each flood type in `2_flood_candidates` is a name with a list of evidence. A candidate is
reported when it has **all** the evidence of **at least one** type:

```yaml
  flood_types:
    event_flood: [count, rate]
    window_flood: [volume, repetition]
    dominant_flood: [count, volume]
    burst_flood: [rate, volume]
```

You can change, add, or remove types. Types with more kinds of evidence are stricter. A type that contains `count` or `rate` reports events; a type with only `volume` or `repetition` reports time windows.

### Example: a stricter run with shorter time bins

Suppose you want to use 30-minute bins and report only events with all four kinds of
evidence.

1. In `lib/tests/1_time_dist/etc/t_config.yaml` **and**
   `lib/tests/1_event_composition/etc/t_config.yaml`, set:

   ```yaml
     time_bin: 1800
   ```

2. In `lib/tests/2_flood_candidates/etc/t_config.yaml`, replace the four flood types with
   one:

   ```yaml
     flood_types:
       strict: [count, rate, volume, repetition]
   ```

3. Run profiling as usual:

   ```bash
   python3 bin/trim_profile.py -i history_scram-mf.csv -t updated -v 1
   ```

`profile_2_flood_candidates_initial.csv` now has one row instead of two: the same login event, with the flood type `strict`. The `time_window` row is gone because no type asks for time windows alone. Set the files back afterwards, because they apply to all later runs.

More about each test: [1_inter_arrival](lib/tests/1_inter_arrival/README.md),
[1_event_composition](lib/tests/1_event_composition/README.md), and
[2_flood_candidates](lib/tests/2_flood_candidates/README.md).

## 3. Add or change a test

Each test is a folder in `lib/tests/` with three files:

| File | Content |
| --- | --- |
| `etc/t_config.yaml` | The test's name, level, description, dependencies, and parameters |
| `t_config.py` | Reads the YAML file and checks the parameters |
| `t_test.py` | The test itself: `get_info()` returns the metadata, `run()` does the analysis |

To add a test, copy the template, edit these three files, and add the test to the list of tests to run. The steps below build a small example: `1_top_event_share`.

### Step 1: Copy the template

```bash
cp -r lib/tests/_template lib/tests/1_top_event_share
```

The folder name is the test name. It's **not** necessary to start with `1_` or `2_`.

### Step 2: Edit the copied files

Comments in the template show what to do with each block of code:

| Comment | What to do |
| --- | --- |
| `TODO` | Edit this block |
| `OPTIONAL` | Use the example in this block if you need it, otherwise delete it |
| `COMMON` | Leave this block as it is |

**`etc/t_config.yaml`:** replace the content with your test's metadata and parameters.

```yaml
info:
  name: "1_top_event_share"      # must be the same as the folder name
  level: "l1"
  description: "Find events that make up a large share of all rows."
  dependencies: []               # tests whose results this test uses
  supports_iteration: false      # not used yet

params:
  # minimum share of all rows for an event to be reported (> 0 and <= 1)
  min_share: 0.05
```

**`t_config.py`:** replace the block `TODO: Parameter validation` with a check for each parameter.

```python
   value = params.get("min_share")
   if not (type(value) in (int, float) and 0 < value <= 1):
      print((f"Configuration '{default_config_file}': params.min_share "
             "must be a number > 0 and <= 1."), file=sys.stderr)
      sys.exit(1)
```

**`t_test.py`:** in `run()`, replace everything between the blocks `COMMON: Setup` and `COMMON: Return`. This removes the line `raise NotImplementedError(...)`, which stops an unfinished test.

```python
   event_column_list = profile_context["event_column_list"]

   # count each event; dropna=False keeps events with empty fields
   share_df = (df.groupby(event_column_list, dropna=False).size()
               .reset_index(name="Occurrences")
               .sort_values("Occurrences", ascending=False))
   share_df["Share"] = share_df["Occurrences"] / len(df)

   # save summary numbers and tables for other tests
   preport.add_metric(test_result, "max_share", float(share_df["Share"].max()))
   preport.add_table(test_result, "share_df", share_df)

   # report each event above the threshold
   for _, row in share_df[share_df["Share"] >= params["min_share"]].iterrows():
      preport.add_suspicious_unit(
         test_result,
         "event",
         suspicion_measure={"metric": "share", "value": float(row["Share"])},
         values={col: row[col] for col in event_column_list},
         occurrences=int(row["Occurrences"])
      )

   # write the result table to the output folder
   csv_path = os.path.join(profile_context["run_output_abs_path"],
                           f"profile_{test_name}_{stage}.csv")
   tlib.r_df_to_csv(share_df, csv_path)
   preport.add_artifact(test_result, "csv", test_name, csv_path)
```

When you write your own `run()`:

- **Report findings as suspicious units.** Use type `event` with `values`, or type `time_window` with `start`, `end`, and `index_list` (the row indexes in the window). Level 2 tests and experiments understand only these two types.
- **Do not change `df`.** All tests share it. Make a copy first if you need to edit it.
- **Keep numbers that you may want to tune in `params`,** not in the code.
- **If the data does not fit the test,** for example because it has no timestamps, set `test_result["status"] = "skipped"`, add a warning with `preport.add_warning()`, and return `test_result`. If the test runs but finds nothing, keep the status `completed`.

### Step 3: Edit the other files

| File | Change | When |
| --- | --- | --- |
| `etc/trim_config.yaml` | Add the test name to `profile_levels`, after the tests it depends on | Always |
| `README.md` in the new folder | Describe your test. The copied file describes the template | Always |
| `lib/tests/2_flood_candidates/etc/t_config.yaml` | Or other higher-level tests in the future. Use the new test as evidence (see below) | If it should affect the flood candidates |

For the example, add one line to `etc/trim_config.yaml`:

```yaml
    - level: "l1"
      tests:
        - "1_event_uniqueness"
        - "1_inter_arrival"
        - "1_time_dist"
        - "1_event_composition"
        - "1_top_event_share"
```

**Use the test as evidence.** A new level 1 test does not affect the flood candidates until `2_flood_candidates` uses it. That test knows exactly four kinds of evidence, so a new test can take the place of an existing one. For example, to get the `count` evidence from the new test, change two keys in `lib/tests/2_flood_candidates/etc/t_config.yaml`:

- in `info.dependencies`, add `"1_top_event_share"`
- in `params.evidence_tests`, set `count: "1_top_event_share"`

A test for `count` or `rate` must report `event` units. A test for `volume` or `repetition` must report `time_window` units and save the features `time_bin` and `bin_edges`, as `1_time_dist` does. A fifth kind of evidence needs changes in the code of `2_flood_candidates`.

### Step 4: Check the test

First check the configuration. The new test should be in the list, and the last line should be `Dependency check: OK`:

```bash
python3 bin/trim_profile.py -l
```

Then run it on real data and look at its file in the output folder:

```bash
python3 bin/trim_profile.py -i history_scram-mf.csv -t updated -v 1
```

To measure how well a test detects floods, use synthetic data and experiments (Sections 4 and 5).

### Use the results of other tests

A level 2 test reads the results of earlier tests from `profile_report`. List these tests in `info.dependencies`, and check that each result is complete before you use it:

```python
   previous = preport.get_test_result(profile_report, "1_top_event_share")
   if previous is None or previous["status"] != "completed":
      test_result["status"] = "skipped"
      preport.add_warning(test_result, "1_top_event_share has no result.")
      return test_result

   max_share = previous["metrics"]["max_share"]
   events = previous["suspicious_units"]
```

### Change or remove a test

| Goal | What to do |
| --- | --- |
| Change a parameter value | Edit `params` in `etc/t_config.yaml` |
| Add a parameter | Add it to `etc/t_config.yaml`, check it in `t_config.py`, and read it from `params` in `t_test.py` |
| Change the analysis | Edit `run()` in `t_test.py`. If you rename a metric, feature, table, or field, also change the tests that read it |
| Rename a test | Change the folder name, `info.name`, and every place that uses the name: `etc/trim_config.yaml` and the `dependencies` and `evidence_tests` of other tests |
| Remove a test | Remove it from `etc/trim_config.yaml`, then run `-l` to check that no other test depends on it |

The [template guide](lib/tests/_template/README.md) lists all inputs of `run()` and all functions for saving results.

## 4. Generate data

Real logs do not say which rows belong to a flood, so they cannot show how well the tests work. `input/data_generate.py` builds datasets where this is known. It takes a real dataset as a reference, samples background rows from it, and adds attacks made from events in the same dataset. Every row in the result is labeled as background or attack.

### Generate a dataset

```bash
python3 input/data_generate.py -i input/history_scram-0f.csv --config etc/generation_config/generation_exact_two_events.yaml
```

| Option | Meaning |
| --- | --- |
| `-i` | Reference CSV file (required). Give the path, including `input/`. This is different from `trim_profile.py`, which needs only the file name |
| `--config` | Configuration of the dataset. Default: `etc/generation_config/_template.yaml` |
| `-o` | Output CSV file. Default: `input/synthetic_<name>.csv`, where `<name>` is the name of the configuration file without `generation_` |

The command writes two files to `input/`, and replaces them if they already exist:

| File | Content |
| --- | --- |
| `synthetic_exact_two_events.csv` | The dataset, sorted by time |
| `synthetic_exact_two_events.json` | The record of what was generated: all parameters, the attacked events, the start and end of each attack, and warnings |

The dataset has three label columns in addition to the reference columns:

| Column | Background row | Attack row |
| --- | --- | --- |
| `truth_label` | `0` | `1` |
| `attack_type` | `normal` | Type of the attack, such as `exact` |
| `attack_id` | empty | `id` of the attack in the configuration |

**Exclude the label columns when you profile a generated dataset.** Otherwise they become part of the event, and the tests can see the answer:

```bash
python3 bin/trim_profile.py -i synthetic_exact_two_events.csv -t updated -x truth_label -x attack_type -x attack_id -v 1
```

### Configure a dataset

Each file in `etc/generation_config/` describes one kind of dataset:

| File | Dataset |
| --- | --- |
| `_template.yaml` | Background and three attacks on two events. Copy this file to start a new configuration |
| `generation_normal.yaml` | Background only |
| `generation_exact_one_event.yaml` | Background and one attack |
| `generation_exact_two_events.yaml` | Background and two attacks on different events |

To design your own dataset, copy the template and edit the copy. No code changes are needed:

```bash
cp etc/generation_config/_template.yaml etc/generation_config/generation_my_data.yaml
```

For example, this configuration creates one attack of each type:

```yaml
seed: 42                         # same seed and same input give the same dataset
timestamp_column: updated
event_columns: [scope, source, field, value, signature]

background:
  type: normal
  params:
    n_rows: 10000

attacks:                         # use "attacks: []" for background only
  - id: attack_1                 # unique name, written to the attack_id column
    type: exact
    event_group: target_a        # attacks of one type with the same group use the same events
    params:
      n_rows: 500
      duration: 60               # seconds
      attack_start: null         # null = random start; or a time in epoch seconds

  - id: attack_2
    type: distributed
    event_group: target_b
    params:
      n_rows: 100
      shared_fields: 3
      duration: 60
```

The `type` is the name of a generator, and `params` holds its parameters. A parameter that you leave out gets its default value:

| Type | What it creates | Parameters (default) |
| --- | --- | --- |
| `normal` | Background: random rows from the reference, with their original times | `n_rows` (10000), `replace` (true) |
| `exact` | Attack: one event, repeated | `n_rows` (500), `duration` (600), `attack_start` (null) |
| `distributed` | Attack: many different events that share some field values, each used once | `n_rows` (100), `shared_fields` (3), `duration` (600), `attack_start` (null) |

Before you choose the values:

- **`event_group` decides which events are attacked.** Two attacks of the same type with the same group use the same events. Different groups of the same type never share an event. `distributed` attacks in the same group need the same `n_rows` and `shared_fields`.
- **`replace: true` can copy a background row several times.** The copies have the same time, so they can look like very fast repeats. Use `replace: false` to avoid this; `n_rows` must then not be larger than the number of reference rows.
- **`distributed` needs enough matching events.** If the reference does not have `n_rows` different events with `shared_fields` equal values, the program stops with an error. Reduce one of the two.
- **The background is only as clean as the reference.** If the reference already contains a flood, its rows are labeled as background.

### Add a generator

Add a generator only if you need a new kind of attack or background. Each generator is a folder in `lib/generators/` with two files:

| File | Content |
| --- | --- |
| `g_config.py` | The generator's name, role, description, and default parameters, and the parameter checks |
| `g_generate.py` | The generator itself: `get_info()` returns the metadata, `select_events()` chooses the events to attack, `run()` creates the rows |

The steps below build a small example: `multi_event`, an attack that repeats a few events instead of one.

#### Step 1: Copy the template

```bash
cp -r lib/generators/_template lib/generators/multi_event
```

The folder name is the type name.

#### Step 2: Edit the copied files

**`g_config.py`:** replace `DEFAULT_CONFIG` with your generator's metadata and default parameters, and check each new parameter in `read_g_config()`. `validate_attack_params()` already checks `n_rows`, `duration`, and `attack_start`.

```python
from lib.generators.common import read_generator_config, require_int, validate_attack_params


DEFAULT_CONFIG = {
    "info": {
        "name": "multi_event",               # must be the same as the folder name
        "role": "attack",                    # or "background"
        "description": "Repeat a few events within a time window.",
        "selection_params": ["n_events"],    # parameters that affect select_events()
    },
    "params": {"n_rows": 500, "n_events": 3, "duration": 600, "attack_start": None},
}


def read_g_config(parameter_overrides=None):
    config = read_generator_config(__file__, DEFAULT_CONFIG, parameter_overrides)
    params = config["params"]
    validate_attack_params(params)
    require_int(params["n_events"], "n_events", 1)
    if params["n_events"] > params["n_rows"]:
        raise ValueError("n_events must not be larger than n_rows")
    return config
```

**`g_generate.py`:** keep `get_info()`, add the import of `attack_timestamps`, and replace the two functions that raise `NotImplementedError`.

```python
from lib.generators.common import attack_timestamps
from .g_config import read_g_config


def get_info():
    return read_g_config()["info"]


def select_events(context, params):
    candidates = context["available_events"]
    if len(candidates) < params["n_events"]:
        raise ValueError(f"Only {len(candidates)} unused events remain for multi_event")
    events = candidates.sample(n=params["n_events"], random_state=context["rng"])
    return {"events": events.reset_index(drop=True), "metadata": {}}


def run(context, params, selected_events):
    events = selected_events["events"]

    # use the events in turn until there are n_rows rows
    positions = [i % len(events) for i in range(params["n_rows"])]
    data = events.iloc[positions].reset_index(drop=True)

    # choose the attack window and a random time in it for each row
    timestamps, metadata, warnings = attack_timestamps(context, params)
    data[context["timestamp_column"]] = timestamps
    return {"data": data, "metadata": metadata, "warnings": warnings}
```

When you write your own generator:

- **Choose events only from `context["available_events"]`.** Events used by other groups of the same type are already removed from it.
- **Return exactly `n_rows` rows,** and use every selected event at least once. The program checks both.
- **Use `context["rng"]` for all random choices.** Otherwise the same seed does not give the same dataset.
- **Do not add the label columns, print, or write files.** The program does this for all generators.
- **For wrong parameters, raise `ValueError` with a clear message.**

#### Step 3: Edit the other files

| File | Change | When |
| --- | --- | --- |
| A file in `etc/generation_config/` | Use the new type in `attacks` (or in `background`) | Always |
| `README.md` in the new folder | Describe your generator. The copied file describes the template | Always |
| `tests/test_generation.py` | Add a unit test for the new type | Recommended |

Generators are found by their folder name, so there is no list to update. For the example, add this attack to `generation_my_data.yaml`:

```yaml
  - id: attack_3
    type: multi_event
    event_group: target_c
    params:
      n_rows: 600
      n_events: 3
      duration: 60
```

#### Step 4: Check the generator

Generate the dataset. The summary should list `multi_event` with 600 rows:

```bash
python3 input/data_generate.py -i input/history_scram-0f.csv --config etc/generation_config/generation_my_data.yaml
```

Then open `input/synthetic_my_data.json` and check the selected events and the attack window. Also try a wrong value, such as `n_events: 0`, which should stop the program with a clear message. Finally, run the unit tests for data generation:

```bash
python3 -m unittest discover -s tests -p 'test_generation.py'
```

### Change or remove a generator

| I want to | What to do |
| --- | --- |
| Change a value for one dataset | Edit `params` in the file in `etc/generation_config/` |
| Change a default value | Edit `DEFAULT_CONFIG` in `g_config.py`. This affects every configuration that leaves the parameter out |
| Add a parameter | Add it to `DEFAULT_CONFIG`, check it in `read_g_config()`, and read it from `params` in `g_generate.py`. If it affects `select_events()`, also add it to `selection_params` |
| Rename or remove a generator | Change the folder name and `info.name`, or delete the folder. Then update every configuration that uses the type, in `etc/generation_config/` and `etc/experiment_config/` |

For more details, see the [generator guide](lib/generators/README.md) and the [template guide](lib/generators/_template/README.md).

## 5. Design and run experiments

One generated dataset shows how the tests work in one case. An experiment repeats this for many datasets and measures the result. For each dataset and each seed, `bin/trim_evaluate.py` generates the data, runs the tests scheduled in `etc/trim_config.yaml`, and compares what they report with the attacks that were added.

### Run an experiment

Start with the template experiment, which has 2 datasets with 3 seeds each and takes less than a minute:

```bash
python3 bin/trim_evaluate.py -e _template -v 1
```

| Option | Meaning |
| --- | --- |
| `-e` | Experiment: the name of a file in `etc/experiment_config/`, with or without `.yaml`, or a path. Without it, the program stops without doing anything |
| `-v` | Amount of printed output. Use `0` (default) or `1`. From `2` on, every plot of every run opens in a window |
| `-iter` | Run through the iteration wrapper. As in Section 1, the result is the same as a normal run |

The existing experiments are:

| File | Question | Size |
| --- | --- | --- |
| `_template.yaml` | Small example. Copy this file to start a new experiment | 2 datasets x 3 seeds |
| `e0_background.yaml` | How often do the tests report a flood when there is none? | 1 dataset x 20 seeds, 80 MB |
| `e1_exact_flood.yaml` | How strong must a flood of one event be to be detected? | 10 datasets x 20 seeds, 820 MB |

The results of `e0_background` and `e1_exact_flood` are described in [project-track.md](project-track.md) (Update 22).

### Read the results

Each experiment writes to its own folder, `output/<experiment>__<yy-mm-dd-HH-MM>_total/`:

| File or folder | Content |
| --- | --- |
| `summary.csv` | One row per dataset and test, over all seeds. Start here |
| `runs.csv` | One row per dataset, seed, and test |
| `attacks.csv` | One row per attack and test in each run: whether the attack was detected, and by what |
| `units.csv` | One row per event or time window that a test reported, and whether it was correct |
| `configs/` | Copies of the experiment file, `trim_config.yaml`, and the configuration of each test |
| `<dataset>/seed_<n>/` | The generated dataset and the normal profiling output of one run |

The main columns of `summary.csv` are:

| Column | Meaning | Good value |
| --- | --- | --- |
| `DetectionPower` | Share of all attacks that the test detected. Empty if the dataset has no attacks | 1 |
| `FalseAlarmRate` | Share of runs with at least one false unit | 0 |
| `MeanFalseUnits` | Average number of false units per run | 0 |
| `MeanUnitPrecision` | Average share of the reported units that were correct. Runs that reported nothing are left out | 1 |

A unit is one event or time window that a test reports. It is compared with the attacks as follows:

- **An event** is correct if it is one of the attacked events.
- **A time window** is correct if it contains at least the share `hit_min_coverage` of an attack's rows. A window with fewer attack rows is marked `partial` in `units.csv` and counts neither as correct nor as false.
- **Anything else** is a false unit. This includes natural bursts that are already in the reference data.

For the final result of profiling, look at the rows of `2_flood_candidates`. The rows of the level 1 tests show which kind of evidence was missing. These tests report unusual values, not floods, so false units are more common there.

### Create an experiment

A new experiment needs only one new YAML file, and no code changes. The steps below build a small example: `e2_flood_length`.

#### Step 1: Decide what to compare

Start with one question. For the example: are 500 repeated rows easier to detect within 10 minutes than within 12 hours?

- **Change one thing at a time.** The two attacks in the example differ only in `duration`, so a difference in the results comes from the duration. With the same seed and the same `background` settings, all datasets have the same background rows.
- **Include a dataset without attacks.** It shows how many false alarms the background causes by itself.
- **Use several seeds.** Each seed gives a different background sample, a different attacked event, and a different start time. With 5 seeds and one attack per dataset, detection power can only change in steps of 0.2; with 20 seeds, in steps of 0.05.

#### Step 2: Write the experiment file

Copy the template. The file name is the name of the experiment:

```bash
cp etc/experiment_config/_template.yaml etc/experiment_config/e2_flood_length.yaml
```

Then replace its content:

```yaml
reference: input/history_scram-0f.csv    # the data that background and attacks are taken from

seeds: [1, 2, 3, 4, 5]                   # each dataset is generated once per seed

hit_min_coverage: 0.5                    # a window must hold this share of the attack's rows to count as a detection

datasets:
  - id: background                       # no attack: shows the false alarms
    generation:
      timestamp_column: updated
      event_columns: [scope, source, field, value, signature]
      background:
        type: normal
        params: {n_rows: 38500, replace: false}
      attacks: []

  - id: flood_10min
    generation:
      timestamp_column: updated
      event_columns: [scope, source, field, value, signature]
      background:
        type: normal
        params: {n_rows: 38500, replace: false}
      attacks:
        - id: attack_1
          type: exact
          event_group: target
          params: {n_rows: 500, duration: 600, attack_start: null}

  - id: flood_12h
    generation:
      timestamp_column: updated
      event_columns: [scope, source, field, value, signature]
      background:
        type: normal
        params: {n_rows: 38500, replace: false}
      attacks:
        - id: attack_1
          type: exact
          event_group: target
          params: {n_rows: 500, duration: 43200, attack_start: null}
```

| Key | Meaning |
| --- | --- |
| `reference` | Reference CSV file, relative to the project directory |
| `seeds` | List of different whole numbers. They replace the `seed` in the generation configuration |
| `hit_min_coverage` | A number above 0 and up to 1 (see [Read the results](#read-the-results-1)) |
| `datasets` | List of datasets. Each has a unique `id` (letters, digits, and `_`) and either `generation_config` or `generation` (see below) |

**Two ways to define a dataset.** Each dataset in the list uses exactly one of these keys:

| Key | Where the dataset is described | Use it when |
| --- | --- | --- |
| `generation_config` | In an existing file in `etc/generation_config/`. The experiment gives only the path | You already have the file, or also want to generate this dataset by itself with `data_generate.py` |
| `generation` | In the experiment file itself, with the same keys as in [Section 4](#configure-a-dataset) | The dataset belongs only to this experiment, for example when you compare several values of one parameter |

Both ways generate the data in the same way, and one experiment can use both. The template does this:

```yaml
datasets:
  - id: normal_10k               # way 1: use an existing file
    generation_config: etc/generation_config/generation_normal.yaml

  - id: exact_500                # way 2: describe the dataset here
    generation:
      timestamp_column: updated
      event_columns: [scope, source, field, value, signature]
      background:
        type: normal
        params: {n_rows: 10000}
      attacks:
        - id: attack_1
          type: exact
          event_group: target_a
          params: {n_rows: 500, duration: 60, attack_start: null}
```

With `generation_config`, the file is used as it is, except for `seed`. To change another value, edit the file, which affects every experiment that uses it, or describe the dataset with `generation`. The example `e2_flood_length` uses `generation`, so that all values being compared are in one file.

Use attack ids that are not plain numbers, for example `attack_1` and not `1`.

#### Step 3: Run it and compare

```bash
python3 bin/trim_evaluate.py -e e2_flood_length -v 1
```

For a larger experiment, try it with one or two seeds first. With 38,500 background rows, each run saves about 4 MB.

In the example, `summary.csv` has these rows for `2_flood_candidates` (some columns are left out here):

| Dataset | DetectionPower | FalseAlarmRate | MeanFalseUnits |
| --- | --- | --- | --- |
| background | | 0.4 | 0.8 |
| flood_10min | 1.0 | 0.0 | 0.0 |
| flood_12h | 0.0 | 0.4 | 0.8 |

The short flood is always detected, and the long one never is: spread over 12 hours, 500 rows are only about 42 rows per hour. The false alarms of `flood_12h` are the same as those of the background alone. In `units.csv`, they all come from one natural burst in the reference data (source `t68.rgt`).

### Compare test settings

An experiment file does not contain test settings. Experiments use the same files as a normal run ([Section 2](#2-configure-profiling)). To compare two settings:

1. Run the experiment.
2. Change the setting, for example a threshold in `lib/tests/<test>/etc/t_config.yaml`.
3. Run the same experiment again, at least one minute later, so that it gets its own folder.
4. Compare the two `summary.csv` files. The same seeds give the same datasets, so any difference comes from the setting.

The `configs/` folder of each run shows which settings were used.

### What to change

| I want to | What to do |
| --- | --- |
| Test another flood size, duration, or number of attacks | Edit `datasets` in the experiment file |
| Get more reliable numbers | Add more `seeds` |
| Evaluate a new test | Add it to `etc/trim_config.yaml` ([Section 3](#3-add-or-change-a-test)). It is evaluated automatically if it reports `event` or `time_window` units |
| Use a new kind of attack | Add a generator ([Section 4](#add-a-generator)) and use its `type` in the experiment file |
| Change how units are compared, or add a column to the results | Edit `bin/evaluation_runner.py`: `match_suspicious_unit()`, `score_test_result()`, or `summarize_runs()`. Then run the unit tests below |

```bash
python3 -m unittest discover -s tests -p 'test_evaluation.py'
```
