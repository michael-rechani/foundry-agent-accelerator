import hashlib
import io
import stat
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


RUNTIME_FILES = ("main.py", "demo_tools.py", "mcp_client.py", "router_context.py", "requirements.txt")
OPTIONAL_ARCHIVED_RUNTIME_FILES = frozenset({"mcp_client.py", "router_context.py"})
RUNTIME_DIRECTORY = Path(__file__).with_name("agent_runtime")


def runtime_package(directory=RUNTIME_DIRECTORY):
    directory = Path(directory)
    archived = directory.resolve() != RUNTIME_DIRECTORY.resolve()
    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for name in RUNTIME_FILES:
            path = directory / name
            if archived and name in OPTIONAL_ARCHIVED_RUNTIME_FILES and not path.exists():
                continue
            source = path.read_bytes()
            if len(source) > 65536:
                raise ValueError("A runtime source file exceeds 65536 bytes")
            info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            # Foundry's remote build requires the Unix regular-file type bit.
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, source)
    package = output.getvalue()
    return package, hashlib.sha256(package).hexdigest()
