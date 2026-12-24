from __future__ import annotations

import subprocess
from pathlib import Path

from app.locations import open_in_folder
from app.main import create_app


def test_windows_launcher_uses_fixed_arguments(tmp_path: Path):
    seen: list[list[str]] = []
    folder = tmp_path / "folder with spaces"
    folder.mkdir()

    def run(args, **kwargs):
        seen.append(args)
        return subprocess.CompletedProcess(args, 1, stdout="")

    assert open_in_folder(
        folder / "canción, [x].mp3",
        runner=run,
        system="Windows",
        wsl=False,
    )
    target = str(folder / "canción, [x].mp3")
    assert seen == [["explorer.exe", "/select,", target]]
    command_line = subprocess.list2cmdline(seen[0])
    assert f'/select, "{target}"' == command_line.split(" ", 1)[1]


def test_wsl_launcher_keeps_wslpath_checked_and_explorer_return_ignored(tmp_path: Path):
    seen: list[tuple[list[str], dict]] = []
    converted = r"C:\Users\usuario\Music\日本語, [demo].mp3"

    def run(args, **kwargs):
        seen.append((args, kwargs))
        if args[0] == "wslpath":
            return subprocess.CompletedProcess(args, 0, stdout=f"{converted}\n")
        return subprocess.CompletedProcess(args, 1)

    assert open_in_folder(
        tmp_path / "日本語, [demo].mp3",
        runner=run,
        system="Linux",
        wsl=True,
    )
    assert seen[0][0] == ["wslpath", "-w", str(tmp_path / "日本語, [demo].mp3")]
    assert seen[0][1]["check"] is True
    assert seen[1][0] == ["explorer.exe", "/select,", converted]
    assert "check" not in seen[1][1]


def test_location_endpoint_returns_path_when_launcher_fails(tmp_path: Path):
    music = tmp_path / "music"
    music.mkdir()
    file = music / "日本語, [demo].mp3"
    file.write_bytes(b"audio")
    seen: list[Path] = []

    def launcher(path: Path) -> bool:
        seen.append(path)
        return False

    app = create_app(
        dist_dir=None,
        data_dir=tmp_path / "data",
        local_dir=music,
        launcher=launcher,
    )
    from fastapi.testclient import TestClient

    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        listing = client.get("/api/local").json()
        ident = listing["files"][0]["id"]
        response = client.post("/api/locations/open", json={"kind": "local", "id": ident})

    assert response.status_code == 200
    assert response.json() == {"opened": False, "path": str(file)}
    assert seen == [file.resolve()]
