# Zabbix template for LSI/Avago/Broadcom RAID Controllers (sas2ircu / sas3ircu)

Monitoring of LSI/Avago/Broadcom SAS2/SAS3 RAID controllers running in IR mode (Integrated RAID) with Zabbix Agent 2 (active checks).

A small Python script parses the output of `sas2ircu <N> display` and returns JSON. Zabbix collects it once per interval into a master item, then uses low-level discovery and dependent items to track every RAID volume and every physical disk.

## Features

- Automatic discovery of RAID volumes and physical disks
- Volume and disk states stored as numbers, displayed as text through value maps
- Graded triggers: failed / degraded / rebuilding / unknown state, with dependencies to avoid duplicate alerts
- Disk replacement detection (serial number change in a slot)
- Inventory items: model, serial number, firmware, size
- Alert when the script stops returning data
- Everything tunable through user macros (controller index, intervals, discovery filters)
- Works with `sas3ircu` for SAS3 controllers (`--binary sas3ircu`)

## Repository contents

| File | Description |
|---|---|
| `sas2ircu_zabbix.py` | Parser script, outputs JSON for Zabbix |
| `template_raid_sas2ircu.yaml` | Zabbix template (export format 7.4) |

## Requirements

- Zabbix server/proxy 7.4 or later (the template uses the 7.4 export format)
- Zabbix Agent 2 configured for active checks
- Python 3.7 or later on the monitored host
- `sas2ircu` (or `sas3ircu`) installed on the host, in a directory listed in sudo's `secure_path` (e.g. `/usr/sbin`), or called with an absolute path via `--binary`
- Controller in IR mode. Controllers flashed in IT mode (HBA) expose no RAID volumes; only disks will be discovered.

## Installation

### 1. Deploy the script

```bash
install -D -o root -g root -m 0755 sas2ircu_zabbix.py /etc/zabbix/scripts/sas2ircu_zabbix.py
```

The script runs as root through sudo, so it must be owned by root and not writable by the `zabbix` user.

### 2. Allow the zabbix user to run it with sudo

`sas2ircu` needs root privileges. Create `/etc/sudoers.d/zabbix-sas2ircu` with `visudo -f /etc/sudoers.d/zabbix-sas2ircu`:

```
Defaults:zabbix !requiretty
zabbix ALL=(root) NOPASSWD: /etc/zabbix/scripts/sas2ircu_zabbix.py
```

### 3. Declare the UserParameters

Create `/etc/zabbix/zabbix_agent2.d/sas2ircu.conf`:

```
UserParameter=sas2ircu.get[*],sudo /etc/zabbix/scripts/sas2ircu_zabbix.py --controller $1 --mode data
UserParameter=sas2ircu.discovery.volumes[*],sudo /etc/zabbix/scripts/sas2ircu_zabbix.py --controller $1 --mode discovery-volumes
UserParameter=sas2ircu.discovery.disks[*],sudo /etc/zabbix/scripts/sas2ircu_zabbix.py --controller $1 --mode discovery-disks
```

For a SAS3 controller, add `--binary sas3ircu` to each line.

Make sure the agent loads this directory (`Include=/etc/zabbix/zabbix_agent2.d/*.conf` in `zabbix_agent2.conf`), then restart it:

```bash
systemctl restart zabbix-agent2
```

### 4. Import the template

In the Zabbix frontend: Data collection → Templates → Import, select `template_raid_sas2ircu.yaml`, then link the template `RAID sas2ircu by Zabbix Agent Active` to your hosts.

### 5. Check the timeout

`sas2ircu` can take several seconds to answer, more than the default 3 s timeout. If items become unsupported with a timeout error, raise the timeout for Zabbix agent (active) checks under Administration → General → Timeouts, or on the proxy if the host is monitored by one.

## Testing

Run the script as the agent would:

```bash
sudo -u zabbix sudo /etc/zabbix/scripts/sas2ircu_zabbix.py --controller 0 --mode data
sudo -u zabbix sudo /etc/zabbix/scripts/sas2ircu_zabbix.py --controller 0 --mode discovery-disks
```

Test the UserParameters through the agent:

```bash
zabbix_agent2 -t 'sas2ircu.discovery.volumes[0]'
```

Test the parser without hardware, from a saved `display` output:

```bash
sas2ircu 0 display > sample_output.txt     # on a machine with a controller
./sas2ircu_zabbix.py --mode data --input-file sample_output.txt
```

### Script output

`--mode data` (master item):

```json
{
  "controller": "0",
  "volumes": [
    {"volume_id": "322", "status_text": "Okay", "status_code": "OKY",
     "wwid": "...", "raid_level": "RAID1", "size_mb": "952720"}
  ],
  "disks": [
    {"enclosure": "1", "slot": "0", "sas_address": "...",
     "state_text": "Optimal", "state_code": "OPT",
     "size_mb": "953869", "size_sectors": "1953525168",
     "manufacturer": "ATA", "model": "...", "firmware": "...", "serial": "...",
     "guid": "...", "protocol": "SATA", "drive_type": "SATA_HDD"}
  ]
}
```

`--mode discovery-volumes` returns `{#VOLID}` and `{#RAIDLEVEL}`; `--mode discovery-disks` returns `{#ENCLOSURE}`, `{#SLOT}`, `{#MODEL}` and `{#SERIAL}`.

On error (binary not found, non-zero exit code, timeout), the script prints a JSON object with an `error` key and exits with code 1.

## Template details

### Macros

| Macro | Default | Description |
|---|---|---|
| `{$SAS2IRCU.CONTROLLER}` | `0` | Controller index, as shown by `sas2ircu LIST` |
| `{$SAS2IRCU.DATA.INTERVAL}` | `5m` | Polling interval of the master item |
| `{$SAS2IRCU.NODATA.TIMEOUT}` | `30m` | Delay without data before the "No data received" alert |
| `{$SAS2IRCU.LLD.INTERVAL}` | `1h` | Discovery interval for disks and volumes |
| `{$SAS2IRCU.LLD.LIFETIME}` | `7d` | How long items of disks/volumes no longer discovered are kept |
| `{$SAS2IRCU.DISK.MODEL.MATCHES}` | `.*` | Only disks whose model matches this regex are discovered |
| `{$SAS2IRCU.DISK.MODEL.NOT_MATCHES}` | `CHANGE_IF_NEEDED` | Disks whose model matches this regex are ignored |
| `{$SAS2IRCU.VOLUME.MATCHES}` | `.*` | Only volumes whose ID matches this regex are discovered |
| `{$SAS2IRCU.VOLUME.NOT_MATCHES}` | `CHANGE_IF_NEEDED` | Volumes whose ID matches this regex are ignored |

### Value maps

The state codes returned by sas2ircu are converted to numbers by a JavaScript preprocessing step. Any unhandled code is mapped to `10` (Unknown) so it raises an alert instead of going unnoticed. A disk or volume that disappears from the sas2ircu output is reported as Missing.

**sas2ircu disk state**

| Value | Code | State |
|---|---|---|
| 0 | OPT | Optimal |
| 1 | HSP | Hot spare |
| 2 | RDY | Ready |
| 3 | AVL | Available |
| 4 | SBY | Standby |
| 5 | RBLD | Rebuilding |
| 6 | OSY | Out of sync |
| 7 | DGD | Degraded |
| 8 | MIS | Missing |
| 9 | FLD | Failed |
| 10 | – | Unknown |

**sas2ircu volume state**

| Value | Code | State |
|---|---|---|
| 0 | OKY | Okay |
| 1 | ONL | Online |
| 2 | INIT | Initializing |
| 3 | DGD | Degraded |
| 4 | MIS | Missing |
| 5 | FLD | Failed |
| 6 | INA | Inactive |
| 10 | – | Unknown |

### Triggers

| Name | Severity |
|---|---|
| RAID controller: No data received | Warning |
| RAID volume: Volume failed or missing | Disaster |
| RAID volume: Volume degraded | High |
| RAID volume: Volume inactive | Average |
| RAID volume: Unknown volume status | Warning |
| RAID volume: Volume is initializing | Info |
| Disk: Disk failed or missing | High |
| Disk: Disk degraded or out of sync | Average |
| Disk: Unknown disk state | Warning |
| Disk: Disk is rebuilding | Info |
| Disk: Disk has been replaced | Info |

"Degraded" triggers depend on the matching "failed or missing" trigger, so only the most severe problem is shown.

## Multiple controllers

A template can only be linked once to a host. To monitor a second controller, clone the template (for example "RAID sas2ircu controller 1"), set `{$SAS2IRCU.CONTROLLER}` to `1` on the clone, and link both templates to the host.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `sudo: a terminal is required` / `sudo: a password is required` | sudoers entry missing, or path in sudoers differs from the one in the UserParameter |
| `{"error": "binary not found: sas2ircu"}` | `sas2ircu` not in sudo's `secure_path`; use `--binary /full/path/sas2ircu` |
| Items unsupported with a timeout | Agent check timeout too low (see Installation, step 5) |
| No volumes discovered | Controller in IT mode, or no IR volume configured |
| States shown as Unknown | sas2ircu returned a code not handled by the template; check the raw `Get data` item and extend the JavaScript mapping and value map |
