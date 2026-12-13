from pathlib import Path

from opendirector_backend.infrastructure.files.paths import LinuxApplicationPaths


def test_xdg_paths_and_relative_environment_fallback(tmp_path):
    provider = LinuxApplicationPaths(tmp_path, {"XDG_DATA_HOME": "relative/not/valid", "XDG_CONFIG_HOME": str(tmp_path / "settings"),
        "XDG_RUNTIME_DIR": str(tmp_path / "runtime")})
    paths = provider.application_paths()
    assert paths.data == tmp_path / ".local/share/opendirector"
    assert paths.config == tmp_path / "settings/opendirector"
    assert paths.runtime == tmp_path / "runtime/opendirector"
    assert not paths.data.exists()  # Inspecting paths must not initialize projects.


def test_default_paths_do_not_require_a_source_checkout(tmp_path):
    paths = LinuxApplicationPaths(tmp_path, {}).application_paths()
    assert paths.runtime == tmp_path / ".cache/opendirector/run"
    assert all(path.is_absolute() for path in [paths.data, paths.config, paths.cache, paths.runtime])
