# Changelog

All notable changes to this project are documented in this file.

## [0.2.0] - 2026-12-26

### Added

- CRESTRON_STATE_PATH environment variable sets the state cache file path. A leading ~ is expanded.

### Changed

- The default state path is now state.yaml in the local app directory instead of the fixed ~/.openclaw/tools/crestron/state.yaml.
- initialize reports the resolved state path in data.state_path.
- save_state() writes the state file atomically with 0600 permissions.
