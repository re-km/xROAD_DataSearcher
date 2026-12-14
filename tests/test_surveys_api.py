import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import server
from projects_store import ProjectsStore
from surveys_store import SurveyConflictError, SurveysStore


def _record(**overrides):
    record = {
        "projectKey": "2026年度::踏査テスト",
        "facilityRef": "id:36.07278,136.02639",
        "formType": "bridge",
        "displayName": "大丹生橋",
        "imported": {"name": "大丹生橋", "kyouchou": 17.9},
        "values": {"survey_date": "2026-12-14", "kyouchou": 18.1},
        "status": "入力中",
        "updatedAt": "2026-12-14T09:00:00.000Z",
        "serverRevision": None,
        "dirty": True,
    }
    record.update(overrides)
    return record


class SurveysStoreTests(unittest.TestCase):
    def test_save_load_and_conflict(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SurveysStore(directory)
            saved = store.save("2026", "踏査テスト", _record(), None)
            self.assertEqual(saved["serverRevision"], 1)
            self.assertNotIn("dirty", saved)
            self.assertEqual(saved["projectKey"], "2026年度::踏査テスト")
            self.assertTrue(os.path.exists(os.path.join(directory, "_surveys", "2026年度", "踏査テスト.json")))

            # 同じ版を元にした更新は通る
            second = store.save("2026年度", "踏査テスト", _record(status="完了"), 1)
            self.assertEqual(second["serverRevision"], 2)
            # 古い版（別の端末が先に更新）からの更新は競合
            with self.assertRaises(SurveyConflictError) as caught:
                store.save("2026年度", "踏査テスト", _record(status="入力中"), 1)
            self.assertEqual(caught.exception.current_record["status"], "完了")
            # 新規扱い（版なし）でも既存があれば競合
            with self.assertRaises(SurveyConflictError):
                store.save("2026年度", "踏査テスト", _record(), None)

            loaded = store.load("2026年度", "踏査テスト")
            self.assertEqual(len(loaded["records"]), 1)
            self.assertEqual(loaded["records"][0]["status"], "完了")
            self.assertEqual(store.load("2026年度", "未作成業務")["records"], [])

    def test_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SurveysStore(directory)
            for bad in (_record(formType="other"), _record(facilityRef=""), _record(values=[]), "x"):
                with self.assertRaises(ValueError):
                    store.save("2026年度", "踏査テスト", bad, None)
            with self.assertRaises(ValueError):
                store.save("2026年度", "../escape", _record(), None)

    def test_project_tree_ignores_survey_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            SurveysStore(directory).save("2026年度", "踏査テスト", _record(), None)
            self.assertEqual(ProjectsStore(directory).list_tree(), [])


class SurveysApiTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.store = SurveysStore(self._dir.name)
        self._original_get_store = server.get_surveys_store
        self._original_load_settings = server.load_settings
        server.get_surveys_store = lambda: self.store
        server.load_settings = lambda: {"auth": ""}
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.RequestHandler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        server.get_surveys_store = self._original_get_store
        server.load_settings = self._original_load_settings
        self._dir.cleanup()

    def _post(self, path, payload):
        request = urllib.request.Request(self.base_url + path, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                         headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8")
            try:
                return error.code, json.loads(body)
            except json.JSONDecodeError:
                return error.code, body

    def _get(self, path, params):
        url = self.base_url + path + "?" + urllib.parse.urlencode(params, doseq=True)
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                return response.status, response.headers, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.headers, error.read()

    def test_save_load_conflict_roundtrip(self):
        params = {"nendo": "2026年度", "gyomu": "踏査テスト"}
        status, payload = self._post("/api/surveys/save", {**params, "record": _record(), "base_revision": None})
        self.assertEqual(status, 200)
        self.assertEqual(payload["record"]["serverRevision"], 1)

        status, _, body = self._get("/api/surveys", params)
        self.assertEqual(status, 200)
        records = json.loads(body.decode("utf-8"))["records"]
        self.assertEqual(records[0]["values"]["kyouchou"], 18.1)

        status, payload = self._post("/api/surveys/save", {**params, "record": _record(status="完了"), "base_revision": 0})
        self.assertEqual(status, 409)
        self.assertEqual(payload["current"]["serverRevision"], 1)

        status, payload = self._post("/api/surveys/save", {**params, "record": _record(formType="nope"), "base_revision": 1})
        self.assertEqual(status, 400)

    def test_export_without_records_is_404(self):
        status, _, body = self._get("/api/surveys/export", {"nendo": "2026年度", "gyomu": "踏査テスト"})
        self.assertEqual(status, 404)
        self.assertIn("踏査記録", body.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
