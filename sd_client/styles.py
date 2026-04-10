"""
sd_client/styles.py
スタイル（プロンプトセット）の保存・読み込みを担当する。

JSON構造:
{
  "name": "スタイル名",
  "prompts": {
    "base":      {"positive": "...", "negative": "..."},
    "character": {"positive": "...", "negative": "..."},
    "pose":      {"positive": "...", "negative": "..."},
    "scene":     {"positive": "...", "negative": "..."}
  }
}
"""

import json
from pathlib import Path

_ORDER_FILE = "_order.json"


def _order_path(styles_dir: Path) -> Path:
    return styles_dir / _ORDER_FILE


def load_order(styles_dir: Path) -> list[str]:
    """保存順リストを返す。順序ファイルがなければファイル名順で返す。"""
    op = _order_path(styles_dir)
    if op.exists():
        with open(op, encoding="utf-8") as f:
            saved = json.load(f)
        existing = {p.stem for p in styles_dir.glob("*.json") if p.name != _ORDER_FILE}
        ordered = [n for n in saved if n in existing]
        for n in sorted(existing - set(ordered)):
            ordered.append(n)
        return ordered
    return list_styles(styles_dir)


def save_order(styles_dir: Path, order: list[str]):
    """並び順をファイルに保存する。"""
    styles_dir.mkdir(parents=True, exist_ok=True)
    with open(_order_path(styles_dir), "w", encoding="utf-8") as f:
        json.dump(order, f, ensure_ascii=False)


def save_style(styles_dir: Path, name: str, category_data: dict[str, dict[str, str]]):
    """スタイルを JSON ファイルとして保存する。
    category_data: {cat: {"positive": "...", "negative": "..."}}
    """
    styles_dir.mkdir(parents=True, exist_ok=True)
    path = styles_dir / f"{name}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"name": name, "prompts": category_data}, f, ensure_ascii=False, indent=2)
    order = load_order(styles_dir)
    if name not in order:
        order.append(name)
    save_order(styles_dir, order)


def load_style(styles_dir: Path, name: str) -> dict[str, dict[str, str]]:
    """スタイルを読み込んでカテゴリデータ辞書を返す。
    Returns: {cat: {"positive": "...", "negative": "..."}}
    旧形式（{cat: str}）は自動的に新形式に変換して返す。
    """
    path = styles_dir / f"{name}.json"
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    prompts = data.get("prompts", {})
    # 旧形式の移行: 値が文字列なら positive として扱う
    migrated = {}
    for cat, val in prompts.items():
        if isinstance(val, str):
            migrated[cat] = {"positive": val, "negative": ""}
        else:
            migrated[cat] = {"positive": val.get("positive", ""), "negative": val.get("negative", "")}
    return migrated


def list_styles(styles_dir: Path) -> list[str]:
    """保存済みスタイル名の一覧をファイル名アルファベット順で返す。"""
    if not styles_dir.exists():
        return []
    return [p.stem for p in sorted(styles_dir.glob("*.json")) if p.name != _ORDER_FILE]


def style_categories(styles_dir: Path, name: str) -> list[str]:
    """スタイルが保持しているカテゴリキーの一覧を返す。"""
    try:
        return list(load_style(styles_dir, name).keys())
    except Exception:
        return []


def delete_style(styles_dir: Path, name: str):
    path = styles_dir / f"{name}.json"
    if path.exists():
        path.unlink()
    order = load_order(styles_dir)
    if name in order:
        order.remove(name)
        save_order(styles_dir, order)


def migrate_all(styles_dir: Path):
    """旧形式のスタイルファイルを新形式に一括変換して上書き保存する。"""
    for path in styles_dir.glob("*.json"):
        if path.name == _ORDER_FILE:
            continue
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        prompts = data.get("prompts", {})
        if any(isinstance(v, str) for v in prompts.values()):
            new_prompts = {}
            for cat, val in prompts.items():
                if isinstance(val, str):
                    new_prompts[cat] = {"positive": val, "negative": ""}
                else:
                    new_prompts[cat] = val
            data["prompts"] = new_prompts
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
