# USB Flash Drive Endurance Tester

A Python-based tool for testing USB flash drives to failure using `fio` (Flexible I/O Tester). This tool performs continuous random write operations on a specified block device while monitoring comprehensive metrics including Total Bytes Written (TBW).

## Features

- **Destructive Endurance Testing**: Continuously writes random data to a USB flash drive until failure or manual cancellation
- **Comprehensive Monitoring**: Real-time display of:
  - Total Bytes Written (TBW) in terabytes
  - Write speed (MB/s)
  - IOPS (I/O operations per second)
  - Elapsed time
  - Average/min/max latency
  - Error counts
  - Device temperature (if available via smartctl)
- **Configurable Parameters**: Command-line control over:
  - Block size
  - I/O depth
  - Number of jobs
  - Test duration (or run indefinitely)
- **Full Device Testing**: Automatically uses entire device extents
- **Safety Features**: Strict confirmation requirements and `--force` flag to prevent accidental data loss
- **JSON Logging**: Test results and metrics logged to JSON format for analysis

## Requirements

- Python 3.8+
- `uv` (Fast Python package installer and runner)
- `fio` (Flexible I/O Tester)
- Root/sudo privileges (required for direct block device access)
- Optional: `smartmontools` (for temperature monitoring)

### Installing Dependencies

**Install uv:**
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

**System packages (Ubuntu/Debian):**
```bash
sudo apt-get update
sudo apt-get install fio smartmontools
```

**System packages (Fedora/RHEL/CentOS):**
```bash
sudo dnf install fio smartmontools
```

**System packages (Arch Linux):**
```bash
sudo pacman -S fio smartmontools
```

## Installation

Clone the repository:
```bash
git clone https://github.com/yourusername/usb-flash-tbw.git
cd usb-flash-tbw
```

Install Python dependencies:
```bash
uv sync
```

This will install the `rich` library for enhanced terminal output with live-updating tables, progress bars, and color-coded status information.

## Usage

### Basic Usage

**WARNING: This tool will DESTROY ALL DATA on the specified device!**

```bash
sudo uv run usb_flash_test.py --device /dev/sdb
```

### Common Options

```bash
# Test with custom block size and I/O depth
sudo uv run usb_flash_test.py --device /dev/sdb --block-size 4k --iodepth 32

# Run for specific duration (5 hours)
sudo uv run usb_flash_test.py --device /dev/sdb --duration 5h

# Use sequential writes (faster TBW accumulation)
sudo uv run usb_flash_test.py --device /dev/sdb --write-pattern sequential

# Use multiple jobs for parallel writes
sudo uv run usb_flash_test.py --device /dev/sdb --numjobs 4

# Skip confirmation prompt (use with caution!)
sudo uv run usb_flash_test.py --device /dev/sdb --force
```

### All Command-Line Options

```
usage: usb_flash_test.py [-h] --device DEVICE [--block-size BLOCK_SIZE]
                         [--write-pattern {random,sequential}]
                         [--iodepth IODEPTH] [--numjobs NUMJOBS]
                         [--duration DURATION] [--force]
                         [--log-file LOG_FILE] [--update-interval INTERVAL]

required arguments:
  --device DEVICE           Block device to test (e.g., /dev/sdb)
                           WARNING: All data will be destroyed!

optional arguments:
  -h, --help                Show this help message and exit
  --block-size BLOCK_SIZE   Block size for I/O operations (default: 4k)
                           Examples: 512, 4k, 64k, 1m
  --write-pattern {random,sequential}
                           Write pattern to use (default: random)
                           "random" is more realistic for wear testing
                           "sequential" is faster for TBW accumulation
  --iodepth IODEPTH        I/O depth/queue depth (default: 16)
  --numjobs NUMJOBS        Number of parallel jobs (default: 1)
  --duration DURATION      Test duration (e.g., 1h, 30m, 2d)
                           If not specified, runs until cancelled
  --force                  Skip confirmation prompt
  --log-file LOG_FILE      JSON log file path (default: usb_test_<timestamp>.json)
  --update-interval INTERVAL  Metrics update interval in seconds (default: 5)
```

### Example Output

The tool provides a live-updating terminal display with color-coded status information:

```
╔══════════════════════════════════════════════════════════════════════════════╗
║                       USB Flash Drive Endurance Test                         ║
╠══════════════════════════════════════════════════════════════════════════════╣
║  Device:      /dev/sdb                                                       ║
║  Capacity:    64.0 GB                                                        ║
║  Block Size:  4k                     Jobs:     1                             ║
║  I/O Depth:   16                     Pattern:  Random Write                  ║
║  Duration:    Unlimited (Ctrl+C to stop)                                     ║
║                                                                              ║
║  Note: Use --write-pattern sequential for faster TBW accumulation           ║
╚══════════════════════════════════════════════════════════════════════════════╝

Test started at: 2025-11-14 13:45:32

┏━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━┓
┃ Elapsed     ┃ TBW (TB)  ┃ Speed (MB/s) ┃ IOPS     ┃ Avg Lat (ms) ┃ Errors ┃
┡━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━┩
│ 00:15:23    │ 0.037     │ 41.8         │ 10,701   │ 1.49         │ 0      │
└─────────────┴───────────┴──────────────┴──────────┴──────────────┴────────┘

Temperature: 45°C │ Max: 47°C │ Status: Running

Press Ctrl+C to stop gracefully...
```

Features:
- **Live updates**: Table refreshes in-place without scrolling
- **Color coding**: Errors in red, warnings in yellow, success in green
- **Progress bars**: When duration is specified, shows visual progress
- **Clean formatting**: Professional bordered tables with proper alignment

## Safety Warnings

1. **DATA DESTRUCTION**: This tool performs direct writes to block devices and will **permanently destroy all data** on the target device
2. **Device Selection**: Triple-check the device path before running. Writing to the wrong device could destroy your operating system or important data
3. **Confirmation Required**: By default, the tool requires you to type the exact device path (e.g., `/dev/sdb`) to confirm. This prevents accidental execution. Use `--force` only in automated/scripted scenarios where you're certain of the target device
4. **Root Required**: Must be run with sudo/root privileges for block device access
5. **Device Failure**: The test is designed to run until the device fails. Modern flash drives have wear leveling, but will eventually fail after sufficient writes

## Output Files

### JSON Log Format

The tool generates a JSON log file with comprehensive test data:

```json
{
  "test_info": {
    "start_time": "2025-11-14T13:45:32",
    "device": "/dev/sdb",
    "device_size_bytes": 64023257088,
    "block_size": "4k",
    "write_pattern": "random",
    "iodepth": 16,
    "numjobs": 1,
    "duration": null
  },
  "metrics": [
    {
      "timestamp": "2025-11-14T13:50:32",
      "elapsed_seconds": 300,
      "tbw": 0.012,
      "write_speed_mbps": 42.3,
      "iops": 10835,
      "avg_latency_ms": 1.47,
      "min_latency_ms": 0.83,
      "max_latency_ms": 12.4,
      "errors": 0,
      "temperature_c": 45
    }
  ],
  "completion": {
    "end_time": "2025-11-14T15:45:32",
    "total_tbw": 2.45,
    "status": "completed|cancelled|failed",
    "final_error": null
  }
}
```

## How It Works

1. **Device Validation**: Verifies the target device exists and is a block device
2. **Capacity Detection**: Determines the full size of the device
3. **FIO Configuration**: Generates an fio job file with:
   - Configurable write pattern (random or sequential)
   - Random writes (`randwrite`) simulate realistic wear - default
   - Sequential writes (`write`) maximize TBW accumulation speed
   - Full device coverage (`size=100%`)
   - Direct I/O to bypass caching (`direct=1`)
   - User-specified parameters
4. **Continuous Monitoring**: Polls fio output and system metrics at regular intervals
5. **Logging**: Records all metrics to JSON file for post-test analysis
6. **Graceful Shutdown**: Handles Ctrl+C to stop test and finalize logs

## Write Pattern Selection

The tool supports two write patterns:

- **Random Write (default)**: More realistic workload that simulates typical flash drive usage. Better for actual endurance testing as it exercises wear leveling algorithms.

- **Sequential Write**: Faster at accumulating TBW. Useful when you want to reach high TBW values quickly, though less representative of real-world usage patterns.

## Estimating Test Duration

USB flash drive endurance varies widely by quality and technology:

- **Low-end consumer drives**: 100-500 TB TBW
- **High-quality consumer drives**: 500-2,000 TB TBW
- **Industrial/SLC drives**: 5,000-50,000+ TB TBW

At 40 MB/s continuous write:
- 100 TB = ~29 days
- 500 TB = ~145 days
- 1,000 TB = ~290 days

## Troubleshooting

### Permission Denied
Ensure you're running with sudo:
```bash
sudo uv run usb_flash_test.py --device /dev/sdb
```

### Device Busy
Unmount any mounted partitions:
```bash
sudo umount /dev/sdb*
```

### FIO Not Found
Install fio using your package manager (see Requirements section)

### Temperature Not Available
Temperature monitoring requires smartmontools and device support. The test will continue without temperature data if unavailable.

## Contributing

Contributions are welcome! Please:
1. Fork the repository
2. Create a feature branch
3. Make your changes with appropriate tests
4. Submit a pull request

## License

MIT License - See LICENSE file for details

## Disclaimer

This tool is provided as-is for testing and research purposes. The authors are not responsible for any data loss, hardware damage, or other issues resulting from use of this software. Always ensure you have backups and are testing the correct device.

## Acknowledgments

- Built using [fio](https://github.com/axboe/fio) by Jens Axboe
- Temperature monitoring via [smartmontools](https://www.smartmontools.org/)
