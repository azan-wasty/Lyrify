import pytest

from src.version import APP_VERSION
from tools.generate_version_info import version_info_text


def test_windows_version_resource_uses_product_version():
    resource = version_info_text(APP_VERSION)
    parts = tuple(int(part) for part in APP_VERSION.split("."))
    expected_file_version = parts + (0,) * (4 - len(parts))
    assert f"StringStruct('FileVersion', '{APP_VERSION}')" in resource
    assert f"StringStruct('ProductVersion', '{APP_VERSION}')" in resource
    assert "StringStruct('ProductName', 'Lyrify')" in resource
    assert f"filevers={expected_file_version!r}" in resource


def test_windows_version_resource_rejects_non_numeric_versions():
    with pytest.raises(ValueError):
        version_info_text("1.2-beta")
