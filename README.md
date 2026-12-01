# DoS-Detection-Project

Synthetic data generation supports multiple attacks, reusable event groups,
and independently configurable generator modules.

- Experiment configurations: `etc/generation_config/`
- Experiment template and CLI default: `etc/generation_config/_template.yaml`
- Generator metadata and defaults: `lib/generators/<type>/g_config.py`
- Generated datasets and JSON records: `input/` (filenames derived from the experiment config)
- Usage and group semantics: [Generator guide](lib/generators/README.md)
- Adding a type: [Generator template](lib/generators/_template/README.md)
