"""
sd_client/api.py
Stable Diffusion Forge への API 呼び出しを担当する。
"""

import base64
import json
import requests


def _auth(username: str, password: str) -> tuple[str, str] | None:
    """認証情報が両方入力されていれば (user, pass) タプルを返す。空なら None。"""
    if username and password:
        return (username, password)
    return None


def get_progress(forge_url: str, username: str = "", password: str = "") -> dict | None:
    """
    現在の生成進捗を返す。生成中でない場合や失敗時は None。
    返り値: {"progress": float, "step": int, "total_steps": int, "eta": float}
    """
    try:
        resp = requests.get(f"{forge_url}/sdapi/v1/progress", timeout=3, auth=_auth(username, password))
        if resp.status_code != 200:
            return None
        data = resp.json()
        state = data.get("state", {})
        return {
            "progress": data.get("progress", 0.0),
            "step": state.get("sampling_step", 0),
            "total_steps": state.get("sampling_steps", 0),
            "eta": data.get("eta_relative", 0.0),
        }
    except Exception:
        return None


def check_connection(forge_url: str, username: str = "", password: str = "", timeout: int = 3) -> bool:
    """Forge が起動しているか確認する。"""
    try:
        resp = requests.get(f"{forge_url}/sdapi/v1/sd-models", timeout=timeout, auth=_auth(username, password))
        return resp.status_code == 200
    except Exception:
        return False


def calc_timeout(width: int, height: int, count: int = 1, base_timeout: int = 120) -> int:
    """解像度・枚数に応じてタイムアウト秒数を計算する。512x768x1枚を基準に比例スケール。"""
    base_pixels = 512 * 768
    pixels = width * height
    return max(base_timeout, int(base_timeout * pixels / base_pixels * max(1, count)))


def generate(forge_url: str, params: dict, username: str = "", password: str = "", timeout: int | None = None) -> list[dict]:
    """
    txt2img を実行し、生成結果のリストを返す。

    Returns:
        list of {"seed": int, "image_bytes": bytes}
    """
    if timeout is None:
        timeout = calc_timeout(
            params.get("width", 512),
            params.get("height", 768),
            params.get("n_iter", 1),
        )
    resp = requests.post(f"{forge_url}/sdapi/v1/txt2img", json=params, timeout=timeout, auth=_auth(username, password))
    resp.raise_for_status()
    data = resp.json()

    info = json.loads(data["info"])
    seeds = info.get("all_seeds", [info.get("seed", -1)])

    results = []
    for i, img_b64 in enumerate(data["images"]):
        seed = seeds[i] if i < len(seeds) else seeds[0]
        results.append({
            "seed": seed,
            "image_bytes": base64.b64decode(img_b64),
        })
    return results
