#!/usr/bin/env python3
"""Boot an ArchOS ISO in QEMU and run live smoke checks over the serial console."""

from __future__ import annotations

import argparse
import base64
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

OVMF_CODE = Path("/usr/share/edk2/x64/OVMF_CODE.secboot.4m.fd")
OVMF_VARS = Path("/usr/share/edk2/x64/OVMF_VARS.4m.fd")


class SerialConsole:
    def __init__(self, sock: socket.socket, proc: subprocess.Popen[bytes], log_file: Path) -> None:
        self.sock = sock
        self.proc = proc
        self.log = bytearray()
        self.pos = 0
        self.log_path = log_file
        self._file = log_file.open("wb")

    def close(self) -> None:
        try:
            self.sock.close()
        finally:
            self._file.close()

    def text(self) -> str:
        return self.log.decode("utf-8", errors="replace").replace("\r", "")

    def _read(self, timeout: float) -> bytes:
        ready, _, _ = select.select([self.sock], [], [], timeout)
        if not ready:
            return b""
        try:
            data = self.sock.recv(8192)
        except BlockingIOError:
            return b""
        if data:
            self.log.extend(data)
            self._file.write(data)
            self._file.flush()
        else:
            # The socket is closed; avoid spinning on a permanently readable fd.
            time.sleep(0.1)
        return data

    def send(self, data: bytes) -> None:
        self.sock.sendall(data)

    def wait_for(self, pattern: bytes, timeout: float, description: str) -> re.Match[bytes]:
        regex = re.compile(pattern, re.DOTALL)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self._read(0.5)
            match = regex.search(self.log, self.pos)
            if match:
                self.pos = match.end()
                return match
            if self.proc.poll() is not None:
                while self._read(0.1):
                    pass
                match = regex.search(self.log, self.pos)
                if match:
                    self.pos = match.end()
                    return match
                raise RuntimeError(
                    f"QEMU exited with status {self.proc.returncode} while waiting for {description}"
                )
        raise TimeoutError(f"timed out waiting for {description}")


def connect_serial(sock_path: Path, proc: subprocess.Popen[bytes]) -> socket.socket:
    deadline = time.monotonic() + 30
    while not sock_path.exists():
        if proc.poll() is not None:
            raise RuntimeError(f"QEMU exited with status {proc.returncode} before creating the serial socket")
        if time.monotonic() >= deadline:
            raise TimeoutError("QEMU did not create the serial socket")
        time.sleep(0.1)

    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    while True:
        try:
            sock.connect(str(sock_path))
            sock.setblocking(False)
            return sock
        except (FileNotFoundError, ConnectionRefusedError):
            if proc.poll() is not None:
                sock.close()
                raise RuntimeError(f"QEMU exited with status {proc.returncode} before the serial socket was ready")
            if time.monotonic() >= deadline:
                sock.close()
                raise TimeoutError("could not connect to the QEMU serial socket")
            time.sleep(0.1)


def print_tail(text: str, lines: int = 120) -> None:
    tail = text.splitlines()[-lines:]
    if tail:
        print("\n".join(tail), file=sys.stderr)


def kvm_usable(qemu: str) -> bool:
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        return False
    try:
        result = subprocess.run(
            [
                qemu,
                "-machine",
                "q35",
                "-accel",
                "kvm",
                "-display",
                "none",
                "-monitor",
                "none",
                "-serial",
                "none",
                "-nodefaults",
                "-S",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
    except subprocess.TimeoutExpired:
        # QEMU initialized KVM and then paused waiting to be stopped.
        return True
    return result.returncode == 0


def build_command(
    qemu: str,
    iso: Path,
    firmware: str,
    serial_socket: Path,
    tmpdir: Path,
    use_kvm: bool,
) -> list[str]:
    machine = "q35,smm=on" if firmware == "uefi" else "q35"
    command = [
        qemu,
        "-name",
        "archos-smoke-test",
        "-machine",
        machine,
        "-cpu",
        "host" if use_kvm else "max",
        "-smp",
        "2",
        "-m",
        "4096",
        "-display",
        "none",
        "-vga",
        "std",
        "-nic",
        "none",
        "-no-reboot",
        "-boot",
        "order=d,menu=off",
        "-monitor",
        "none",
        "-serial",
        f"unix:{serial_socket},server=on,wait=on",
        "-device",
        "virtio-scsi-pci,id=scsi0",
        "-drive",
        f"id=cdrom0,if=none,format=raw,media=cdrom,read-only=on,file={iso}",
        "-device",
        "scsi-cd,bus=scsi0.0,drive=cdrom0",
        "-accel",
        "kvm" if use_kvm else "tcg,thread=multi",
    ]

    if firmware == "uefi":
        if not OVMF_CODE.is_file() or not OVMF_VARS.is_file():
            raise FileNotFoundError(f"OVMF firmware not found: {OVMF_CODE} / {OVMF_VARS}")
        vars_copy = tmpdir / "OVMF_VARS.4m.fd"
        shutil.copyfile(OVMF_VARS, vars_copy)
        command.extend(
            [
                "-global",
                "driver=cfi.pflash01,property=secure,value=off",
                "-drive",
                f"if=pflash,format=raw,unit=0,file={OVMF_CODE},read-only=on",
                "-drive",
                f"if=pflash,format=raw,unit=1,file={vars_copy}",
            ]
        )
    return command


def run_live_test(args: argparse.Namespace) -> int:
    iso = args.iso.resolve()
    check_script = args.check_script.resolve()
    if not iso.is_file():
        raise FileNotFoundError(f"ISO not found: {iso}")
    if not check_script.is_file():
        raise FileNotFoundError(f"check script not found: {check_script}")

    qemu = shutil.which("qemu-system-x86_64")
    if not qemu:
        raise FileNotFoundError("qemu-system-x86_64 is not installed")

    args.log_dir.mkdir(parents=True, exist_ok=True)
    serial_log = args.log_dir / f"qemu-live-{args.firmware}.log"
    stderr_log = args.log_dir / f"qemu-live-{args.firmware}.stderr.log"

    use_kvm = kvm_usable(qemu)
    accelerator = "KVM" if use_kvm else "TCG"

    with tempfile.TemporaryDirectory(prefix="archos-qemu-") as temp_name:
        tmpdir = Path(temp_name)
        serial_socket = tmpdir / "serial.sock"
        command = build_command(qemu, iso, args.firmware, serial_socket, tmpdir, use_kvm)

        print(f"Booting {iso.name} ({args.firmware}, {accelerator}) with QEMU...", flush=True)
        console: SerialConsole | None = None
        proc: subprocess.Popen[bytes] | None = None
        stderr_file = stderr_log.open("wb")
        try:
            proc = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=stderr_file,
            )
            sock = connect_serial(serial_socket, proc)
            console = SerialConsole(sock, proc, serial_log)

            console.wait_for(rb"login:\s*", args.boot_timeout, "live login prompt")
            console.send(b"archos\r")
            console.wait_for(rb"Password:\s*", 30, "live password prompt")
            console.send(b"archos\r")
            console.wait_for(
                rb"\[archos@[^\]\r\n]*\][#$] ",
                60,
                "live user shell prompt",
            )
            console.send(b"stty -echo; printf '__ARCHOS_%s__\\n' READY\r")
            console.wait_for(rb"__ARCHOS_READY__", 60, "live user shell")

            # Keep each tty input line well below the 4096-byte canonical line
            # limit, and pace the transfer so the emulated UART can keep up.
            encoded = base64.b64encode(check_script.read_bytes()).decode("ascii")
            console.send(b"cat >/tmp/archos-live-check.b64 <<'__ARCHOS_CHECK_EOF__'\r")
            for start in range(0, len(encoded), 256):
                console.send(encoded[start : start + 256].encode("ascii") + b"\r")
                time.sleep(0.02)
            console.send(b"__ARCHOS_CHECK_EOF__\r")
            time.sleep(0.2)

            command_line = (
                "base64 -d /tmp/archos-live-check.b64 >/tmp/archos-live-check.sh "
                "&& bash /tmp/archos-live-check.sh; rc=$?; "
                "printf '__ARCHOS_CHECK_RC_%s__\\n' \"$rc\"\r"
            )
            console.send(command_line.encode("ascii"))
            match = console.wait_for(
                rb"__ARCHOS_CHECK_RC_(\d+)__",
                args.check_timeout,
                "live smoke-check result",
            )
            return_code = int(match.group(1))
            output = console.text()
            for line in output.splitlines():
                if line.startswith("CHECK "):
                    print(line)
            if return_code != 0:
                print(f"Live smoke checks failed with status {return_code}", file=sys.stderr)
                print(f"Serial log: {serial_log}", file=sys.stderr)
                return 1
            print(f"Live smoke checks passed ({args.firmware}). Serial log: {serial_log}")
            return 0
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            if console is not None:
                print_tail(console.text())
            elif serial_log.exists():
                print_tail(serial_log.read_text(errors="replace"))
            if stderr_log.exists():
                print("--- QEMU stderr ---", file=sys.stderr)
                print_tail(stderr_log.read_text(errors="replace"), 40)
            return 1
        finally:
            if console is not None:
                console.close()
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            stderr_file.close()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso", type=Path, required=True, help="ArchOS ISO to boot")
    parser.add_argument("--firmware", choices=("bios", "uefi"), required=True)
    parser.add_argument("--check-script", type=Path, required=True, help="script to run in the live session")
    parser.add_argument("--log-dir", type=Path, default=Path("out"), help="directory for QEMU serial logs")
    parser.add_argument("--boot-timeout", type=float, default=600, help="seconds to wait for the live login prompt")
    parser.add_argument("--check-timeout", type=float, default=600, help="seconds to wait for live checks to finish")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        return run_live_test(args)
    except (OSError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
