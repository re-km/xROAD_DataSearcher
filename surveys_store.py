"""踏査記録表の永続化層。<data_dir>/_surveys/<年度>/<業務名>.json に施設ごとの記録を保存する。

業務データ（GeoJSON）とは別ファイルにして、PCでの業務保存とiPhoneからの踏査送信が
互いの版数を壊さないようにする。競合は施設（facilityRef）単位の serverRevision で検知する。
"""
import json
import os
import tempfile
import threading
import time

from projects_store import normalize_nendo, sanitize_gyomu

SURVEYS_DIR_NAME = '_surveys'
MAX_RECORD_BYTES = 2 * 1024 * 1024
_ALLOWED_FORM_TYPES = {'bridge', 'tunnel', 'shed'}
# サーバーが管理する項目。クライアントから送られても上書きする。
_SERVER_FIELDS = {'serverRevision', 'serverSavedAt', 'dirty', 'syncedAt', 'conflict'}


class SurveyConflictError(Exception):
    """iPhoneで読み込んだ後に、別の端末が同じ施設の踏査記録を更新していた場合。"""

    def __init__(self, facility_ref, current_record):
        self.facility_ref = facility_ref
        self.current_record = current_record
        name = (current_record or {}).get('displayName') or facility_ref
        super().__init__(f"「{name}」の踏査記録は、別の端末で更新されています。内容を確認してください。")


def validate_record(record):
    if not isinstance(record, dict):
        raise ValueError("踏査記録はJSONオブジェクトで指定してください。")
    facility_ref = str(record.get('facilityRef') or '').strip()
    if not facility_ref:
        raise ValueError("踏査記録の施設（facilityRef）が指定されていません。")
    if record.get('formType') not in _ALLOWED_FORM_TYPES:
        raise ValueError("踏査記録の様式（formType）が不正です。")
    for key in ('values', 'imported'):
        if not isinstance(record.get(key, {}), dict):
            raise ValueError(f"踏査記録の {key} はオブジェクトで指定してください。")
    if len(json.dumps(record, ensure_ascii=False).encode('utf-8')) > MAX_RECORD_BYTES:
        raise ValueError("踏査記録が大きすぎます（上限2MB）。")
    return facility_ref


class SurveysStore:
    def __init__(self, data_dir):
        self.data_dir = os.path.abspath(data_dir)
        self._lock = threading.Lock()

    def _paths(self, nendo, gyomu):
        nendo = normalize_nendo(nendo)
        gyomu = sanitize_gyomu(gyomu)
        dir_path = os.path.join(self.data_dir, SURVEYS_DIR_NAME, nendo)
        return dir_path, os.path.join(dir_path, f"{gyomu}.json"), nendo, gyomu

    @staticmethod
    def _read(file_path):
        if not os.path.exists(file_path):
            return {'records': {}}
        with open(file_path, 'r', encoding='utf-8') as handle:
            data = json.load(handle)
        if not isinstance(data, dict) or not isinstance(data.get('records'), dict):
            raise ValueError("踏査記録ファイルの形式が不正です。")
        return data

    def load(self, nendo, gyomu):
        """業務の踏査記録一覧を返す（ファイルが無ければ空）。"""
        _, file_path, nendo, gyomu = self._paths(nendo, gyomu)
        if not os.path.isdir(self.data_dir):
            raise OSError(f"データ保存先にアクセスできません: {self.data_dir}")
        data = self._read(file_path)
        return {'nendo': nendo, 'gyomu': gyomu, 'records': list(data['records'].values())}

    def save(self, nendo, gyomu, record, base_revision=None):
        """1施設の記録を保存する。base_revision は端末が最後に受け取った serverRevision（新規は None）。"""
        dir_path, file_path, nendo, gyomu = self._paths(nendo, gyomu)
        facility_ref = validate_record(record)
        if not os.path.isdir(self.data_dir):
            raise OSError(f"データ保存先にアクセスできません: {self.data_dir}")
        with self._lock:
            data = self._read(file_path)
            current = data['records'].get(facility_ref)
            current_revision = int(current.get('serverRevision') or 0) if current else 0
            requested = int(base_revision or 0)
            if current and requested != current_revision:
                raise SurveyConflictError(facility_ref, current)
            saved = {key: value for key, value in record.items() if key not in _SERVER_FIELDS}
            saved['facilityRef'] = facility_ref
            saved['projectKey'] = f"{nendo}::{gyomu}"
            saved['serverRevision'] = current_revision + 1
            saved['serverSavedAt'] = time.strftime('%Y-%m-%dT%H:%M:%S')
            data['records'][facility_ref] = saved
            data['nendo'] = nendo
            data['gyomu'] = gyomu
            data['saved_at'] = saved['serverSavedAt']
            os.makedirs(dir_path, exist_ok=True)
            payload = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
            fd, temp_path = tempfile.mkstemp(prefix=f'.{gyomu}.', suffix='.tmp', dir=dir_path)
            try:
                with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_path, file_path)
            except Exception:
                try:
                    os.unlink(temp_path)
                except OSError:
                    pass
                raise
            return saved
