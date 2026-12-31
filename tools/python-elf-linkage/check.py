"""Inspect an authorized ELF binary's declared linkage without executing it."""

import argparse
from importlib.metadata import PackageNotFoundError, version
import io
import json
import os
from pathlib import Path
import stat


VERSION = "0.33"
MAX_BYTES = 16 * 1024 * 1024


def read_artifact(workspace, relative):
    target = workspace / relative
    parent = target.parent.resolve(strict=True)
    if relative.is_absolute() or not parent.is_relative_to(workspace):
        raise ValueError("Expected an ELF input within the approved workspace.")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(parent / target.name, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("Expected a regular ELF artifact no larger than 16 MiB.")
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("The ELF artifact grew beyond the byte limit.")
    return data


def inspect(data):
    from elftools.common.exceptions import ELFError
    from elftools.construct import ConstructError
    from elftools.elf.elffile import ELFFile

    needed, runpaths, interpreters = [], [], []
    dynamic_count = 0
    try:
        elf = ELFFile(io.BytesIO(data))
        if elf.header["e_type"] not in {"ET_EXEC", "ET_DYN"} or elf.num_segments() > 128 or elf.num_sections() > 4096:
            raise ValueError("Expected a bounded ELF executable or shared object.")
        for segment in elf.iter_segments():
            offset, size = segment["p_offset"], segment["p_filesz"]
            if offset + size > len(data):
                raise ValueError("An ELF segment extends beyond the file.")
            if segment["p_type"] == "PT_INTERP":
                if not 1 <= size <= 4096 or interpreters:
                    raise ValueError("Unexpected ELF interpreter segment.")
                interpreters.append(segment.get_interp_name())
            elif segment["p_type"] == "PT_DYNAMIC":
                dynamic_count += 1
                tag_bytes = elf.elfclass // 8
                entry_bytes = 2 * tag_bytes
                if dynamic_count > 1 or not 0 < size <= 4096 or size % entry_bytes:
                    raise ValueError("Unexpected ELF dynamic segment.")
                # A DT_NULL tag must occur inside the declared segment before library iteration.
                null_tag = bytes(tag_bytes)
                if not any(data[pos:pos + tag_bytes] == null_tag
                           for pos in range(offset, offset + size, entry_bytes)):
                    raise ValueError("ELF dynamic segment lacks a terminator.")
                for tag in segment.iter_tags():
                    kind = tag.entry.d_tag
                    if kind == "DT_NEEDED":
                        needed.append(tag.needed)
                    elif kind == "DT_RPATH":
                        runpaths.extend(tag.rpath.split(":"))
                    elif kind == "DT_RUNPATH":
                        runpaths.extend(tag.runpath.split(":"))
    except (ELFError, ConstructError, AssertionError, IndexError) as error:
        raise ValueError("ELF metadata could not be parsed.") from error
    return {"machine": elf.header["e_machine"], "needed": sorted(set(needed)),
            "runpaths": sorted(set(runpaths)), "interpreter": interpreters[0] if interpreters else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--machine", required=True, help="Expected machine such as EM_X86_64")
    parser.add_argument("--allow-needed", action="append", default=[], help="Allowed DT_NEEDED name; repeat for each name")
    parser.add_argument("--allow-runpath", action="append", default=[], help="Allowed RPATH/RUNPATH entry; repeat for each path")
    parser.add_argument("artifact", type=Path)
    args = parser.parse_args()
    try:
        if version("pyelftools") != VERSION:
            raise ValueError(f"Expected PyELFTools {VERSION}.")
        result = inspect(read_artifact(args.workspace.resolve(strict=True), args.artifact))
    except (OSError, ValueError, ImportError, PackageNotFoundError) as error:
        parser.error(str(error))
    extra_libraries = sorted(set(result["needed"]) - set(args.allow_needed))
    extra_paths = sorted(set(result["runpaths"]) - set(args.allow_runpath))
    matched = not (extra_libraries or extra_paths or result["machine"] != args.machine)
    print(json.dumps({"matched": matched, "version": VERSION, **result,
                      "unexpected_libraries": extra_libraries, "unexpected_paths": extra_paths}, sort_keys=True))
    return 0 if matched else 1


if __name__ == "__main__":
    raise SystemExit(main())
