#!/usr/bin/env python3
"""Measure a foreground proof branch and estimate its cost across similar branches."""

import argparse
import os
import signal
import subprocess
import sys
import time


def group_rss(pgid):
    """Return sampled process-group RSS in bytes on macOS and Linux."""
    listing = subprocess.check_output(["ps", "-A", "-o", "pgid=,rss="], text=True)
    return 1024 * sum(int(rss) for group, rss in map(str.split, listing.splitlines())
                      if int(group) == pgid)


def kill_group(pid):
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def terminate(signum, frame):
    # Run measure's cleanup when a run supervisor stops this process.
    raise SystemExit(128 + signum)


def measure(command, branches, seconds, memory_mib):
    group_rss(os.getpgrp())  # Check monitoring access before starting an expensive job.
    start = time.monotonic()
    child = subprocess.Popen(command, start_new_session=True)
    peak = 0
    result = ""
    try:
        while True:
            peak = max(peak, group_rss(child.pid))
            pid, status, usage = os.wait4(child.pid, os.WNOHANG)
            if pid:
                child.returncode = os.waitstatus_to_exitcode(status)
                # wait4 also captures short-lived peaks between samples.
                peak = max(peak, usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024))
                break
            wall = time.monotonic() - start
            if peak >= memory_mib * 2**20:
                result = "memory budget reached"
            elif wall * branches >= seconds:
                result = "time budget reached"
            if result:
                kill_group(child.pid)
                child.wait()
                break
            time.sleep(0.25)
    finally:
        if child.returncode is None:
            kill_group(child.pid)
            child.wait()

    wall = time.monotonic() - start
    estimated = wall * branches
    print(f"wall {wall:.2f} s | peak RSS {peak / 2**20:.1f} MiB | "
          f"{branches} × branch {estimated:.2f} s", file=sys.stderr)
    if result or peak >= memory_mib * 2**20 or estimated >= seconds:
        print(f"Over budget ({result or 'completed measurement'}).", file=sys.stderr)
        return 1
    if child.returncode:
        print(f"Branch command exited {child.returncode}.", file=sys.stderr)
        return 1
    return 0


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--branches", type=positive, default=1, help="similar branches (default 1)")
    parser.add_argument("--seconds", type=positive, default=1200,
                        help="wall time available for all such branches (default 1200)")
    parser.add_argument("--memory-mib", type=positive, default=6656,
                        help="peak resident memory budget in MiB (default 6656)")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="-- PROGRAM [ARG ...]")
    args = parser.parse_args()
    cmd = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not cmd:
        parser.error("supply a command after --")
    try:
        return measure(cmd, args.branches, args.seconds, args.memory_mib)
    except (OSError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"Measurement failed: {exc}\n")
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    sys.exit(main())
