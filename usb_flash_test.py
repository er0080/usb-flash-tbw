#!/usr/bin/env python3
"""
USB Flash Drive Endurance Tester

A tool for testing USB flash drives to failure using fio (Flexible I/O Tester).
Performs continuous random write operations while monitoring comprehensive metrics.
"""

import argparse
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List

from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn

console = Console()


class TestMetrics:
    """Container for test metrics."""

    def __init__(self):
        self.start_time: Optional[datetime] = None
        self.total_bytes_written = 0
        self.write_speed_mbps = 0.0
        self.iops = 0
        self.avg_latency_ms = 0.0
        self.min_latency_ms = 0.0
        self.max_latency_ms = 0.0
        self.errors = 0
        self.temperature_c: Optional[int] = None
        self.max_temperature_c: Optional[int] = None
        self.metrics_history: List[Dict[str, Any]] = []

    def start(self):
        """Start the test timer."""
        self.start_time = datetime.now()

    @property
    def tbw(self) -> float:
        """Total Bytes Written in terabytes."""
        return self.total_bytes_written / (1024 ** 4)

    @property
    def elapsed_seconds(self) -> int:
        """Elapsed time since test start in seconds."""
        if self.start_time is None:
            return 0
        return int((datetime.now() - self.start_time).total_seconds())

    @property
    def elapsed_time_str(self) -> str:
        """Formatted elapsed time as HH:MM:SS."""
        seconds = self.elapsed_seconds
        hours = seconds // 3600
        minutes = (seconds % 3600) // 60
        secs = seconds % 60
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"


class USBFlashTester:
    """Main USB flash drive endurance testing class."""

    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.device = args.device
        self.device_size_bytes = 0
        self.metrics = TestMetrics()
        self.fio_process: Optional[subprocess.Popen] = None
        self.stop_event = threading.Event()
        self.fio_output_file: Optional[Path] = None
        self.fio_job_file: Optional[Path] = None
        self.log_data: Dict[str, Any] = {}
        self.last_status_line = ""
        self.status_lock = threading.Lock()

        # Setup signal handlers
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)

    def _signal_handler(self, signum, frame):
        """Handle graceful shutdown on Ctrl+C."""
        console.print("\n[yellow]Stopping test gracefully...[/yellow]")
        self.stop_event.set()

    def validate_device(self) -> bool:
        """Validate that the device exists and is a block device."""
        if not os.path.exists(self.device):
            console.print(f"[red]Error: Device {self.device} does not exist[/red]")
            return False

        try:
            device_stat = os.stat(self.device)
            if not stat.S_ISBLK(device_stat.st_mode):
                console.print(f"[red]Error: {self.device} is not a block device[/red]")
                return False
        except PermissionError:
            console.print(f"[red]Error: Permission denied. Run with sudo[/red]")
            return False
        except Exception as e:
            console.print(f"[red]Error validating device: {e}[/red]")
            return False

        return True

    def get_device_size(self) -> bool:
        """Get the size of the block device in bytes."""
        try:
            # Use blockdev to get device size
            result = subprocess.run(
                ['blockdev', '--getsize64', self.device],
                capture_output=True,
                text=True,
                check=True
            )
            self.device_size_bytes = int(result.stdout.strip())
            return True
        except subprocess.CalledProcessError as e:
            console.print(f"[red]Error getting device size: {e.stderr}[/red]")
            return False
        except Exception as e:
            console.print(f"[red]Error: {e}[/red]")
            return False

    def parse_duration(self, duration_str: str) -> Optional[int]:
        """Parse duration string (e.g., '1h', '30m', '2d') to seconds."""
        if not duration_str:
            return None

        pattern = r'^(\d+)([smhd])$'
        match = re.match(pattern, duration_str.lower())

        if not match:
            console.print(f"[red]Error: Invalid duration format '{duration_str}'. Use format like: 1h, 30m, 2d[/red]")
            return None

        value, unit = match.groups()
        value = int(value)

        multipliers = {
            's': 1,
            'm': 60,
            'h': 3600,
            'd': 86400
        }

        return value * multipliers[unit]

    def confirm_destructive_operation(self) -> bool:
        """Prompt user to confirm destructive operation."""
        if self.args.force:
            return True

        console.print("\n[bold red]╔══════════════════════════════════════════════════════════════╗[/bold red]")
        console.print("[bold red]║           WARNING: DESTRUCTIVE OPERATION                     ║[/bold red]")
        console.print("[bold red]╚══════════════════════════════════════════════════════════════╝[/bold red]\n")

        console.print(f"[red]This will PERMANENTLY DESTROY ALL DATA on:[/red]")
        console.print(f"[bold yellow]  → {self.device}[/bold yellow]")
        console.print(f"[dim]Device size: {self.device_size_bytes / (1024**3):.2f} GB[/dim]\n")

        console.print(f"[yellow]To confirm, please type the device path exactly:[/yellow] [bold cyan]{self.device}[/bold cyan]")
        response = console.input("[yellow]Enter device path: [/yellow]")

        if response == self.device:
            return True
        else:
            console.print(f"\n[red]✗ Confirmation failed:[/red] '{response}' does not match '{self.device}'")
            return False

    def create_fio_job_file(self) -> Path:
        """Create fio job configuration file."""
        # Map write pattern to fio rw parameter
        rw_mode = 'write' if self.args.write_pattern == 'sequential' else 'randwrite'

        job_content = f"""[global]
name=usb_endurance_test
filename={self.device}
rw={rw_mode}
bs={self.args.block_size}
direct=1
ioengine=libaio
iodepth={self.args.iodepth}
numjobs={self.args.numjobs}
thread
size=100%
time_based=1
runtime={'infinite' if not self.args.duration else self.parse_duration(self.args.duration)}
group_reporting=1

[job1]
"""

        job_file = Path(tempfile.mktemp(suffix='.fio'))
        job_file.write_text(job_content)
        return job_file

    def start_fio(self) -> bool:
        """Start the fio process."""
        try:
            job_file = self.create_fio_job_file()
            # We'll parse live output instead of using JSON output file
            # JSON output suppresses status updates
            self.fio_output_file = None
            self.fio_job_file = job_file

            cmd = [
                'fio',
                str(job_file),
                '--status-interval=1',  # Get status updates every second
                '--eta=always',  # Always show ETA
                '--eta-newline=1'  # Output status on new lines (easier to parse)
            ]

            console.print("[green]Starting fio...[/green]")

            self.fio_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,  # Merge stderr into stdout
                text=True,
                bufsize=1  # Line buffered
            )

            # Wait a moment to ensure fio starts
            time.sleep(2)

            # Check if process started successfully
            if self.fio_process.poll() is not None:
                stdout, stderr = self.fio_process.communicate()
                console.print(f"[red]FIO failed to start:[/red]\n{stdout}")
                return False

            return True

        except FileNotFoundError:
            console.print("[red]Error: fio not found. Please install fio first.[/red]")
            return False
        except Exception as e:
            console.print(f"[red]Error starting fio: {e}[/red]")
            return False

    def get_temperature(self) -> Optional[int]:
        """Get device temperature using smartctl if available."""
        try:
            result = subprocess.run(
                ['smartctl', '-A', self.device],
                capture_output=True,
                text=True,
                timeout=5
            )

            # Look for temperature in output
            for line in result.stdout.split('\n'):
                if 'Temperature' in line or 'temperature' in line.lower():
                    # Extract temperature value
                    match = re.search(r'(\d+)\s*(?:Celsius|C)', line)
                    if match:
                        return int(match.group(1))

            return None
        except (subprocess.TimeoutExpired, FileNotFoundError, Exception):
            return None

    def parse_fio_status_line(self, line: str) -> bool:
        """Parse a single fio status line for live metrics."""
        try:
            # Fio status lines look like: "write: IOPS=190k, BW=743MiB/s (779MB/s)(666MiB/897msec)"
            # Latency lines look like: "lat (usec): min=125, max=61152, avg=428.89, stdev=1124.56"

            # Extract IOPS (format: IOPS=190k or IOPS=190000)
            iops_match = re.search(r'IOPS=([0-9.]+)([kKmM]?)', line)
            if iops_match:
                iops_value = float(iops_match.group(1))
                iops_unit = iops_match.group(2).lower()

                if iops_unit == 'k':
                    self.metrics.iops = int(iops_value * 1000)
                elif iops_unit == 'm':
                    self.metrics.iops = int(iops_value * 1_000_000)
                else:
                    self.metrics.iops = int(iops_value)

            # Extract bandwidth (format: BW=743MiB/s or BW=779MB/s)
            bw_match = re.search(r'BW=([0-9.]+)([KMG]?)i?B/s', line)
            if bw_match:
                bw_value = float(bw_match.group(1))
                bw_unit = bw_match.group(2).upper()

                # Convert to MiB/s
                if bw_unit == 'K':
                    self.metrics.write_speed_mbps = bw_value / 1024
                elif bw_unit == 'G':
                    self.metrics.write_speed_mbps = bw_value * 1024
                else:  # M or empty
                    self.metrics.write_speed_mbps = bw_value

            # Extract latency (format: "lat (usec): min=125, max=61152, avg=428.89" or "lat (msec): ...")
            lat_match = re.search(r'lat \((usec|msec)\):\s+min=([0-9.]+),\s+max=([0-9.]+),\s+avg=([0-9.]+)', line)
            if lat_match:
                unit = lat_match.group(1)
                min_lat = float(lat_match.group(2))
                max_lat = float(lat_match.group(3))
                avg_lat = float(lat_match.group(4))

                # Convert to milliseconds
                if unit == 'usec':
                    self.metrics.min_latency_ms = min_lat / 1000
                    self.metrics.max_latency_ms = max_lat / 1000
                    self.metrics.avg_latency_ms = avg_lat / 1000
                else:  # msec
                    self.metrics.min_latency_ms = min_lat
                    self.metrics.max_latency_ms = max_lat
                    self.metrics.avg_latency_ms = avg_lat

            # Estimate bytes written based on average speed and elapsed time
            if self.metrics.write_speed_mbps > 0:
                self.metrics.total_bytes_written = int(
                    self.metrics.write_speed_mbps * 1024 * 1024 * self.metrics.elapsed_seconds
                )

            return True

        except Exception as e:
            return False

    def parse_fio_output(self) -> bool:
        """Parse fio JSON output to extract final metrics."""
        try:
            if not self.fio_output_file or not self.fio_output_file.exists():
                return False

            with open(self.fio_output_file, 'r') as f:
                data = json.load(f)

            # Extract write job data
            if 'jobs' not in data or len(data['jobs']) == 0:
                return False

            job = data['jobs'][0]
            write_data = job.get('write', {})

            # Update metrics with final accurate values
            self.metrics.total_bytes_written = write_data.get('io_bytes', 0)
            self.metrics.write_speed_mbps = write_data.get('bw', 0) / 1024  # Convert KB/s to MB/s
            self.metrics.iops = write_data.get('iops', 0)

            # Latency data (in nanoseconds, convert to milliseconds)
            lat_data = write_data.get('lat_ns', {})
            if lat_data:
                self.metrics.avg_latency_ms = lat_data.get('mean', 0) / 1_000_000
                self.metrics.min_latency_ms = lat_data.get('min', 0) / 1_000_000
                self.metrics.max_latency_ms = lat_data.get('max', 0) / 1_000_000

            # Error count
            self.metrics.errors = job.get('error', 0)

            return True

        except (json.JSONDecodeError, Exception) as e:
            # FIO might still be writing the file
            return False

    def read_fio_output(self):
        """Background thread to read fio output for status updates."""
        if not self.fio_process or not self.fio_process.stdout:
            return

        try:
            # Read from stdout (stderr is merged into stdout)
            for line in self.fio_process.stdout:
                if self.stop_event.is_set():
                    break

                line = line.strip()

                # Look for status lines that contain write metrics or latency data
                if line and (('write:' in line and ('IOPS=' in line or 'BW=' in line)) or
                            ('lat (' in line and 'min=' in line and 'avg=' in line)):
                    with self.status_lock:
                        self.last_status_line = line
                        self.parse_fio_status_line(line)

        except Exception as e:
            pass  # Thread will exit gracefully

    def update_metrics(self):
        """Update all metrics including temperature."""
        # Parse latest status line from fio
        with self.status_lock:
            if self.last_status_line:
                self.parse_fio_status_line(self.last_status_line)

        # Update temperature
        temp = self.get_temperature()
        if temp is not None:
            self.metrics.temperature_c = temp
            if self.metrics.max_temperature_c is None or temp > self.metrics.max_temperature_c:
                self.metrics.max_temperature_c = temp

        # Save to history
        self.metrics.metrics_history.append({
            'timestamp': datetime.now().isoformat(),
            'elapsed_seconds': self.metrics.elapsed_seconds,
            'tbw': self.metrics.tbw,
            'write_speed_mbps': self.metrics.write_speed_mbps,
            'iops': self.metrics.iops,
            'avg_latency_ms': self.metrics.avg_latency_ms,
            'min_latency_ms': self.metrics.min_latency_ms,
            'max_latency_ms': self.metrics.max_latency_ms,
            'errors': self.metrics.errors,
            'temperature_c': self.metrics.temperature_c
        })

    def create_header_panel(self) -> Panel:
        """Create the header panel with test configuration."""
        # Format write pattern for display
        pattern_display = self.args.write_pattern.capitalize() + " Write"

        content = f"""[bold]Device:[/bold]      {self.device}
[bold]Capacity:[/bold]    {self.device_size_bytes / (1024**3):.2f} GB
[bold]Block Size:[/bold]  {self.args.block_size:<10}  [bold]Jobs:[/bold]     {self.args.numjobs}
[bold]I/O Depth:[/bold]   {self.args.iodepth:<10}  [bold]Pattern:[/bold]  {pattern_display}
[bold]Duration:[/bold]    {self.args.duration if self.args.duration else 'Unlimited (Ctrl+C to stop)'}"""

        return Panel(
            content,
            title="[bold cyan]USB Flash Drive Endurance Test[/bold cyan]",
            border_style="cyan"
        )

    def create_start_message(self) -> str:
        """Create the test started message."""
        if self.metrics.start_time:
            return f"[dim]Test started at: {self.metrics.start_time.strftime('%Y-%m-%d %H:%M:%S')}[/dim]"
        return "[dim]Test starting...[/dim]"

    def create_metrics_table(self) -> Table:
        """Create the metrics display table."""
        table = Table(show_header=True, header_style="bold magenta", border_style="blue")

        table.add_column("Elapsed", style="cyan", width=12)
        table.add_column("TBW (TB)", style="yellow", justify="right", width=11)
        table.add_column("Speed (MB/s)", style="green", justify="right", width=14)
        table.add_column("IOPS", style="blue", justify="right", width=10)
        table.add_column("Avg Lat (ms)", style="magenta", justify="right", width=14)
        table.add_column("Errors", style="red" if self.metrics.errors > 0 else "green", justify="right", width=8)

        table.add_row(
            self.metrics.elapsed_time_str,
            f"{self.metrics.tbw:.3f}",
            f"{self.metrics.write_speed_mbps:.1f}",
            f"{int(self.metrics.iops):,}",
            f"{self.metrics.avg_latency_ms:.2f}",
            str(self.metrics.errors)
        )

        return table

    def create_status_line(self) -> Text:
        """Create the status line with temperature and status."""
        status = Text()

        if self.metrics.temperature_c is not None:
            temp_color = "red" if self.metrics.temperature_c > 60 else "yellow" if self.metrics.temperature_c > 50 else "green"
            status.append(f"Temperature: ", style="bold")
            status.append(f"{self.metrics.temperature_c}°C", style=temp_color)

            if self.metrics.max_temperature_c is not None:
                status.append(" │ Max: ", style="bold")
                status.append(f"{self.metrics.max_temperature_c}°C", style=temp_color)

        status.append(" │ Status: ", style="bold")
        status.append("Running", style="green blink")

        return status

    def create_display(self) -> Table:
        """Create the complete display layout."""
        layout = Table.grid(padding=0)
        layout.add_row(self.create_header_panel())
        layout.add_row()
        layout.add_row(self.create_start_message())
        layout.add_row()
        layout.add_row(self.create_metrics_table())
        layout.add_row()
        layout.add_row(self.create_status_line())
        layout.add_row()
        layout.add_row("[dim]Press Ctrl+C to stop gracefully...[/dim]")

        return layout

    def monitoring_loop(self, live: Live):
        """Main monitoring loop that updates the display."""
        duration_seconds = self.parse_duration(self.args.duration) if self.args.duration else None

        # Start background thread to read fio output
        output_thread = threading.Thread(target=self.read_fio_output, daemon=True)
        output_thread.start()

        while not self.stop_event.is_set():
            # Check if fio process is still running
            if self.fio_process and self.fio_process.poll() is not None:
                console.print("[yellow]FIO process ended[/yellow]")
                break

            # Check duration limit
            if duration_seconds and self.metrics.elapsed_seconds >= duration_seconds:
                console.print("[green]Duration limit reached[/green]")
                break

            # Update metrics
            self.update_metrics()

            # Update display
            live.update(self.create_display())

            # Wait for update interval
            self.stop_event.wait(self.args.update_interval)

    def save_log(self, status: str, final_error: Optional[str] = None):
        """Save test results to JSON log file."""
        log_file = self.args.log_file
        if not log_file:
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            log_file = f"usb_test_{timestamp}.json"

        self.log_data = {
            'test_info': {
                'start_time': self.metrics.start_time.isoformat() if self.metrics.start_time else None,
                'device': self.device,
                'device_size_bytes': self.device_size_bytes,
                'block_size': self.args.block_size,
                'write_pattern': self.args.write_pattern,
                'iodepth': self.args.iodepth,
                'numjobs': self.args.numjobs,
                'duration': self.args.duration
            },
            'metrics': self.metrics.metrics_history,
            'completion': {
                'end_time': datetime.now().isoformat(),
                'total_tbw': self.metrics.tbw,
                'status': status,
                'final_error': final_error
            }
        }

        try:
            with open(log_file, 'w') as f:
                json.dump(self.log_data, f, indent=2)
            console.print(f"\n[green]Log saved to: {log_file}[/green]")
        except Exception as e:
            console.print(f"\n[red]Error saving log: {e}[/red]")

    def cleanup(self):
        """Clean up resources."""
        if self.fio_process and self.fio_process.poll() is None:
            console.print("[yellow]Stopping fio process...[/yellow]")
            self.fio_process.terminate()
            try:
                self.fio_process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.fio_process.kill()

        # Clean up temp files
        if self.fio_output_file and self.fio_output_file.exists():
            try:
                self.fio_output_file.unlink()
            except:
                pass

        if self.fio_job_file and self.fio_job_file.exists():
            try:
                self.fio_job_file.unlink()
            except:
                pass

    def run(self) -> int:
        """Main execution method."""
        try:
            # Validate device
            if not self.validate_device():
                return 1

            # Get device size
            if not self.get_device_size():
                return 1

            # Confirm destructive operation
            if not self.confirm_destructive_operation():
                console.print("[yellow]Operation cancelled by user[/yellow]")
                return 0

            # Start fio
            if not self.start_fio():
                return 1

            # Start the test timer NOW (after user confirmation and fio start)
            self.metrics.start()

            # Run monitoring loop with live display
            console.print()
            with Live(self.create_display(), refresh_per_second=1, console=console) as live:
                self.monitoring_loop(live)

            # Final metrics update
            self.update_metrics()

            # Determine final status
            if self.stop_event.is_set():
                status = "cancelled"
                console.print("\n[yellow]Test cancelled by user[/yellow]")
            elif self.args.duration:
                status = "completed"
                console.print("\n[green]Test completed successfully[/green]")
            else:
                status = "completed"
                console.print("\n[green]Test completed[/green]")

            # Print final summary
            console.print(f"\n[bold]Final Results:[/bold]")
            console.print(f"  Total TBW: [yellow]{self.metrics.tbw:.3f} TB[/yellow]")
            console.print(f"  Duration: [cyan]{self.metrics.elapsed_time_str}[/cyan]")
            console.print(f"  Avg Speed: [green]{self.metrics.write_speed_mbps:.1f} MB/s[/green]")
            console.print(f"  Total Errors: [{'red' if self.metrics.errors > 0 else 'green'}]{self.metrics.errors}[/{'red' if self.metrics.errors > 0 else 'green'}]")

            # Save log
            self.save_log(status)

            return 0

        except Exception as e:
            console.print(f"\n[red]Unexpected error: {e}[/red]")
            import traceback
            traceback.print_exc()
            self.save_log("failed", str(e))
            return 1
        finally:
            self.cleanup()


def parse_arguments() -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description='USB Flash Drive Endurance Tester - Tests USB flash drives to failure using fio',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  sudo %(prog)s --device /dev/sdb
  sudo %(prog)s --device /dev/sdb --duration 5h --block-size 4k
  sudo %(prog)s --device /dev/sdb --write-pattern sequential
  sudo %(prog)s --device /dev/sdb --numjobs 4 --iodepth 32 --force

WARNING: This tool will DESTROY ALL DATA on the specified device!
"""
    )

    parser.add_argument(
        '--device',
        required=True,
        help='Block device to test (e.g., /dev/sdb). WARNING: All data will be destroyed!'
    )

    parser.add_argument(
        '--block-size',
        default='4k',
        help='Block size for I/O operations (default: 4k). Examples: 512, 4k, 64k, 1m'
    )

    parser.add_argument(
        '--write-pattern',
        choices=['random', 'sequential'],
        default='random',
        help='Write pattern to use (default: random). "random" is more realistic for wear; "sequential" is faster for accumulating TBW'
    )

    parser.add_argument(
        '--iodepth',
        type=int,
        default=16,
        help='I/O depth/queue depth (default: 16)'
    )

    parser.add_argument(
        '--numjobs',
        type=int,
        default=1,
        help='Number of parallel jobs (default: 1)'
    )

    parser.add_argument(
        '--duration',
        help='Test duration (e.g., 1h, 30m, 2d). If not specified, runs until cancelled'
    )

    parser.add_argument(
        '--force',
        action='store_true',
        help='Skip confirmation prompt (use with caution!)'
    )

    parser.add_argument(
        '--log-file',
        help='JSON log file path (default: usb_test_<timestamp>.json)'
    )

    parser.add_argument(
        '--update-interval',
        type=int,
        default=5,
        help='Metrics update interval in seconds (default: 5)'
    )

    return parser.parse_args()


def main():
    """Main entry point."""
    # Parse arguments first (allows --help without sudo)
    args = parse_arguments()

    # Check if running as root
    if os.geteuid() != 0:
        console.print("[red]Error: This tool requires root privileges[/red]")
        console.print("[yellow]Please run with sudo[/yellow]")
        sys.exit(1)

    tester = USBFlashTester(args)
    sys.exit(tester.run())


if __name__ == '__main__':
    main()
