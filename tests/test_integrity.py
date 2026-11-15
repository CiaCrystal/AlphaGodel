from alphagodel.core.integrity import build_manifest, verify, write_manifest


def test_manifest_detects_modification_and_new_files(tmp_path):
    root = tmp_path
    (root / "alphagodel" / "core").mkdir(parents=True)
    f = root / "alphagodel" / "core" / "a.py"
    f.write_text("x = 1\n")
    globs = ("alphagodel/core/*.py",)
    m = tmp_path / "M.json"
    write_manifest(m, root, globs)
    assert verify(m, root, globs) == []
    f.write_text("x = 2\n")
    assert verify(m, root, globs) == ["modified: alphagodel/core/a.py"]
    (root / "alphagodel" / "core" / "b.py").write_text("")
    assert "new unregistered file: alphagodel/core/b.py" in verify(m, root, globs)


def test_real_kernel_files_are_covered():
    m = build_manifest()
    assert "alphagodel/core/gate.py" in m and "alphagodel/tools/ic_tools.py" in m
