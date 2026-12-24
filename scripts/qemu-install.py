#!/usr/bin/env python3
"""Run a full offline ArchOS installation in QEMU and boot the installed disk."""

from __future__ import annotations

import argparse
import base64
import importlib.util
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# qemu-smoke.py uses a hyphen in its filename, so load it explicitly rather
# than relying on a regular module import.
_smoke_spec = importlib.util.spec_from_file_location(
    "qemu_smoke", Path(__file__).with_name("qemu-smoke.py")
)
if _smoke_spec is None or _smoke_spec.loader is None:
    raise ImportError("could not load qemu-smoke.py")
qemu_smoke = importlib.util.module_from_spec(_smoke_spec)
sys.modules["qemu_smoke"] = qemu_smoke
_smoke_spec.loader.exec_module(qemu_smoke)

OVMF_CODE = qemu_smoke.OVMF_CODE
OVMF_VARS = qemu_smoke.OVMF_VARS
SerialConsole = qemu_smoke.SerialConsole
connect_serial = qemu_smoke.connect_serial
kvm_usable = qemu_smoke.kvm_usable
print_tail = qemu_smoke.print_tail


def transfer_and_run(
    console: SerialConsole,
    script_path: Path,
    command: str,
    timeout: float,
    description: str,
) -> int:
    encoded = base64.b64encode(script_path.read_bytes()).decode("ascii")
    console.send(b"cat >/tmp/archos-test-payload.b64 <<'__ARCHOS_PAYLOAD_EOF__'\r")
    for start in range(0, len(encoded), 256):
        console.send(encoded[start : start + 256].encode("ascii") + b"\r")
        time.sleep(0.02)
    console.send(b"__ARCHOS_PAYLOAD_EOF__\r")
    time.sleep(0.2)
    console.send(
        (
            "base64 -d /tmp/archos-test-payload.b64 >/tmp/archos-test-payload.sh && "
            + command
            + "; rc=$?; printf '__ARCHOS_TEST_RC_%s__\\n' \"$rc\"\r"
        ).encode("ascii")
    )
    match = console.wait_for(rb"__ARCHOS_TEST_RC_(\d+)__", timeout, description)
    return int(match.group(1))


def vm_command(
    qemu: str,
    disk_image: Path,
    iso: Path | None,
    firmware: str,
    serial_socket: Path,
    tmpdir: Path,
    use_kvm: bool,
) -> list[str]:
    machine = "q35,smm=on" if firmware == "uefi" else "q35"
    command = [
        qemu,
        "-name",
        "archos-install-test",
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
        "order=c,menu=off" if iso is None else "order=d,menu=off",
        "-monitor",
        "none",
        "-serial",
        f"unix:{serial_socket},server=on,wait=on",
        "-device",
        "virtio-scsi-pci,id=scsi0",
        "-drive",
        f"id=disk0,if=none,format=raw,file={disk_image}",
        "-device",
        "virtio-blk-pci,drive=disk0",
        "-accel",
        "kvm" if use_kvm else "tcg,thread=multi",
    ]
    if iso is not None:
        command.extend(
            [
                "-drive",
                f"id=cdrom0,if=none,format=raw,media=cdrom,read-only=on,file={iso}",
                "-device",
                "scsi-cd,bus=scsi0.0,drive=cdrom0",
            ]
        )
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


def wait_for_shell(console: SerialConsole, prompt_timeout: float) -> None:
    console.wait_for(
        rb"login:\s*",
        prompt_timeout,
        "login prompt",
    )


def login(
    console: SerialConsole,
    username: str,
    password: str,
    prompt_timeout: float,
) -> None:
    wait_for_shell(console, prompt_timeout)
    console.send(username.encode() + b"\r")
    console.wait_for(rb"Password:\s*", 30, "password prompt")
    console.send(password.encode() + b"\r")
    console.wait_for(
        rb"\[[^\]\r\n]*\][#$] ",
        60,
        "shell prompt",
    )
    console.send(b"stty -echo; printf '__ARCHOS_%s__\\n' READY\r")
    console.wait_for(rb"__ARCHOS_READY__", 60, "shell ready marker")


def run_guest(
    command: list[str],
    serial_log: Path,
    stderr_log: Path,
    action,
) -> int:
    stderr_file = stderr_log.open("wb")
    proc: subprocess.Popen[bytes] | None = None
    console: SerialConsole | None = None
    try:
        proc = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=stderr_file,
        )
        serial_arg = command[command.index("-serial") + 1]
        serial_socket = Path(serial_arg.removeprefix("unix:").split(",", 1)[0])
        console = SerialConsole(
            connect_serial(serial_socket, proc),
            proc,
            serial_log,
        )
        return action(console, proc)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso", type=Path, required=True)
    parser.add_argument("--firmware", choices=("bios", "uefi"), required=True)
    parser.add_argument("--disk-image", type=Path, required=True)
    parser.add_argument("--install-config", type=Path, required=True)
    parser.add_argument("--prepare-script", type=Path, default=None)
    parser.add_argument("--check-script", type=Path, required=True)
    parser.add_argument("--check-env", action="append", default=[])
    parser.add_argument("--flavor", choices=("xfce", "cinnamon"), required=True)
    parser.add_argument("--username", default="archostest")
    parser.add_argument("--password", default="archostest")
    parser.add_argument("--luks-password", default="")
    parser.add_argument("--log-dir", type=Path, default=Path("out"))
    parser.add_argument("--install-timeout", type=float, default=1200)
    parser.add_argument("--boot-timeout", type=float, default=600)
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    iso = args.iso.resolve()
    disk = args.disk_image.resolve()
    install_config = args.install_config.resolve()
    check_script = args.check_script.resolve()
    prepare_script = args.prepare_script.resolve() if args.prepare_script else None
    required_paths = [iso, disk, install_config, check_script]
    if prepare_script is not None:
        required_paths.append(prepare_script)
    for path in required_paths:
        if not path.is_file():
            print(f"ERROR: missing file: {path}", file=sys.stderr)
            return 1

    check_env: list[tuple[str, str]] = []
    for item in args.check_env:
        if "=" not in item:
            print(f"ERROR: --check-env expects KEY=VALUE, got: {item}", file=sys.stderr)
            return 1
        key, value = item.split("=", 1)
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key):
            print(f"ERROR: invalid --check-env key: {key}", file=sys.stderr)
            return 1
        check_env.append((key, value))

    qemu = shutil.which("qemu-system-x86_64")
    if qemu is None:
        print("ERROR: qemu-system-x86_64 is not installed", file=sys.stderr)
        return 1

    args.log_dir.mkdir(parents=True, exist_ok=True)
    use_kvm = kvm_usable(qemu)
    accel = "KVM" if use_kvm else "TCG"
    print(f"=== Offline installation test ({args.flavor}, {args.firmware}, {accel}) ===", flush=True)

    install_log = args.log_dir / f"install-{args.flavor}-{args.firmware}.log"
    install_stderr = args.log_dir / f"install-{args.flavor}-{args.firmware}.stderr.log"
    boot_log = args.log_dir / f"installed-{args.flavor}-{args.firmware}.log"
    boot_stderr = args.log_dir / f"installed-{args.flavor}-{args.firmware}.stderr.log"

    with tempfile.TemporaryDirectory(prefix="archos-install-qemu-") as tmp:
        tmpdir = Path(tmp)

        def do_install(console: SerialConsole, proc: subprocess.Popen[bytes]) -> int:
            login(console, "archos", "archos", args.boot_timeout)
            if prepare_script is not None:
                prepare_rc = transfer_and_run(
                    console,
                    prepare_script,
                    "sudo -n bash /tmp/archos-test-payload.sh",
                    180,
                    "pre-install disk preparation result",
                )
                if prepare_rc != 0:
                    print(
                        f"ERROR: pre-install disk preparation failed with status {prepare_rc}",
                        file=sys.stderr,
                    )
                    print(f"Serial log: {install_log}", file=sys.stderr)
                    return 1
            config_text = base64.b64encode(install_config.read_bytes()).decode("ascii")
            console.send(b"cat >/tmp/archos-install.b64 <<'__ARCHOS_CFG_EOF__'\r")
            for start in range(0, len(config_text), 256):
                console.send(config_text[start : start + 256].encode("ascii") + b"\r")
                time.sleep(0.02)
            console.send(b"__ARCHOS_CFG_EOF__\r")
            time.sleep(0.2)
            console.send(
                b"base64 -d /tmp/archos-install.b64 >/tmp/archos-install.conf && "
                b"sudo /usr/local/bin/archos-install --config /tmp/archos-install.conf; "
                b"rc=$?; printf '__ARCHOS_INSTALL_RC_%s__\\n' \"$rc\"\r"
            )
            match = console.wait_for(
                rb"__ARCHOS_INSTALL_RC_(\d+)__",
                args.install_timeout,
                "offline installation result",
            )
            rc = int(match.group(1))
            if rc != 0:
                console.send(
                    b"printf '__ARCHOS_INSTALL_LOG_BEGIN__\\n'; "
                    b"sudo -n cat /var/log/archos-install.log; "
                    b"printf '\\n__ARCHOS_INSTALL_LOG_END__\\n'\r"
                )
                try:
                    console.wait_for(
                        rb"__ARCHOS_INSTALL_LOG_END__", 30, "installer log output"
                    )
                except (TimeoutError, RuntimeError):
                    pass
                output = console.text()
                begin = output.rfind("__ARCHOS_INSTALL_LOG_BEGIN__")
                end = output.rfind("__ARCHOS_INSTALL_LOG_END__")
                if begin >= 0 and end > begin:
                    print(output[begin:end], file=sys.stderr)
                print(f"ERROR: offline installation failed with status {rc}", file=sys.stderr)
                print(f"Serial log: {install_log}", file=sys.stderr)
                return 1
            print("Offline installation completed; powering off guest.", flush=True)
            console.send(b"sudo -n sync; sudo -n poweroff\r")
            try:
                proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                pass
            return 0

        install_cmd = vm_command(
            qemu, disk, iso, args.firmware, tmpdir / "install.sock", tmpdir, use_kvm
        )
        if run_guest(install_cmd, install_log, install_stderr, do_install) != 0:
            return 1

        def do_boot(console: SerialConsole, proc: subprocess.Popen[bytes]) -> int:
            # Wait for either the LUKS passphrase prompt or the normal login prompt.
            while True:
                match = console.wait_for(
                    rb"(passphrase for [^\r\n]*:|login:\s*)",
                    args.boot_timeout,
                    "LUKS passphrase or login prompt",
                )
                if b"passphrase" in match.group(0):
                    if not args.luks_password:
                        print("ERROR: LUKS passphrase prompt with no passphrase", file=sys.stderr)
                        return 1
                    console.send(args.luks_password.encode() + b"\r")
                    continue
                break

            user = args.username
            password = args.password
            console.send(user.encode() + b"\r")
            console.wait_for(rb"Password:\s*", 30, "installed user password prompt")
            console.send(password.encode() + b"\r")
            console.wait_for(rb"\[[^\]\r\n]*\][#$] ", 60, "installed shell prompt")
            console.send(b"stty -echo; printf '__ARCHOS_%s__\\n' READY\r")
            console.wait_for(rb"__ARCHOS_READY__", 60, "installed shell ready marker")

            env_parts = [
                f"ARCHOS_TEST_USER={shlex.quote(user)}",
                f"ARCHOS_TEST_PASSWORD={shlex.quote(password)}",
                f"ARCHOS_TEST_FLAVOR={shlex.quote(args.flavor)}",
                f"ARCHOS_TEST_LUKS={shlex.quote('1' if args.luks_password else '0')}",
            ]
            for key, value in check_env:
                env_parts.append(f"{key}={shlex.quote(value)}")
            env = " ".join(env_parts) + " "
            rc = transfer_and_run(
                console,
                check_script,
                f"{env}bash /tmp/archos-test-payload.sh",
                args.boot_timeout,
                "installed system check result",
            )
            for line in console.text().splitlines():
                if line.startswith("CHECK "):
                    print(line)
            if rc != 0:
                print(f"ERROR: installed system checks failed with status {rc}", file=sys.stderr)
                print(f"Serial log: {boot_log}", file=sys.stderr)
                return 1
            print(f"Installed system checks passed ({args.flavor}, {args.firmware}).")
            console.send(
                f"printf '%s\\n' '{password}' | sudo -S -p '' poweroff\r".encode()
            )
            try:
                proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                pass
            return 0

        boot_cmd = vm_command(
            qemu, disk, None, args.firmware, tmpdir / "boot.sock", tmpdir, use_kvm
        )
        return run_guest(boot_cmd, boot_log, boot_stderr, do_boot)


if __name__ == "__main__":
    raise SystemExit(main())
