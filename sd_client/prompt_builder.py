"""
sd_client/prompt_builder.py
プロンプトの結合を担当する。
"""


def build_positive_prompt(
    category_texts: dict[str, str],
    aliases: list[dict],
    order: list[str] | None = None,
) -> str:
    """
    カテゴリ別テキスト（base/character/pose/scene）を結合してプロンプト文字列を作る。
    order で base 以外の結合順を指定できる（デフォルト: character, pose, scene）。
    """
    if order is None:
        order = ["character", "pose", "scene"]
    parts = []
    for cat in ["base"] + order:
        text = category_texts.get(cat, "").strip()
        if text:
            parts.append(text)
    return ", ".join(parts)
