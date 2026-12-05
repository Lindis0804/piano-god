import io
import json
import plistlib
import stat
import wave
import zipfile
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from piano_coach.analyzer import analyze_band
from piano_coach.archive import Limits
from piano_coach.cli import analyze_path
from piano_coach.errors import AnalysisError


def make_zip(entries):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return output.getvalue()


def bundle(extra=None):
    entries = {
        "Practice.band/Alternatives/000/ProjectData": b"#G\xc0\xab\x00Steinway Piano\x00",
        "Practice.band/Alternatives/000/MetaData.plist": plistlib.dumps(
            {
                "BeatsPerMinute": 72.5,
                "SongSignatureNumerator": 3,
                "SongSignatureDenominator": 4,
                "SongKey": "D",
                "SongGenderKey": "minor",
                "NumberOfTracks": 2,
                "SampleRate": 44100,
            },
            fmt=plistlib.FMT_BINARY,
        ),
    }
    entries.update(extra or {})
    return make_zip(entries)


def post(client, data, filename="Practice.band.zip", query=""):
    return client.post(
        "/midi/upload" + query,
        {
            "file": SimpleUploadedFile(filename, data, content_type="application/zip"),
        },
    )


def test_metadata_and_unknowns(client, analysis_log_path):
    response = post(client, bundle())
    assert response.status_code == 200
    data = response.json()
    assert json.loads(analysis_log_path.read_text(encoding="utf-8")) == data
    assert data["status"] == "partial"
    assert data["metrics"]["tempo_bpm"]["value"] == 72.5
    assert data["metrics"]["key"]["value"] == "D"
    assert data["metrics"]["track_count"]["source"].endswith(":NumberOfTracks")
    assert data["practice"]["duration_seconds"] is None
    assert data["practice"]["note_count"] is None
    assert data["project_data"]["region_names"] == []
    assert data["project_data"]["name_candidates"] == []


def test_log_keeps_latest_successful_analysis(client, analysis_log_path):
    post(client, bundle())
    response = post(client, bundle(), query="?include_candidates=true")
    latest = json.loads(analysis_log_path.read_text(encoding="utf-8"))
    assert latest == response.json()
    assert latest["project_data"]["name_candidates"]
    assert post(client, b"not a zip").status_code == 422
    assert json.loads(analysis_log_path.read_text(encoding="utf-8")) == latest


def test_log_write_failure_preserves_previous_result(client, analysis_log_path, monkeypatch):
    from piano_coach import result_log

    previous = post(client, bundle()).json()

    def fail_replace(*args):
        raise PermissionError("Cannot replace log")

    monkeypatch.setattr(result_log.os, "replace", fail_replace)
    response = post(client, bundle())
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "log_write_failed"
    assert json.loads(analysis_log_path.read_text(encoding="utf-8")) == previous
    assert list(analysis_log_path.parent.glob(".log-*.tmp")) == []


def test_candidates_are_not_song_names(client):
    response = post(client, bundle(), query="?include_candidates=true")
    data = response.json()
    assert data["project_data"]["name_candidates"][0]["text"] == "Steinway Piano"
    assert data["practice"]["song_names"] is None


def test_audio_header(client):
    audio = io.BytesIO()
    with wave.open(audio, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(b"\x00\x00" * 8000)
    data = post(
        client, bundle({"Practice.band/Media/Audio Files/take.wav": audio.getvalue()})
    ).json()
    assert data["audio_files"][0]["duration_seconds"] == 1
    assert data["audio_files"][0]["channels"] == 1
    assert data["audio_files"][0]["subtype"] == "PCM_16"
    assert data["practice"]["duration_seconds"] is None


def test_explicit_region_label_in_plist(client):
    # Synthetic plist only tests explicit-key extraction, NOT a real GarageBand region schema.
    data = make_zip(
        {
            "Song.band/projectData": plistlib.dumps(
                {
                    "objects": [{"regionName": "Diễm xưa — Điệp khúc"}, {"name": "Not a region"}],
                }
            )
        }
    )
    result = post(client, data).json()
    assert [x["name"] for x in result["project_data"]["region_names"]] == ["Diễm xưa — Điệp khúc"]


def test_alternatives_are_not_merged(client):
    extra = {
        "Practice.band/Alternatives/001/ProjectData": b"#G\xc0\xab",
        "Practice.band/Alternatives/001/MetaData.plist": plistlib.dumps({"BeatsPerMinute": 90}),
    }
    data = post(client, bundle(extra), query="?alternative=001").json()
    assert data["metrics"]["tempo_bpm"]["value"] == 90
    assert data["metrics"]["key"]["value"] is None
    assert post(client, bundle(), query="?alternative=999").status_code == 400


@pytest.mark.parametrize("name", ["../bad", "/absolute", "a/../../bad", "C:/bad", "a\\bad"])
def test_unsafe_paths(client, name):
    response = post(client, bundle({name: b"bad"}))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unsafe_archive"


def test_symlink(client):
    link = zipfile.ZipInfo("Practice.band/link")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    data = make_zip({"Practice.band/projectData": b"#G\xc0\xab", link: b"/etc/passwd"})
    assert post(client, data).json()["error"]["code"] == "unsafe_archive"


def test_multiple_projects(client):
    data = bundle({"Other.band/projectData": b"#G\xc0\xab"})
    assert post(client, data).json()["error"]["code"] == "multiple_projects"


def test_nonfinite_metadata_is_not_emitted(client):
    data = bundle(
        {
            "Practice.band/Alternatives/000/MetaData.plist": plistlib.dumps(
                {
                    "BeatsPerMinute": float("nan"),
                    "SampleRate": float("inf"),
                }
            )
        }
    )
    result = post(client, data)
    assert result.status_code == 200
    assert result.json()["metrics"]["tempo_bpm"]["value"] is None


def test_invalid_uploads(client):
    assert client.post("/midi/upload").status_code == 400
    assert client.get("/midi/upload").status_code == 405
    assert post(client, b"not a zip").status_code == 422
    assert post(client, bundle(), filename="song.mid").status_code == 415
    assert post(client, make_zip({"notes.txt": b"hello"})).status_code == 422
    assert post(client, bundle(), query="?include_candidates=maybe").status_code == 400
    assert (
        client.post("/midi/upload", data="{}", content_type="application/json").status_code == 415
    )


def test_upload_size_limit(client, settings):
    settings.MAX_UPLOAD_BYTES = 100
    response = post(client, bundle())  # exercises streaming upload handler, not just Content-Length
    assert response.status_code == 413


def test_expanded_size_limit():
    with pytest.raises(AnalysisError) as exc:
        analyze_band(io.BytesIO(bundle()), "Practice.band.zip", limits=Limits(expanded_bytes=100))
    assert exc.value.status == 413


def test_real_garageband_template_when_installed():
    root = Path("/Applications/GarageBand.app/Contents/Resources/Project Templates/NewProject")
    path = root / "01 Keyboard Collection.band"
    if not path.exists():
        pytest.skip("GarageBand template is not installed")
    expected = plistlib.loads((path / "Alternatives/000/MetaData.plist").read_bytes())
    result = analyze_path(path)
    assert result["metrics"]["tempo_bpm"]["value"] == expected["BeatsPerMinute"]
    assert result["metrics"]["track_count"]["value"] == expected["NumberOfTracks"]
    assert result["metrics"]["key"]["value"] == expected["SongKey"]
    assert result["project_data"]["format"] == "logic_binary"
