"""Provision device credentials without putting bearer tokens on the command line."""

import argparse
import ctypes
import hashlib
import json
import re
import secrets
import sys
from ctypes import wintypes
from getpass import getpass
from pathlib import Path


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def dpapi(data, *, protect):
    if sys.platform != "win32":
        raise OSError("Device token storage requires Windows DPAPI")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    transform = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    transform.argtypes = [
        ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob),
    ]
    transform.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    buffer = ctypes.create_string_buffer(data)
    source = DataBlob(len(data), ctypes.addressof(buffer))
    target = DataBlob()
    try:
        if not transform(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.memset(source.data, 0, source.size)
        if target.data:
            ctypes.memset(target.data, 0, target.size)
            kernel32.LocalFree(target.data)


def token_bytes(token):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", token):
        raise ValueError("Expected a URL-safe device token of 43–128 characters")
    return token.encode("ascii")


def save_token(path, token):
    protected = dpapi(token_bytes(token), protect=True)
    with Path(path).open("xb") as file:
        file.write(protected)


def load_token(path):
    token = dpapi(Path(path).read_bytes(), protect=False).decode("ascii")
    token_bytes(token)
    return token


def load_device_hashes(path):
    devices = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(devices, dict) or any(
        not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", device)
        or not isinstance(digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", digest)
        for device, digest in devices.items()
    ):
        raise ValueError("Invalid device hash file")
    if len(set(devices.values())) != len(devices):
        raise ValueError("Device hashes must be unique")
    return devices


def save_device_hash(path, device, token):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", device):
        raise ValueError("Invalid device identifier")
    digest = hashlib.sha256(token_bytes(token)).hexdigest()
    with Path(path).open("x", encoding="utf-8") as file:
        json.dump({device: digest}, file)
        file.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate-local")
    generate.add_argument("device")
    generate.add_argument("token_file", type=Path)
    generate.add_argument("hash_file", type=Path)
    commands.add_parser("import-token").add_argument("token_file", type=Path)
    record = commands.add_parser("record-hash")
    record.add_argument("device")
    record.add_argument("hash_file", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "generate-local":
            token = secrets.token_urlsafe(32)
            save_token(args.token_file, token)
            try:
                save_device_hash(args.hash_file, args.device, token)
            except (OSError, ValueError):
                args.token_file.unlink()
                raise
        else:
            if not sys.stdin.isatty():
                parser.error("An interactive terminal is required for token input")
            token = getpass("Device token: ")
            if args.command == "import-token":
                save_token(args.token_file, token)
            else:
                save_device_hash(args.hash_file, args.device, token)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
