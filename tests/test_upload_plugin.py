"""Uploads over HTTP: staging, size limits, cleanup, and installing into ``data/``."""
from __future__ import annotations

import os
import subprocess
import time
import urllib.parse

import tornado.gen
import tornado.testing

import dashboard.upload_plugin as upload_plugin
from tests.test_server_support import ServerTestCase

MIB = 1024 * 1024
PREVIEW_OK = subprocess.CompletedProcess(
    args=[],
    returncode=0,
    stdout='Generated (PNG): state/figures/fig-demo.png\n{"status": "ok", "field": "Vm", "fields": ["Vm", "p"]}\n',
    stderr="",
)


class UploadTestCase(ServerTestCase):
    preview_result = PREVIEW_OK

    def get_app(self):
        self.preview_calls = []

        def render_preview(case_path, fig_id, decimate, **options):
            self.preview_calls.append((case_path, fig_id, decimate, options))
            if isinstance(self.preview_result, Exception):
                raise self.preview_result
            return self.preview_result

        self.render_preview = render_preview
        return super().get_app()

    @property
    def staging(self):
        return self.root / "state" / "upload_tmp"

    def upload(self, upload_id, rel_path, body=b"fixture", **headers):
        return self.request(
            "POST",
            "/upload/file",
            body=body,
            headers={
                "X-Upload-Id": upload_id,
                "X-Rel-Path": urllib.parse.quote(rel_path),
                "Content-Type": "application/octet-stream",
                **headers,
            },
            timeout=120,
        )

    def finish(self, upload_id, **fields):
        return self.post("/upload/finish", {"upload_id": upload_id, **fields})

    def staged_files(self):
        return sorted(
            path.relative_to(self.staging).as_posix() for path in self.staging.rglob("*") if path.is_file()
        ) if self.staging.exists() else []


class UploadFileTest(UploadTestCase):
    def test_file_is_staged_under_its_upload_id(self):
        response = self.upload("drop_1234", "case/system/controlDict", b"FoamFile {}")
        assert response.code == 200
        assert self.data(response) == {"status": "ok", "bytes": 11}
        assert (self.staging / "drop_1234" / "case/system/controlDict").read_bytes() == b"FoamFile {}"

    def test_browser_file_bodies_of_any_media_type_are_accepted(self):
        for media_type in ("text/csv", "application/octet-stream", ""):
            with self.subTest(media_type=media_type):
                response = self.upload("drop_1234", "table.csv", b"a,b\n", **{"Content-Type": media_type})
                assert response.code == 200

    def test_bad_requests_stage_nothing(self):
        cases = [
            ("", "a.csv"),
            ("drop_1234", ""),
            ("ab", "a.csv"),
            ("../../etc", "a.csv"),
            ("drop_1234", "../escape.csv"),
            ("drop_1234", "a/../../escape.csv"),
            ("drop_1234", "/etc/passwd.txt"),
            ("drop_1234", "C:/windows.txt"),
            ("drop_1234", "back\\slash.csv"),
            ("drop_1234", "malware.exe"),
            ("drop_1234", "script.py"),
        ]
        for upload_id, rel_path in cases:
            with self.subTest(upload_id=upload_id, rel_path=rel_path):
                assert self.upload(upload_id, rel_path).code == 400
        assert self.staged_files() == []
        assert not (self.root.parent / "escape.csv").exists()

    def test_encoded_traversal_is_rejected(self):
        response = self.request("POST", "/upload/file", body=b"x", headers={
            "X-Upload-Id": "drop_1234", "X-Rel-Path": "%2e%2e%2fescape.csv",
        })
        assert response.code == 400
        assert self.staged_files() == []


class UploadLimitTest(UploadTestCase):
    def settings_kwargs(self):
        return {"max_upload_bytes": 120 * MIB}

    def test_upload_larger_than_tornados_default_cap_succeeds(self):
        """Tornado refuses bodies over 100 MB unless the route raises the cap."""
        size = 101 * MIB
        response = self.upload("drop_big1", "big.vtu", bytes(size))
        assert response.code == 200, response.body[:200]
        assert self.data(response)["bytes"] == size
        assert (self.staging / "drop_big1" / "big.vtu").stat().st_size == size


class UploadOverLimitTest(UploadTestCase):
    def settings_kwargs(self):
        return {"max_upload_bytes": 1 * MIB}

    def test_upload_over_the_configured_cap_fails_cleanly(self):
        response = self.upload("drop_over", "case/big.vtu", bytes(2 * MIB))
        assert response.code == 413
        assert "1 MB" in self.data(response)["error"]
        assert self.staged_files() == []
        assert not (self.staging / "drop_over").exists()

    def test_upload_at_the_cap_is_accepted(self):
        assert self.upload("drop_edge", "edge.vtu", bytes(1 * MIB)).code == 200

    def test_other_staged_files_survive_a_rejected_one(self):
        assert self.upload("drop_mix", "case/ok.vtu", b"ok").code == 200
        assert self.upload("drop_mix", "case/big.vtu", bytes(2 * MIB)).code == 413
        assert self.staged_files() == ["drop_mix/case/ok.vtu"]

    @tornado.testing.gen_test
    async def test_chunked_upload_over_the_cap_leaves_no_partial_file(self):
        """Without Content-Length the overflow is only seen mid-stream."""
        sent = 0

        async def producer(write):
            nonlocal sent
            for _ in range(48):
                try:
                    await write(bytes(64 * 1024))
                except Exception:
                    return
                sent += 64 * 1024

        response = await self.http_client.fetch(
            self.get_url("/upload/file"),
            method="POST",
            body_producer=producer,
            headers={"X-Upload-Id": "drop_chunk", "X-Rel-Path": "big.vtu"},
            raise_error=False,
        )
        assert response.code == 413
        for _ in range(100):
            if self.staged_files() == []:
                break
            await tornado.gen.sleep(0.02)
        assert self.staged_files() == []

    @tornado.testing.gen_test
    async def test_aborted_upload_leaves_no_partial_file(self):
        from tornado.iostream import IOStream
        import socket

        stream = IOStream(socket.socket())
        await stream.connect(("127.0.0.1", self.get_http_port()))
        await stream.write(
            b"POST /upload/file HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Upload-Id: drop_abort\r\n"
            b"X-Rel-Path: part.vtu\r\nContent-Length: 500000\r\n\r\n" + bytes(1000)
        )
        for _ in range(100):
            if self.staged_files():
                break
            await tornado.gen.sleep(0.02)
        # Still arriving: held under a temporary name beside its destination.
        (receiving,) = self.staged_files()
        assert receiving.startswith("drop_abort/part.vtu.") and receiving != "drop_abort/part.vtu"
        stream.close()
        for _ in range(100):
            if not self.staged_files():
                break
            await tornado.gen.sleep(0.02)
        assert self.staged_files() == []


class FinishFileModeTest(UploadTestCase):
    def test_files_are_copied_into_data_and_staging_is_removed(self):
        self.upload("drop_file", "table.csv", b"a,b\n1,2\n")
        response = self.finish("drop_file", mode="file")
        assert response.code == 200
        assert self.data(response) == {
            "status": "ok",
            "shortcode": "{{< include data/table.csv >}}",
            "files": ["data/table.csv"],
        }
        installed = self.root / "data" / "table.csv"
        assert installed.read_bytes() == b"a,b\n1,2\n" and not installed.is_symlink()
        assert not (self.staging / "drop_file").exists()

    def test_existing_data_is_not_overwritten_without_replace(self):
        self.write("data/table.csv", "ORIGINAL")
        self.upload("drop_file", "table.csv", b"NEW")

        response = self.finish("drop_file", mode="file")
        assert response.code == 409
        assert self.data(response)["conflicts"] == ["table.csv"]
        assert (self.root / "data" / "table.csv").read_text() == "ORIGINAL"
        # The upload is kept so the client can confirm and retry.
        assert self.staged_files() == ["drop_file/table.csv"]

        response = self.finish("drop_file", mode="file", replace=True)
        assert response.code == 200
        assert (self.root / "data" / "table.csv").read_text() == "NEW"

    def test_two_uploaded_files_with_one_name_are_refused(self):
        self.upload("drop_dupe", "a/table.csv", b"A")
        self.upload("drop_dupe", "b/table.csv", b"B")
        response = self.finish("drop_dupe", mode="file")
        assert response.code == 400
        assert not (self.root / "data" / "table.csv").exists()

    def test_raw_h5_needs_an_xdmf_companion(self):
        self.upload("drop_h5", "fibers.h5")
        response = self.finish("drop_h5", mode="file")
        assert response.code == 400
        assert self.data(response)["error"].startswith("Generic .h5 uploads are not supported")

        self.upload("drop_xdmf", "fibers.xdmf")
        self.upload("drop_xdmf", "fibers.h5")
        response = self.finish("drop_xdmf", mode="file")
        assert response.code == 200
        assert self.data(response)["files"] == ["data/fibers.h5", "data/fibers.xdmf"]

    def test_finish_validates_its_arguments(self):
        assert self.finish("nope_1234", mode="file").code == 404
        assert self.finish("../x", mode="file").code == 400
        assert self.post("/upload/finish", {}).code == 400
        self.upload("drop_args", "a.csv")
        assert self.finish("drop_args", mode="zip").code == 400
        assert self.finish("drop_args", mode="file", replace="yes").code == 400


class FinishFigureModeTest(UploadTestCase):
    def settings_kwargs(self):
        return {"render_lock_wait_s": 0.05}

    def stage_case(self, upload_id="drop_case", name="demo", marker=b"NEW"):
        self.upload(upload_id, f"{name}/case.foam", b"")
        self.upload(upload_id, f"{name}/system/controlDict", marker)
        self.upload(upload_id, f"{name}/0/T", marker)

    def test_case_is_installed_previewed_and_described(self):
        self.stage_case()
        response = self.finish("drop_case")
        body = self.data(response)
        assert response.code == 200, body
        assert body["src"] == "data/demo/case.foam"
        assert body["fig_id"] == "fig-demo"
        assert body["shortcode"] == '{{< 4d-image src="data/demo/case.foam" field="Vm" id="fig-demo" fields="Vm,p" >}}'
        assert (self.root / "data/demo/system/controlDict").read_bytes() == b"NEW"
        assert (self.root / "data/demo/0/T").exists()
        assert not (self.staging / "drop_case").exists()

        case_path, fig_id, decimate, options = self.preview_calls[0]
        assert case_path == self.root / "data/demo/case.foam"
        assert (fig_id, decimate) == ("fig-demo", "auto")
        assert options["project_root"] == self.root

    def test_folder_without_a_foam_file_is_refused(self):
        self.upload("drop_vtu", "ref_block.vtu")
        response = self.finish("drop_vtu")
        assert response.code == 400
        assert "No .foam file was found" in self.data(response)["error"]

    def test_existing_case_is_not_deleted_without_replace(self):
        self.write("data/demo/case.foam", "")
        self.write("data/demo/100/T", "PRECIOUS RESULT")
        self.stage_case()

        response = self.finish("drop_case")
        assert response.code == 409
        assert self.data(response)["conflicts"] == ["demo"]
        assert (self.root / "data/demo/100/T").read_text() == "PRECIOUS RESULT"
        assert self.preview_calls == []

        response = self.finish("drop_case", replace=True)
        assert response.code == 200
        assert not (self.root / "data/demo/100").exists()
        assert (self.root / "data/demo/0/T").read_bytes() == b"NEW"

    def test_failed_preview_rolls_back_the_new_case_so_a_retry_works(self):
        self.preview_result = subprocess.CompletedProcess([], 1, "", "RuntimeError: no time steps")
        self.stage_case()
        response = self.finish("drop_case")
        assert response.code == 500
        assert "no time steps" in self.data(response)["error"]
        assert not (self.root / "data/demo").exists()

        self.preview_result = PREVIEW_OK
        self.stage_case("drop_again")
        assert self.finish("drop_again").code == 200

    def test_invalid_preview_status_and_timeout_are_errors(self):
        self.preview_result = subprocess.CompletedProcess([], 0, "not json\n", "")
        self.stage_case("drop_one")
        assert self.finish("drop_one").code == 500
        self.preview_result = subprocess.TimeoutExpired(cmd="render", timeout=300)
        self.stage_case("drop_two")
        response = self.finish("drop_two")
        assert response.code == 500
        assert "timed out" in self.data(response)["error"]

    @tornado.testing.gen_test
    async def test_busy_renderer_is_a_503_and_the_upload_can_be_retried(self):
        import json

        async def call(path, **kwargs):
            return await self.http_client.fetch(self.get_url(path), raise_error=False, **kwargs)

        async def finish():
            return await call(
                "/upload/finish", method="POST", body=json.dumps({"upload_id": "drop_busy"}),
                headers={"Content-Type": "application/json"},
            )

        await call("/upload/file", method="POST", body=b"", headers={
            "X-Upload-Id": "drop_busy", "X-Rel-Path": "busy/case.foam",
        })
        builds = self._app.settings["services"].builds
        await builds.lock.acquire()
        try:
            response = await finish()
        finally:
            builds.lock.release()
        assert response.code == 503
        assert not (self.root / "data/busy").exists()
        assert self.staged_files() == ["drop_busy/busy/case.foam"]

        assert (await finish()).code == 200
        assert (self.root / "data/busy/case.foam").exists()


class StaleStagingTest(UploadTestCase):
    def settings_kwargs(self):
        return {"upload_staging_max_age_s": 3600}

    def test_abandoned_staging_directories_are_swept_on_the_next_finish(self):
        self.upload("drop_old1", "old/a.csv")
        self.upload("drop_new1", "b.csv")
        old = self.staging / "drop_old1"
        two_hours_ago = time.time() - 7200
        for path in [*old.rglob("*"), old]:
            os.utime(path, (two_hours_ago, two_hours_ago))

        assert self.finish("drop_new1", mode="file").code == 200
        assert not old.exists()


def test_sweep_keeps_recent_and_removes_old(tmp_path):
    for name, age in (("fresh", 10), ("stale", 5000)):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "f.bin").write_bytes(b"x")
        stamp = time.time() - age
        os.utime(directory / "f.bin", (stamp, stamp))
        os.utime(directory, (stamp, stamp))
    assert upload_plugin.sweep_stale_uploads(tmp_path, max_age_s=3600) == ["stale"]
    assert [path.name for path in tmp_path.iterdir()] == ["fresh"]
    assert upload_plugin.sweep_stale_uploads(tmp_path / "missing", max_age_s=1) == []


def test_copy_case_data_copies_mesh_system_and_time_directories(tmp_path):
    case = tmp_path / "src" / "demo"
    (case / "system").mkdir(parents=True)
    (case / "system" / "controlDict").write_text("FoamFile {}")
    (case / "constant" / "polyMesh").mkdir(parents=True)
    (case / "constant" / "polyMesh" / "points").write_text("()")
    for step in ("0", "0.1"):
        (case / step).mkdir()
        (case / step / "T").write_text("dimensions [0 0 0 1 0 0 0];")
    (case / "processor0" / "0.1").mkdir(parents=True)
    (case / "processor0" / "0.1" / "T").write_text("x")
    (case / "notes").mkdir()
    foam = case / "case.foam"
    foam.write_text("")

    destination = tmp_path / "data"
    destination.mkdir()
    copied = upload_plugin.copy_case_data(foam, destination, [])

    root = destination / "demo"
    assert copied == root / "case.foam"
    assert (root / "system" / "controlDict").exists()
    assert (root / "constant" / "polyMesh" / "points").exists()
    assert (root / "0" / "T").exists() and (root / "0.1" / "T").exists()
    assert (root / "processor0" / "0.1" / "T").exists()
    assert not (root / "notes").exists()


def test_slugify_fig_id():
    assert upload_plugin._slugify_fig_id("Niederer Benchmark (v2)") == "fig-niederer-benchmark-v2"
    assert upload_plugin._slugify_fig_id("!!!") == "fig-case"


def test_generate_shortcode_lists_fields_only_when_there_are_several():
    several = upload_plugin.generate_shortcode(
        src="data/c/c.foam", field="Vm", fig_id="fig-c", time="mid", caption="", fields=["Vm", "p"]
    )
    single = upload_plugin.generate_shortcode(
        src="data/c/c.foam", field="Vm", fig_id="fig-c", time="3", caption=" A cap ", fields=["Vm"]
    )
    assert several == '{{< 4d-image src="data/c/c.foam" field="Vm" id="fig-c" fields="Vm,p" >}}'
    assert single == '{{< 4d-image src="data/c/c.foam" field="Vm" id="fig-c" time="3" caption="A cap" >}}'


def test_preview_subprocess_is_told_which_workspace_to_write_into(monkeypatch, tmp_path):
    """The preview script reads PROJECT_ROOT; inheriting the server's would write elsewhere."""
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"], captured["kwargs"] = command, kwargs
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setenv("PROJECT_ROOT", "/somewhere/else")
    monkeypatch.setenv("QUARTO_PROJECT_DIR", "/somewhere/else")

    upload_plugin._run_preview_subprocess(
        tmp_path / "case.foam", "fig-case", "auto", html_only=True, project_root=tmp_path
    )

    command = captured["command"]
    assert command[1].endswith("scripts/render_case_preview.py") and os.path.isfile(command[1])
    assert command[2:] == ["--case", str(tmp_path / "case.foam"), "--fig-id", "fig-case",
                           "--decimate", "auto", "--html-only"]
    env = captured["kwargs"]["env"]
    assert env["PROJECT_ROOT"] == str(tmp_path) and "QUARTO_PROJECT_DIR" not in env
    assert captured["kwargs"]["timeout"] == 300
