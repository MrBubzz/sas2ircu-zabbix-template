#!/usr/bin/env python3
"""
sas2ircu_zabbix.py -- Converts the output of `sas2ircu <N> display`
(LSI/Avago/Broadcom SAS2/SAS3 controllers in IR mode) into JSON
usable by Zabbix Agent 2 (master item + LLD + dependent items).

Modes:
  data                 Full JSON dump (volumes + physical disks)
                        -> to be used as the "master" item
  discovery-volumes    LLD discovery JSON for IR volumes
  discovery-disks      LLD discovery JSON for physical disks

Examples:
  sas2ircu_zabbix.py --controller 0 --mode data
  sas2ircu_zabbix.py --controller 0 --mode discovery-volumes
  sas2ircu_zabbix.py --controller 0 --mode discovery-disks
  sas2ircu_zabbix.py --controller 0 --mode data --binary sas3ircu
  sas2ircu_zabbix.py --mode data --input-file sample_output.txt   # testing without hardware
"""

import argparse
import json
import re
import subprocess
import sys


def run_sas2ircu(binary, controller):
    """Run `<binary> <controller> display` and return its stdout.

    On failure, print a JSON error object (so the Zabbix item still gets a
    readable value) and exit with a non-zero code.
    """
    try:
        proc = subprocess.run(
            [binary, str(controller), "display"],
            capture_output=True, text=True, timeout=30, check=True,
        )
    except FileNotFoundError:
        print(json.dumps({"error": f"binary not found: {binary}"}))
        sys.exit(1)
    except subprocess.CalledProcessError as e:
        print(json.dumps({"error": f"{binary} returned exit code {e.returncode}", "stderr": e.stderr}))
        sys.exit(1)
    except subprocess.TimeoutExpired:
        print(json.dumps({"error": f"{binary}: timeout"}))
        sys.exit(1)
    return proc.stdout


def parse_kv_block(block):
    """Parse a series of 'Key   : Value' lines into a dict."""
    kv = {}
    for line in block.splitlines():
        m = re.match(r"^\s*([A-Za-z0-9_ #/()\-\.]+?)\s*:\s*(.*)$", line)
        if m:
            kv[m.group(1).strip()] = m.group(2).strip()
    return kv


def split_status(raw):
    """'Okay (OKY)' -> ('Okay', 'OKY'). If there is no code in parentheses, return the raw text twice."""
    m = re.match(r"^(.*?)\s*\(([A-Za-z0-9]+)\)\s*$", raw or "")
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return raw, raw


def parse_volumes(text):
    """Extract IR volumes from the `display` output."""
    volumes = []
    # Each volume starts with an "IR volume <n>" line
    for chunk in re.split(r"\nIR volume \d+\n", "\n" + text)[1:]:
        # Stop at the next section (physical devices or separator line)
        chunk = chunk.split("Physical device information")[0]
        chunk = chunk.split("\n---")[0]
        kv = parse_kv_block(chunk)
        status_text, status_code = split_status(kv.get("Status of volume", ""))
        volumes.append({
            "volume_id": kv.get("Volume ID", ""),
            "status_text": status_text,
            "status_code": status_code,
            "wwid": kv.get("Volume wwid", ""),
            "raid_level": kv.get("RAID level", ""),
            "size_mb": kv.get("Size (in MB)", ""),
        })
    return volumes


def parse_disks(text):
    """Extract physical disks from the `display` output."""
    disks = []
    # Each disk starts with a "Device is a Hard disk" line
    for chunk in re.split(r"\nDevice is a Hard disk\n", "\n" + text)[1:]:
        # Stop at the first blank line or separator line
        chunk = chunk.split("\n\n")[0]
        chunk = chunk.split("------")[0]
        kv = parse_kv_block(chunk)
        state_text, state_code = split_status(kv.get("State", ""))
        # Format: "<size in MB>/<size in sectors>"
        size = kv.get("Size (in MB)/(in sectors)", "")
        size_mb, _, size_sectors = size.partition("/")
        disks.append({
            "enclosure": kv.get("Enclosure #", ""),
            "slot": kv.get("Slot #", ""),
            "sas_address": kv.get("SAS Address", ""),
            "state_text": state_text,
            "state_code": state_code,
            "size_mb": size_mb.strip(),
            "size_sectors": size_sectors.strip(),
            "manufacturer": kv.get("Manufacturer", "").strip(),
            "model": kv.get("Model Number", "").strip(),
            "firmware": kv.get("Firmware Revision", "").strip(),
            "serial": kv.get("Serial No", "").strip(),
            "guid": kv.get("GUID", "").strip(),
            "protocol": kv.get("Protocol", "").strip(),
            "drive_type": kv.get("Drive Type", "").strip(),
        })
    return disks


def main():
    ap = argparse.ArgumentParser(
        description="Convert sas2ircu/sas3ircu output into JSON for Zabbix.",
    )
    ap.add_argument("--controller", default="0",
                    help="Controller index, as shown by 'sas2ircu LIST' (default: 0)")
    ap.add_argument("--binary", default="sas2ircu",
                    help="Utility to run, e.g. sas2ircu or sas3ircu (default: sas2ircu)")
    ap.add_argument("--mode", choices=["data", "discovery-volumes", "discovery-disks"], default="data",
                    help="Output mode (default: data)")
    ap.add_argument("--input-file",
                    help="Read from a file instead of running sas2ircu (testing)")
    args = ap.parse_args()

    if args.input_file:
        with open(args.input_file, "r") as f:
            text = f.read()
    else:
        text = run_sas2ircu(args.binary, args.controller)

    volumes = parse_volumes(text)
    disks = parse_disks(text)

    if args.mode == "data":
        print(json.dumps({"controller": args.controller, "volumes": volumes, "disks": disks}))
    elif args.mode == "discovery-volumes":
        data = [{"{#VOLID}": v["volume_id"], "{#RAIDLEVEL}": v["raid_level"]} for v in volumes]
        print(json.dumps({"data": data}))
    elif args.mode == "discovery-disks":
        data = [{
            "{#ENCLOSURE}": d["enclosure"],
            "{#SLOT}": d["slot"],
            "{#MODEL}": d["model"],
            "{#SERIAL}": d["serial"],
        } for d in disks]
        print(json.dumps({"data": data}))


if __name__ == "__main__":
    main()
