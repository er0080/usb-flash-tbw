# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a Python-based USB flash drive endurance testing tool that uses `fio` (Flexible I/O Tester) to write data continuously to a block device until failure. The tool performs destructive testing with random writes while monitoring comprehensive metrics including Total Bytes Written (TBW).

## Running the Tool

The main script is `usb_flash_test.py` and requires sudo privileges. This project uses `uv` for Python execution:

```bash
# Basic usage (runs until cancelled with Ctrl+C)
sudo uv run usb_flash_test.py --device /dev/sdb

# With duration limit
sudo uv run usb_flash_test.py --device /dev/sdb --duration 5h

# Sequential writes for faster TBW accumulation
sudo uv run usb_flash_test.py --device /dev/sdb --write-pattern sequential

# Custom parameters
sudo uv run usb_flash_test.py --device /dev/sdb --block-size 4k --iodepth 32 --numjobs 4
```

## Architecture

### Core Components

The tool is designed as a single Python script with these key responsibilities:

1. **Device Validation & Safety**: Verifies block device exists, requires confirmation (or `--force` flag) before destructive operations
2. **FIO Job Generation**: Creates fio configuration with:
   - Configurable write pattern (maps `--write-pattern` to fio `rw` parameter):
     - `random` → `randwrite` (default)
     - `sequential` → `write`
   - Direct I/O (`direct=1`) to bypass cache
   - Full device coverage (`size=100%`)
3. **Metrics Monitoring**: Polls fio and system at regular intervals for:
   - TBW calculation (cumulative bytes written / 1TB)
   - Write speed, IOPS, latency stats
   - Error counts
   - Device temperature via `smartctl` (optional)
4. **JSON Logging**: Writes structured log file with test_info, metrics array, and completion status
5. **Signal Handling**: Gracefully handles Ctrl+C to finalize logs before exit

### Key Technical Details

- **Python dependencies**: Uses `rich` library for terminal UI (installed via `uv sync`)
- **External tools**: Requires `fio` binary, optionally `smartctl` from smartmontools
- **I/O pattern**: Configurable via `--write-pattern` flag:
  - `random` (default): Random writes - more realistic wear testing
  - `sequential`: Sequential writes - faster TBW accumulation
- **Block device access**: Uses direct block device writes, bypassing filesystem
- **Duration parsing**: Supports human-readable formats (1h, 30m, 2d) or unlimited

### UI Implementation with Rich

The tool uses several `rich` components:

- **`rich.table.Table`**: Live-updating metrics table with borders and formatting
- **`rich.live.Live`**: Refresh display in-place without scrolling
- **`rich.progress.Progress`**: Progress bar when duration is specified
- **`rich.console.Console`**: Color-coded output (errors=red, warnings=yellow, success=green)
- **`rich.panel.Panel`**: Header panel with test configuration

Key UI behaviors:
- Metrics update at configurable interval (default 5s)
- Single table row updates in-place for clean output
- Graceful fallback if terminal doesn't support rich features
- Final summary printed on exit (not cleared with live display)

### JSON Log Schema

Output format has three sections:
- `test_info`: Start time, device, size, parameters
- `metrics`: Array of periodic measurements (timestamp, TBW, speed, IOPS, latency, errors, temp)
- `completion`: End time, total TBW, status (completed/cancelled/failed), error info

## Safety Considerations

When modifying this tool, maintain these safety features:
- **Strict confirmation**: Require user to type exact device path (e.g., `/dev/sdb`) to confirm destructive operation, not just "YES". This prevents accidental confirmation and ensures user reads the target device. Bypass with `--force` flag only.
- **Device path validation**: Verify block device exists and is not a partition of boot device
- **Clear warnings**: Display destructive operation warnings prominently with visual separators
- **Graceful shutdown**: Always finalize logs and cleanup on interruption
- **Root requirement**: Document that sudo is required for block device access

## Development Setup

Install dependencies:
```bash
uv sync
```

This reads `pyproject.toml` and installs `rich` (>= 13.0.0) and sets up the Python environment.

The `pyproject.toml` file defines:
- Project metadata (name, version, description)
- Python version requirement (>= 3.8)
- Dependency: `rich` for terminal UI
- Entry point for potential packaging

## Testing Approach

Since this tool performs destructive operations on real hardware:
- Test device validation logic with mock devices
- Test duration parsing without actual I/O
- Test JSON log structure with dry-run mode
- Test rich UI components with mock data
- Manual testing requires spare/sacrificial USB drives
- Consider adding `--dry-run` flag for non-destructive testing

When testing UI changes, rich provides good terminal emulation even without actual fio operations.
