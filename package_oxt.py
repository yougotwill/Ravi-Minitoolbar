import argparse
import os
import re
import shutil
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

# Repo-only files that must never ship inside the extension.
EXCLUDED_FILES = {"NOTES.md"}
DESC_NS = "{http://openoffice.org/extensions/description/2006}"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Package the Mini Toolbar extension.")
    parser.add_argument("--release", action="store_true",
                        help="also build the versioned file and publish it to website/")
    args = parser.parse_args(argv)
    base = Path(__file__).resolve().parent
    src_dir = base / "mini_toolbar_extension"
    build_dir = base / "build"
    site_dir = base / "website"

    if args.release:
        result = release(src_dir, build_dir, site_dir)
        print(f"Released {result['version']}: {result['versioned']} -> {result['site']}")
        for warning in result["warnings"]:
            print(f"WARNING: {warning}")
    else:
        dev = package(src_dir, build_dir / "MiniToolbar.oxt")
        print(f"Built {dev}")
    print("Packaging completed successfully!")


def read_version(src_dir):
    """The extension version from description.xml (the single source of truth)."""
    node = ET.parse(Path(src_dir) / "description.xml").getroot().find(DESC_NS + "version")
    if node is None or not node.get("value"):
        raise ValueError("description.xml has no <desc:version value=...>")
    return node.get("value")


def release(src_dir, build_dir, site_dir):
    """Build build/MiniToolbar-<version>.oxt and publish it as the website download."""
    src_dir, build_dir, site_dir = Path(src_dir), Path(build_dir), Path(site_dir)
    version = read_version(src_dir)
    versioned = package(src_dir, build_dir / f"MiniToolbar-{version}.oxt")
    package(src_dir, build_dir / "MiniToolbar.oxt")
    published = site_dir / "MiniToolbar.oxt"
    temporary = published.with_suffix(".oxt.tmp")
    try:
        shutil.copyfile(versioned, temporary)
        os.replace(temporary, published)  # a failed copy keeps the previous download
    finally:
        if temporary.exists():
            temporary.unlink()
    warnings = []
    page = site_dir / "index.html"
    if page.is_file() and not re.search(r"MiniToolbar\.oxt\s+" + re.escape(version), page.read_text(encoding="utf-8")):
        warnings.append(f"website/index.html does not mention version {version}; update its download text")
    return {"version": version, "versioned": versioned, "site": published, "warnings": warnings}


def package(src_dir, dest_oxt):
    src_dir, dest_oxt = Path(src_dir), Path(dest_oxt)
    dest_oxt.parent.mkdir(parents=True, exist_ok=True)
    required = (
        "META-INF/manifest.xml",
        "description.xml",
        "Addons.xcu",
        "Commands.xcu",
        "Jobs.xcu",
        "ProtocolHandler.xcu",
        "pythonpath/MiniToolbarService.py",
        "pythonpath/MiniToolbarGeometry.py",
        "pythonpath/MiniToolbarVisuals.py",
        "pythonpath/MiniToolbarActions.py",
        "pythonpath/MiniToolbarFonts.py",
    )
    for name in required:
        if not (src_dir / name).is_file():
            raise FileNotFoundError(src_dir / name)
    fd, temporary = tempfile.mkstemp(suffix=".oxt.tmp", dir=dest_oxt.parent)
    os.close(fd)
    try:
        _write_archive(src_dir, temporary)
        with zipfile.ZipFile(temporary) as archive:
            if archive.testzip() is not None:
                raise ValueError("Invalid extension archive")
        os.replace(temporary, dest_oxt)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    return dest_oxt


def _write_archive(src_dir, dest_oxt):
    
    with zipfile.ZipFile(dest_oxt, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(src_dir):
            dirs[:] = sorted(directory for directory in dirs if directory not in ("__pycache__", ".pytest_cache"))
            for file in sorted(files):
                if file.endswith((".pyc", ".pyo")) or file in EXCLUDED_FILES:
                    continue
                abs_path = os.path.join(root, file)
                rel_path = os.path.relpath(abs_path, src_dir)
                
                # Force forward slashes for zip entries to comply with the ZIP standard
                # and prevent LibreOffice/ZipPackage from raising invalid name exceptions.
                zip_entry_name = rel_path.replace(os.sep, '/')
                
                zipf.write(abs_path, zip_entry_name)

if __name__ == "__main__":
    main()
