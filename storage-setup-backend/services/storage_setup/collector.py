"""Passive host file observation only: never run multipathd, rescan, or open a host socket."""
from __future__ import annotations
import argparse
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from .models import AgentReport


def now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class Collector:
    def __init__(self, sys_root="/host/sys", proc_root="/host/proc", initiator_file=None, max_processes=4096):
        self.sys = Path(sys_root).resolve()
        self.proc = Path(proc_root).resolve()
        self.initiator_file = Path(initiator_file) if initiator_file else None
        self.max_processes = max_processes

    @staticmethod
    def read(root, path, limit=256):
        # Host sysfs symlinks are permitted only within the mounted sys tree.
        path = path.resolve()
        if not path.is_relative_to(root):
            raise OSError("OutsideMountedRoot")
        with path.open("rb") as f:
            data = f.read(limit + 1)
        if len(data) > limit:
            raise OSError("OversizeObservation")
        return data.decode("ascii", errors="strict").strip()

    def fc(self):
        ports, partial = [], False
        root = self.sys / "class/fc_host"
        if not root.exists():
            return [], False  # No FC host observed, not a transport-success claim.
        try:
            with os.scandir(root) as entries:
                for entry in entries:
                    if not re.fullmatch(r"host[0-9]+", entry.name):
                        continue
                    if len(ports) >= 32:
                        partial = True
                        break
                    host = root / entry.name
                    try:
                        wwpn = self.read(self.sys, host / "port_name").lower().removeprefix("0x")
                        if not re.fullmatch(r"[0-9a-f]{16}", wwpn):
                            raise OSError("InvalidWWPN")
                        state = self.read(self.sys, host / "port_state")
                        port = {"host": entry.name, "portWWPN": wwpn,
                                "portState": state if state in ("Online", "Offline") else "Unknown"}
                        try:
                            wwnn = self.read(self.sys, host / "node_name").lower().removeprefix("0x")
                            if re.fullmatch(r"[0-9a-f]{16}", wwnn):
                                port["nodeWWNN"] = wwnn
                        except (OSError, UnicodeError):
                            partial = True
                        try:
                            port["speed"] = self.read(self.sys, host / "speed", 32)
                        except (OSError, UnicodeError):
                            partial = True
                        ports.append(port)
                    except (OSError, UnicodeError):
                        partial = True
        except OSError:
            partial = True
        return ports, partial

    def multipath_process(self):
        incomplete, seen = False, 0
        try:
            with os.scandir(self.proc) as entries:
                for entry in entries:
                    if not entry.name.isdigit():
                        continue
                    seen += 1
                    if seen > self.max_processes:
                        incomplete = True
                        break
                    try:
                        if self.read(self.proc, self.proc / entry.name / "comm", 64) == "multipathd":
                            return "Running"
                    except (OSError, UnicodeError):
                        # Process races/hidepid/permissions: absence cannot imply stopped.
                        incomplete = True
        except OSError:
            return "Unknown"
        # Empty proc may be a broken mount, not a trustworthy host process listing.
        return "Unknown" if incomplete or seen == 0 else "Stopped"

    def iscsi(self):
        result = {"initiatorState": "Unknown", "sessionsState": "Unknown"}
        names = []
        try:
            root = self.sys / "class/iscsi_host"
            if root.exists():
                with os.scandir(root) as entries:
                    for index, entry in enumerate(entries):
                        if index >= 32:
                            break
                        if re.fullmatch(r"host[0-9]+", entry.name):
                            try:
                                names.append(self.read(self.sys, root / entry.name / "initiatorname", 223))
                            except (OSError, UnicodeError):
                                pass
            if not names and self.initiator_file is not None:
                # The sample optionally mounts ONE read-only file, never the host /etc tree.
                with self.initiator_file.open("rb") as f:
                    data = f.read(4097)
                if len(data) <= 4096:
                    for line in data.decode("ascii").splitlines():
                        if line.startswith("InitiatorName="):
                            names.append(line.partition("=")[2].strip())
        except (OSError, UnicodeError):
            pass
        valid = sorted(set(n for n in names if len(n) <= 223 and re.fullmatch(r"(?:iqn\.|eui\.|naa\.)[A-Za-z0-9.:_-]+", n)))
        if len(valid) == 1:
            result.update(initiatorState="Observed", initiatorName=valid[0])
        # Multiple different initiators cannot be reduced to a trustworthy single identity.
        return result

    def collect(self):
        ports, partial = self.fc()
        process = self.multipath_process()
        body = {"observedAt": now(), "agentVersion": "0.2.0", "fcPorts": ports,
                "collectionState": "Partial" if partial or process == "Unknown" else "Complete",
                "multipath": {"serviceState": process}, "iscsi": self.iscsi()}
        try:
            boot = self.read(self.proc, self.proc / "sys/kernel/random/boot_id", 128)
            if re.fullmatch(r"[A-Za-z0-9-]+", boot):
                body["bootID"] = boot
        except (OSError, UnicodeError):
            body["collectionState"] = "Partial"
        if not self.sys.exists() and not self.proc.exists():
            body["collectionState"] = "Unavailable"
        # No WWID devices/path counts/CSI registration are fabricated from process state.
        return AgentReport.model_validate(body).model_dump(exclude_none=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sys-root", default="/host/sys")
    parser.add_argument("--proc-root", default="/host/proc")
    parser.add_argument("--initiator-file")
    parser.add_argument("--endpoint", help="HTTPS report ingestion URL; omit for local stdout collection")
    parser.add_argument("--token-file", default="/var/run/storage-agent/token")
    parser.add_argument("--ca-file", default="/var/run/storage-agent/ca.crt")
    parser.add_argument("--interval", type=int, default=30)
    args = parser.parse_args()
    if not 10 <= args.interval <= 300:
        parser.error("interval must be 10..300 seconds")
    if args.endpoint and (not args.endpoint.startswith("https://") or "@" in args.endpoint):
        parser.error("endpoint requires HTTPS without userinfo")
    collector = Collector(args.sys_root, args.proc_root, args.initiator_file)
    if not args.endpoint:
        print(json.dumps(collector.collect()))
        return
    import httpx
    import ssl
    # HTTPS transport only to BFF, not SAN or host multipath sockets; no redirects.
    ssl_context = ssl.create_default_context(cafile=args.ca_file)
    with httpx.Client(verify=ssl_context, timeout=15, follow_redirects=False, trust_env=False) as transport:
        while True:
            try:
                # Read projected token every time to honor rotation; never persist/log it.
                token = Path(args.token_file).read_text().strip()
                response = transport.post(args.endpoint, json=collector.collect(), headers={"Authorization": "Bearer " + token})
                print("report_http_status=" + str(response.status_code), flush=True)
            except Exception:
                print("report_transport_unavailable", flush=True)
            time.sleep(args.interval)


if __name__ == "__main__":
    main()
