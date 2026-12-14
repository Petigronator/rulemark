"""THIRD_PARTY_LICENSES.txt is built from what is really in the bundle."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "scripts" / "make_licenses.py"
spec = importlib.util.spec_from_file_location("make_licenses", SCRIPT)
make_licenses = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_licenses)


def test_module_names_map_to_installed_packages():
    dists = make_licenses.distributions_for({"fastapi", "uvicorn", "yaml_not_installed", "rulemark"})
    assert {"fastapi", "uvicorn"} <= dists
    assert "rulemark" not in dists  # our own code is covered by our own LICENSE


def test_licence_text_is_included_for_a_known_package():
    text = make_licenses.section_for("fastapi")
    assert text.startswith("fastapi ")
    assert "MIT" in text and "Permission is hereby granted" in text


def test_top_level_names_come_from_the_pyz_table_of_contents(tmp_path):
    toc = tmp_path / "PYZ-00.toc"
    toc.write_text("('PYZ-00.pyz', [('fastapi.routing', 'x', 'PYMODULE'), "
                   "('numpy.core', 'y', 'PYMODULE'), ('sys', 'z', 'BUILTIN')])", encoding="utf-8")
    assert make_licenses.top_level_names(toc) >= {"fastapi", "numpy", "sys"}
