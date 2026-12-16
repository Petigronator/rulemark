# PyInstaller spec for the Windows desktop demo. Build with scripts/build_desktop.ps1.
# onedir (a folder, shipped as a zip), not onefile: starts faster, leaves no temp
# folders behind after a crash and trips antivirus programs less often.
import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent  # SPECPATH is provided by PyInstaller
sys.path.insert(0, str(ROOT))
from rulemark import __version__  # noqa: E402  single source of truth for the version

# Windows "Details" tab of Rulemark.exe. Unsigned builds with real version info are
# flagged by antivirus programs less often than anonymous ones.
parts = [int(p) for p in __version__.split(".")] + [0] * 4
vt = tuple(parts[:4])
VERSION_FILE = ROOT / "build" / "version_info.txt"
VERSION_FILE.parent.mkdir(exist_ok=True)
VERSION_FILE.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={vt}, prodvers={vt}, mask=0x3f, flags=0x0, OS=0x40004,
    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Rulemark (open-source demo)'),
      StringStruct('FileDescription', 'Rulemark demo (synthetic data)'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('InternalName', 'Rulemark'),
      StringStruct('LegalCopyright', 'MIT License'),
      StringStruct('OriginalFilename', 'Rulemark.exe'),
      StringStruct('ProductName', 'Rulemark'),
      StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""", encoding="utf-8")

a = Analysis(
    [str(ROOT / "rulemark" / "desktop.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "rulemark" / "static"), "rulemark/static")],
    # Never ship real-data or notification packages (decision 17, lesson 8), and
    # never ship a Qt/Tk toolkit pywebview might otherwise pick up.
    excludes=["yfinance", "curl_cffi", "telegram", "tests", "pytest", "_pytest",
              "PyQt5", "PyQt6", "PySide2", "PySide6", "tkinter", "IPython", "matplotlib",
              # the real-list downloader is personal mode only, so it and its web client stay out
              "rulemark.refdata_fetch", "httpx", "httpcore", "certifi",
              # AI voice: phonemizer and espeak-ng are GPL-3.0, the download is MIT (decision 34)
              "kokoro_onnx", "phonemizer", "espeakng_loader", "onnxruntime", "joblib", "cloudpickle",
              "dlinfo", "flatbuffers",
              # pandas imports these only for features the demo never uses (SQL, HTML tables)
              "sqlalchemy", "lxml", "bs4", "soupsieve", "setuptools", "_distutils_hack"],
    # NOT excluded on purpose: opentelemetry (FastAPI imports it at start-up; the
    # first build with it excluded crashed on launch).
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,  # onedir: binaries go into the COLLECT folder
    name="Rulemark",
    console=False,  # no black console window
    icon=str(ROOT / "packaging" / "rulemark.ico"),
    version=str(VERSION_FILE),
    upx=False,  # UPX-packed files look like malware to antivirus programs
)
coll = COLLECT(exe, a.binaries, a.datas, name="Rulemark", upx=False)
