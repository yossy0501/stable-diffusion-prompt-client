"""
sd_client/app.py
メインウィンドウ（tkinter）
"""

import json
import os
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import api, prompt_builder, styles

if getattr(__import__('sys'), 'frozen', False):
    # PyInstaller exe実行時: exeファイルの場所を基準にする
    BASE_DIR = Path(__import__('sys').executable).parent
else:
    BASE_DIR = Path(__file__).parent.parent
DATA_DIR = BASE_DIR / "data"
STYLES_DIR = DATA_DIR / "styles"
CONFIG_PATH = BASE_DIR / "seed_harvest_config.json"
SESSION_STATE_PATH = DATA_DIR / "session_state.json"

def _parse_resolution(label: str) -> tuple[int, int]:
    """「512×768 (...)」形式の文字列から (width, height) を返す。"""
    part = label.split("(")[0].strip()  # "512×768"
    w, h = part.split("×")
    return int(w.strip()), int(h.strip())


BASE_CAT = "base"
ORDERABLE_CATS = ["character", "pose", "scene"]
CAT_LABELS = {"base": "Base", "character": "Character", "pose": "Pose", "scene": "Scene"}
ALL_CATS = [BASE_CAT] + ORDERABLE_CATS
CAT_COLORS = {
    "base":      "#6a9e6a",
    "character": "#a06090",
    "pose":      "#c07040",
    "scene":     "#4090a0",
}


def load_config() -> dict:
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {
        "forge_url": "http://127.0.0.1:7860",
        "output_dir": str(BASE_DIR / "output"),
        "generation": {
            "width": 512, "height": 768, "steps": 25, "cfg_scale": 6,
            "sampler_name": "DPM++ 2M", "seed": -1,
        },
    }


def save_config(cfg: dict):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


# ─────────────────────────────────────────────────────────────
# ダイアログ
# ─────────────────────────────────────────────────────────────

class StylePickDialog(tk.Toplevel):
    def __init__(self, parent, styles_dir: Path, filter_cat: str | None = None,
                 title: str = "スタイルを選択", ok_label: str = "ロード",
                 default_name: str | None = None):
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.result: str | None = None
        self.update_idletasks()
        pw = parent.winfo_rootx() + parent.winfo_width() // 2
        ph = parent.winfo_rooty() + parent.winfo_height() // 2
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        self.geometry(f"+{pw - w // 2}+{ph - h // 2}")

        order = styles.load_order(styles_dir)
        if filter_cat:
            order = [n for n in order if filter_cat in styles.style_categories(styles_dir, n)]

        if not order:
            tk.Label(self, text="該当するスタイルがありません。", padx=16, pady=8).pack()
            tk.Button(self, text="閉じる", command=self.destroy).pack(pady=4)
            self.grab_set()
            self.wait_window()
            return

        tk.Label(self, text="スタイルを選択してください:").pack(padx=8, pady=(8, 2))
        self._listbox = tk.Listbox(self, selectmode="single", width=36, height=min(len(order), 12))
        self._listbox.pack(padx=8, pady=4)

        for name in order:
            cats = styles.style_categories(styles_dir, name)
            cat_str = ", ".join(CAT_LABELS.get(c, c) for c in cats)
            self._listbox.insert("end", f"{name}  [{cat_str}]")

        self._names = order
        # デフォルト選択: default_nameが一覧にあればそこを、なければ先頭
        default_idx = self._names.index(default_name) if default_name in order else 0
        self._listbox.selection_set(default_idx)
        self._listbox.see(default_idx)

        bf = tk.Frame(self)
        bf.pack(pady=6)
        tk.Button(bf, text=ok_label, command=self._ok, width=8).pack(side="left", padx=4)
        tk.Button(bf, text="キャンセル", command=self.destroy, width=8).pack(side="left", padx=4)
        self.grab_set()
        self.wait_window()

    def _ok(self):
        sel = self._listbox.curselection()
        if sel:
            self.result = self._names[sel[0]]
        self.destroy()


# ─────────────────────────────────────────────────────────────
# カテゴリパネル
# ─────────────────────────────────────────────────────────────

class PresetPanel(tk.Frame):
    def __init__(self, parent, category: str, on_change, **kwargs):
        super().__init__(parent, **kwargs)
        self._category = category
        self._on_change = on_change

        self.columnconfigure(0, weight=1)

        # ヘッダーバー
        color = CAT_COLORS.get(category, "#888888")
        hdr = tk.Frame(self, bg=color, height=6)
        hdr.grid(row=0, column=0, sticky="ew")

        # Positive
        tk.Label(self, text="Positive", anchor="w").grid(row=1, column=0, sticky="w", padx=4, pady=(4, 0))
        pos_frame = tk.Frame(self)
        pos_frame.grid(row=2, column=0, sticky="nsew", padx=4, pady=(0, 2))
        self.rowconfigure(2, weight=2)
        pos_frame.columnconfigure(0, weight=1)
        pos_frame.rowconfigure(0, weight=1)
        self._text = tk.Text(pos_frame, wrap="word", undo=True)
        self._text.grid(row=0, column=0, sticky="nsew")
        _sb = ttk.Scrollbar(pos_frame, orient="vertical", command=self._text.yview)
        _sb.grid(row=0, column=1, sticky="ns")
        self._text.configure(yscrollcommand=_sb.set)
        self._text.bind("<<Modified>>", self._on_text_modified)

        # Negative
        tk.Label(self, text="Negative", anchor="w").grid(row=3, column=0, sticky="w", padx=4)
        neg_frame = tk.Frame(self)
        neg_frame.grid(row=4, column=0, sticky="nsew", padx=4, pady=(0, 2))
        self.rowconfigure(4, weight=1)
        neg_frame.columnconfigure(0, weight=1)
        neg_frame.rowconfigure(0, weight=1)
        self._neg_text = tk.Text(neg_frame, wrap="word", undo=True)
        self._neg_text.grid(row=0, column=0, sticky="nsew")
        _neg_sb = ttk.Scrollbar(neg_frame, orient="vertical", command=self._neg_text.yview)
        _neg_sb.grid(row=0, column=1, sticky="ns")
        self._neg_text.configure(yscrollcommand=_neg_sb.set)
        self._neg_text.bind("<<Modified>>", self._on_text_modified)


    def _on_text_modified(self, _event=None):
        if self._text.edit_modified():
            self._text.edit_modified(False)
            self._on_change()
        if self._neg_text.edit_modified():
            self._neg_text.edit_modified(False)
            self._on_change()

    def get_text(self) -> str:
        return self._text.get("1.0", "end").strip()

    def get_negative(self) -> str:
        return self._neg_text.get("1.0", "end").strip()

    def set_text(self, text: str):
        self._text.delete("1.0", "end")
        self._text.insert("1.0", text)
        self._on_change()

    def set_negative(self, text: str):
        self._neg_text.delete("1.0", "end")
        self._neg_text.insert("1.0", text)
        self._on_change()


# ─────────────────────────────────────────────────────────────
# メインウィンドウ
# ─────────────────────────────────────────────────────────────

class App(tk.Tk):

    def __init__(self):
        super().__init__()
        self.title("SD Client")
        self.resizable(True, True)

        self._cfg = load_config()
        self._generating = False
        self._stop_requested = False
        self._cat_order: list[str] = list(ORDERABLE_CATS)
        self._last_output_dir: Path | None = None  # 最後に生成したフォルダ
        self._current_style: str | None = None  # 現在ロード中のスタイル名

        self._build_ui()
        self._restore_session()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._check_connection()

    # ─────────────────────────────────────────
    # UI構築
    # ─────────────────────────────────────────
    def _build_ui(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        main = tk.Frame(self)
        main.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(0, weight=1)

        self._notebook = ttk.Notebook(main)
        self._notebook.grid(row=0, column=0, sticky="nsew")

        self._build_tab_prompt()   # プロンプト全体（子タブあり）
        self._build_tab_styles()   # スタイル

        right = tk.Frame(main, width=300)
        right.grid(row=0, column=1, sticky="ns", padx=(8, 0))
        right.grid_propagate(False)
        right.columnconfigure(0, weight=1)

        self._build_settings(right)
        self._build_generate_area(right)

    # ── タブ1: プロンプト全体（子タブ: 全体 / Base / Character / Pose / Scene）──

    def _build_tab_prompt(self):
        outer = tk.Frame(self._notebook)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)
        self._notebook.add(outer, text="プロンプト")

        # スタイルバー（全タブ共通）
        style_bar = tk.Frame(outer, relief="groove", bd=1)
        style_bar.grid(row=0, column=0, sticky="ew", padx=4, pady=(4, 0))
        tk.Label(style_bar, text="現在のスタイル:").pack(side="left", padx=(6, 2))
        self._current_style_label = tk.Label(style_bar, text="（なし）", fg="gray", anchor="w")
        self._current_style_label.pack(side="left", padx=(0, 12))
        tk.Button(style_bar, text="スタイルとして保存", command=self._save_style_full).pack(side="left", padx=2)
        tk.Button(style_bar, text="上書き保存", command=self._overwrite_style_full).pack(side="left", padx=2)
        tk.Button(style_bar, text="スタイルロード", command=self._load_style_full).pack(side="left", padx=(2, 6))
        self._build_order_controls(style_bar)

        sub = ttk.Notebook(outer)
        sub.grid(row=1, column=0, sticky="nsew")

        self._build_subtab_categories(sub)

    def _build_subtab_categories(self, sub: ttk.Notebook):
        self._panels: dict[str, PresetPanel] = {}
        for cat in ALL_CATS:
            tab = tk.Frame(sub)
            tab.columnconfigure(0, weight=1)
            tab.rowconfigure(0, weight=1)
            sub.add(tab, text=CAT_LABELS[cat])

            panel = PresetPanel(tab, cat, lambda: None)
            panel.grid(row=0, column=0, sticky="nsew", padx=4, pady=4)
            self._panels[cat] = panel

    # ── タブ2: スタイル ───────────────────────────

    def _build_tab_styles(self):
        tab = tk.Frame(self._notebook)
        tab.columnconfigure(0, weight=0)
        tab.columnconfigure(1, weight=0)
        tab.columnconfigure(2, weight=1)
        tab.rowconfigure(0, weight=1)
        self._notebook.add(tab, text="スタイル")

        list_frame = tk.Frame(tab)
        list_frame.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=8)
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)

        self._style_listbox = tk.Listbox(list_frame, selectmode="single", width=28)
        self._style_listbox.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(list_frame, orient="vertical", command=self._style_listbox.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self._style_listbox.configure(yscrollcommand=sb.set)
        self._style_listbox.bind("<<ListboxSelect>>", self._on_style_select)

        btn_frame = tk.Frame(tab)
        btn_frame.grid(row=0, column=1, sticky="ns", padx=6, pady=8)
        tk.Button(btn_frame, text="↑", width=6, command=lambda: self._move_style(-1)).pack(pady=2)
        tk.Button(btn_frame, text="↓", width=6, command=lambda: self._move_style(1)).pack(pady=2)
        ttk.Separator(btn_frame, orient="horizontal").pack(fill="x", pady=6)
        tk.Button(btn_frame, text="削除", width=6, command=self._delete_selected_style).pack(pady=2)

        preview_frame = tk.LabelFrame(tab, text="中身（編集可）")
        preview_frame.grid(row=0, column=2, sticky="nsew", padx=(0, 8), pady=8)
        preview_frame.columnconfigure(0, weight=1)
        preview_frame.rowconfigure(0, weight=1)

        self._style_preview = tk.Text(preview_frame, wrap="word", undo=True)
        self._style_preview.grid(row=0, column=0, sticky="nsew", padx=4, pady=(4, 0))
        pvsb = ttk.Scrollbar(preview_frame, orient="vertical", command=self._style_preview.yview)
        pvsb.grid(row=0, column=1, sticky="ns")
        self._style_preview.configure(yscrollcommand=pvsb.set)
        tk.Button(preview_frame, text="変更を保存", command=self._save_style_preview).grid(
            row=1, column=0, columnspan=2, pady=4)

        self._refresh_style_tab()

    def _refresh_style_tab(self, keep_selection: int | None = None):
        self._style_listbox.delete(0, "end")
        order = styles.load_order(STYLES_DIR)
        for name in order:
            cats = styles.style_categories(STYLES_DIR, name)
            cat_str = ", ".join(CAT_LABELS.get(c, c) for c in cats)
            self._style_listbox.insert("end", f"{name}  [{cat_str}]")
        self._style_order = list(order)
        if keep_selection is not None and keep_selection < len(order):
            self._style_listbox.selection_set(keep_selection)
            self._show_style_preview(order[keep_selection])

    def _on_style_select(self, _event=None):
        sel = self._style_listbox.curselection()
        if sel:
            self._show_style_preview(self._style_order[sel[0]])

    def _show_style_preview(self, name: str):
        try:
            data = styles.load_style(STYLES_DIR, name)
        except Exception:
            return
        lines = []
        for cat in ALL_CATS:
            if cat not in data:
                continue
            pos = data[cat].get("positive", "").strip()
            neg = data[cat].get("negative", "").strip()
            if pos or neg:
                lines.append(f"[{CAT_LABELS[cat]}]")
                if pos:
                    lines.append(f"Positive: {pos}")
                if neg:
                    lines.append(f"Negative: {neg}")
                lines.append("")
        self._style_preview.delete("1.0", "end")
        self._style_preview.insert("1.0", "\n".join(lines).strip())

    def _save_style_preview(self):
        sel = self._style_listbox.curselection()
        if not sel:
            messagebox.showwarning("", "スタイルを選択してください。")
            return
        name = self._style_order[sel[0]]
        text = self._style_preview.get("1.0", "end").strip()
        data = self._parse_style_preview(text)
        styles.save_style(STYLES_DIR, name, data)
        if self._current_style == name:
            for cat in ALL_CATS:
                cat_data = data.get(cat, {})
                self._panels[cat].set_text(cat_data.get("positive", ""))
                self._panels[cat].set_negative(cat_data.get("negative", ""))
        messagebox.showinfo("保存完了", f"スタイル「{name}」を保存しました。")

    def _sync_style_preview(self, name: str):
        """スタイルタブで name が選択中なら、プレビューを最新内容に更新する。"""
        sel = self._style_listbox.curselection()
        if sel and self._style_order[sel[0]] == name:
            self._show_style_preview(name)

    _LABEL_TO_CAT = {v: k for k, v in CAT_LABELS.items()}

    def _parse_style_preview(self, text: str) -> dict:
        """プレビューテキストを {cat: {positive, negative}} に変換する。"""
        data: dict[str, dict[str, str]] = {}
        current_cat = None
        current_key = None  # "positive" | "negative" | None
        buf: list[str] = []
        current: dict[str, list[str]] = {}

        def flush_key():
            if current_key and current_cat is not None:
                current[current_key] = "\n".join(buf).strip()

        def flush_cat():
            flush_key()
            if current_cat is not None:
                data[current_cat] = {
                    "positive": current.get("positive", ""),
                    "negative": current.get("negative", ""),
                }

        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                flush_cat()
                label = stripped[1:-1]
                current_cat = self._LABEL_TO_CAT.get(label)
                current = {}
                current_key = None
                buf = []
            elif stripped.lower().startswith("positive:") and current_cat:
                flush_key()
                current_key = "positive"
                buf = [stripped[len("positive:"):].strip()]
            elif stripped.lower().startswith("negative:") and current_cat:
                flush_key()
                current_key = "negative"
                buf = [stripped[len("negative:"):].strip()]
            elif current_key and current_cat:
                buf.append(line)
        flush_cat()
        return data

    def _move_style(self, direction: int):
        sel = self._style_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        target = idx + direction
        if 0 <= target < len(self._style_order):
            self._style_order[idx], self._style_order[target] = (
                self._style_order[target], self._style_order[idx])
            styles.save_order(STYLES_DIR, self._style_order)
            self._refresh_style_tab(keep_selection=target)

    def _delete_selected_style(self):
        sel = self._style_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        name = self._style_order[idx]
        if messagebox.askyesno("確認", f"スタイル「{name}」を削除しますか？"):
            styles.delete_style(STYLES_DIR, name)
            next_sel = min(idx, len(self._style_order) - 2)
            self._refresh_style_tab(keep_selection=next_sel if next_sel >= 0 else None)
            self._style_preview.delete("1.0", "end")

    # ── 結合順コントロール ─────────────────────────

    def _build_order_controls(self, parent):
        frm = tk.LabelFrame(parent, text="結合順（Base固定）")
        frm.pack(side="left", padx=4, pady=2)
        self._order_frame = tk.Frame(frm)
        self._order_frame.pack(padx=4, pady=4)
        self._refresh_order_ui()

    def _refresh_order_ui(self):
        for w in self._order_frame.winfo_children():
            w.destroy()
        tk.Label(self._order_frame, text="Base", relief="groove", width=10).pack(side="left", padx=(0, 6))
        tk.Label(self._order_frame, text="→").pack(side="left", padx=2)
        for i, cat in enumerate(self._cat_order):
            col = tk.Frame(self._order_frame)
            col.pack(side="left", padx=4)
            btn_row = tk.Frame(col)
            btn_row.pack()
            lt = tk.Button(btn_row, text="←", width=2, command=lambda idx=i: self._move_cat(idx, -1))
            lt.pack(side="left")
            lt.config(state="disabled" if i == 0 else "normal")
            rt = tk.Button(btn_row, text="→", width=2, command=lambda idx=i: self._move_cat(idx, 1))
            rt.pack(side="left")
            rt.config(state="disabled" if i == len(self._cat_order) - 1 else "normal")
            tk.Label(col, text=CAT_LABELS[cat], relief="groove", width=10).pack(pady=(2, 0))

    def _move_cat(self, idx: int, direction: int):
        target = idx + direction
        if 0 <= target < len(self._cat_order):
            self._cat_order[idx], self._cat_order[target] = (
                self._cat_order[target], self._cat_order[idx])
            self._refresh_order_ui()

    # ─────────────────────────────────────────
    # 設定・生成エリア
    # ─────────────────────────────────────────
    def _build_settings(self, parent):
        frm = tk.LabelFrame(parent, text="生成設定")
        frm.pack(fill="x", pady=4, padx=4)
        frm.columnconfigure(1, weight=1)

        gen = self._cfg.get("generation", {})

        # 解像度プルダウン
        RESOLUTIONS = [
            "512×768  (縦長 2:3)",
            "640×960  (縦長 2:3)",
            "768×1024 (縦長 3:4)",
            "832×1216 (縦長 SDXL推奨)",
            "1024×1536 (縦長 大)",
            "768×512  (横長 2:3)",
            "960×640  (横長 2:3)",
            "1024×768 (横長 4:3)",
            "1216×832 (横長 SDXL推奨)",
            "1536×1024 (横長 大)",
            "512×512  (正方形)",
            "768×768  (正方形)",
            "1024×1024 (正方形 SDXL)",
        ]
        def _res_label(w, h):
            for r in RESOLUTIONS:
                rw, rh = map(int, r.split("×")[0].strip().split()[0]), int(r.split("×")[1].strip().split()[0])
                if rw == w and rh == h:
                    return r
            return f"{w}×{h}"

        saved_w = gen.get("width", 512)
        saved_h = gen.get("height", 768)
        tk.Label(frm, text="解像度").grid(row=0, column=0, sticky="w", padx=4, pady=2)
        self._resolution_var = tk.StringVar(value=_res_label(saved_w, saved_h))
        ttk.Combobox(frm, textvariable=self._resolution_var, values=RESOLUTIONS,
                     state="readonly", width=28).grid(row=0, column=1, sticky="ew", padx=4, pady=2)

        fields = [
            ("Steps", "steps", gen.get("steps", 25)),
            ("CFG Scale", "cfg_scale", gen.get("cfg_scale", 6)),
            ("Seed (-1=ランダム)", "seed", gen.get("seed", -1)),
        ]
        self._gen_vars: dict[str, tk.StringVar] = {}
        for i, (label, key, default) in enumerate(fields):
            tk.Label(frm, text=label).grid(row=i+1, column=0, sticky="w", padx=4, pady=2)
            sv = tk.StringVar(value=str(default))
            tk.Entry(frm, textvariable=sv).grid(row=i+1, column=1, sticky="ew", padx=4, pady=2)
            self._gen_vars[key] = sv

        # row 0=解像度, 1=Steps, 2=CFG, 3=Seed, 4=Sampler, 5=生成枚数, 6=保存先, 7=URL, 8=ID, 9=Pass
        tk.Label(frm, text="Sampler").grid(row=4, column=0, sticky="w", padx=4, pady=2)
        self._sampler_var = tk.StringVar(value=gen.get("sampler_name", "DPM++ 2M"))
        ttk.Combobox(frm, textvariable=self._sampler_var,
                     values=["DPM++ 2M", "DPM++ SDE", "Euler a", "Euler", "DDIM"]).grid(
            row=4, column=1, sticky="ew", padx=4, pady=2)

        # 生成枚数（最大10、Spinbox）
        tk.Label(frm, text="生成枚数").grid(row=5, column=0, sticky="w", padx=4, pady=2)
        self._count_var = tk.StringVar(value=str(gen.get("count", 1)))
        ttk.Spinbox(frm, from_=1, to=10, textvariable=self._count_var, width=5).grid(
            row=5, column=1, sticky="w", padx=4, pady=2)

        # 保存先
        tk.Label(frm, text="保存先").grid(row=6, column=0, sticky="w", padx=4, pady=2)
        self._output_var = tk.StringVar(value=self._cfg.get("output_dir", str(BASE_DIR / "output")))
        output_row = tk.Frame(frm)
        output_row.grid(row=6, column=1, sticky="ew", padx=4, pady=2)
        tk.Entry(output_row, textvariable=self._output_var).pack(side="left", fill="x", expand=True)
        tk.Button(output_row, text="...", command=self._browse_output, width=3).pack(side="left", padx=(2, 0))

        # Forge URL
        tk.Label(frm, text="Forge URL").grid(row=7, column=0, sticky="w", padx=4, pady=2)
        self._url_var = tk.StringVar(value=self._cfg.get("forge_url", "http://127.0.0.1:7860"))
        tk.Entry(frm, textvariable=self._url_var).grid(row=7, column=1, sticky="ew", padx=4, pady=2)

        self._auth_user_var = tk.StringVar(value=self._cfg.get("auth_username", ""))
        self._auth_pass_var = tk.StringVar(value=self._cfg.get("auth_password", ""))

        # 接続状態
        self._conn_label = tk.Label(frm, text="● 未確認", fg="gray")
        self._conn_label.grid(row=8, column=0, columnspan=2, pady=4)

        btn_row = tk.Frame(frm)
        btn_row.grid(row=9, column=0, columnspan=2, pady=2)
        tk.Button(btn_row, text="接続確認", command=self._check_connection).pack(side="left", padx=4)
        tk.Button(btn_row, text="設定を保存", command=self._save_settings).pack(side="left", padx=4)

    def _build_generate_area(self, parent):
        frm = tk.Frame(parent)
        frm.pack(fill="x", pady=4, padx=4)

        btn_row = tk.Frame(frm)
        btn_row.pack(fill="x", pady=4)
        btn_row.columnconfigure(0, weight=1)
        self._gen_btn = tk.Button(btn_row, text="生成", command=self._start_generate,
                                  bg="#4a7", fg="white", font=("", 11, "bold"), height=2)
        self._gen_btn.grid(row=0, column=0, sticky="ew")
        self._stop_btn = tk.Button(btn_row, text="中断", command=self._request_stop,
                                   bg="#c44", fg="white", font=("", 11, "bold"), height=2,
                                   state="disabled")
        self._stop_btn.grid(row=0, column=1, sticky="ew", padx=(4, 0))

        self._progress_var = tk.DoubleVar()
        ttk.Progressbar(frm, variable=self._progress_var, maximum=100).pack(fill="x", pady=2)

        self._status_var = tk.StringVar(value="待機中")
        tk.Label(frm, textvariable=self._status_var).pack()

        self._open_btn = tk.Button(frm, text="結果を見る", command=self._open_output_dir,
                                   state="disabled")
        self._open_btn.pack(fill="x", pady=(4, 0))

        self._thumb_label = tk.Label(frm, text="（生成後ここに表示）", bg="#ddd")
        self._thumb_label.pack(pady=4)

    # ─────────────────────────────────────────
    # プロンプト同期
    # ─────────────────────────────────────────
    def _restore_session(self):
        """前回の作業内容を復元する。なければ negative.txt をフォールバックで読む。"""
        if SESSION_STATE_PATH.exists():
            try:
                with open(SESSION_STATE_PATH, encoding="utf-8") as f:
                    state = json.load(f)
                for cat in ALL_CATS:
                    if cat in state:
                        self._panels[cat].set_text(state[cat].get("positive", ""))
                        self._panels[cat].set_negative(state[cat].get("negative", ""))
                self._current_style = state.get("_current_style")
                if self._current_style:
                    self._update_style_label()
                return
            except Exception:
                pass
        # フォールバック: negative.txt をBaseのNegativeに読み込む
        neg_path = BASE_DIR / "prompts" / "negative.txt"
        if neg_path.exists():
            self._panels[BASE_CAT].set_negative(neg_path.read_text(encoding="utf-8").strip())

    def _save_session(self):
        """現在の作業内容をセッションファイルに保存する。"""
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        state = self._get_category_data()
        state["_current_style"] = self._current_style
        with open(SESSION_STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)

    def _update_style_label(self):
        if self._current_style:
            self._current_style_label.config(text=self._current_style, fg="black")
        else:
            self._current_style_label.config(text="（なし）", fg="gray")

    def _on_close(self):
        self._save_session()
        self.destroy()

    def _get_category_data(self) -> dict[str, dict[str, str]]:
        return {cat: {"positive": self._panels[cat].get_text(),
                      "negative": self._panels[cat].get_negative()} for cat in ALL_CATS}

    def _get_category_texts(self) -> dict[str, str]:
        return {cat: self._panels[cat].get_text() for cat in ALL_CATS}

    def _get_combined_negative(self) -> str:
        parts = [self._panels[cat].get_negative() for cat in ALL_CATS if self._panels[cat].get_negative()]
        return ", ".join(parts)

    def _build_prompt(self) -> str:
        return prompt_builder.build_positive_prompt(
            self._get_category_texts(), [], self._cat_order)

    def _get_final_positive(self) -> str:
        return self._build_prompt()

    # ─────────────────────────────────────────
    # スタイル保存・ロード
    # ─────────────────────────────────────────
    def _save_style_full(self):
        name = simpledialog.askstring("スタイルを保存", "スタイル名を入力してください:", parent=self)
        if not name or not name.strip():
            return
        styles.save_style(STYLES_DIR, name.strip(), self._get_category_data())
        self._current_style = name.strip()
        self._update_style_label()
        self._refresh_style_tab()
        self._sync_style_preview(name.strip())
        messagebox.showinfo("保存完了", f"スタイル「{name.strip()}」を保存しました。")

    def _overwrite_style_full(self):
        dlg = StylePickDialog(self, STYLES_DIR, filter_cat=None,
                              title="上書き保存するスタイルを選択", ok_label="上書き保存",
                              default_name=self._current_style)
        if dlg.result is None:
            return
        styles.save_style(STYLES_DIR, dlg.result, self._get_category_data())
        self._current_style = dlg.result
        self._refresh_style_tab()
        self._sync_style_preview(dlg.result)
        messagebox.showinfo("上書き完了", f"スタイル「{dlg.result}」を上書き保存しました。")

    def _load_style_full(self):
        dlg = StylePickDialog(self, STYLES_DIR, filter_cat=None, default_name=self._current_style)
        if dlg.result is None:
            return
        data = styles.load_style(STYLES_DIR, dlg.result)
        for cat in ALL_CATS:
            cat_data = data.get(cat, {})
            self._panels[cat].set_text(cat_data.get("positive", ""))
            self._panels[cat].set_negative(cat_data.get("negative", ""))
        self._current_style = dlg.result
        self._update_style_label()
        self.update_idletasks()

    # ─────────────────────────────────────────
    # 設定保存
    # ─────────────────────────────────────────
    def _save_settings(self):
        self._cfg["forge_url"] = self._url_var.get()
        self._cfg["output_dir"] = self._output_var.get()
        self._cfg["auth_username"] = self._auth_user_var.get()
        self._cfg["auth_password"] = self._auth_pass_var.get()
        _rw, _rh = _parse_resolution(self._resolution_var.get())
        self._cfg["generation"] = {
            "width": _rw,
            "height": _rh,
            "steps": int(self._gen_vars["steps"].get()),
            "cfg_scale": float(self._gen_vars["cfg_scale"].get()),
            "sampler_name": self._sampler_var.get(),
            "seed": int(self._gen_vars["seed"].get()),
            "count": max(1, min(10, int(self._count_var.get()))),
        }
        save_config(self._cfg)
        messagebox.showinfo("保存完了", "生成設定を保存しました。")

    # ─────────────────────────────────────────
    # 生成
    # ─────────────────────────────────────────
    def _browse_output(self):
        path = filedialog.askdirectory(title="保存先を選択")
        if path:
            self._output_var.set(path)

    def _open_output_dir(self):
        if self._last_output_dir and self._last_output_dir.exists():
            os.startfile(self._last_output_dir)

    def _check_connection(self):
        url = self._url_var.get()
        ok = api.check_connection(url, self._auth_user_var.get(), self._auth_pass_var.get())
        self._conn_label.config(
            text="● 接続OK" if ok else "● 接続不可",
            fg="green" if ok else "red",
        )

    def _start_generate(self):
        if self._generating:
            return
        prompt = self._get_final_positive()
        if not prompt:
            messagebox.showwarning("プロンプト未入力", "プロンプトを入力してください。")
            return
        try:
            count = max(1, min(10, int(self._count_var.get())))
        except Exception:
            messagebox.showerror("エラー", "生成枚数は1〜10の整数で入力してください。")
            return

        self._generating = True
        self._stop_requested = False
        self._gen_btn.config(state="disabled")
        self._stop_btn.config(state="normal")
        self._open_btn.config(state="disabled")
        self._progress_var.set(0)
        self._status_var.set("生成中...")

        # 開始時刻でフォルダ名を決定
        session_dt = datetime.now().strftime("%Y-%m-%d-%H%M")
        url = self._url_var.get()
        auth_user = self._auth_user_var.get()
        auth_pass = self._auth_pass_var.get()
        threading.Thread(
            target=self._generate_thread,
            args=(prompt, count, url, session_dt, auth_user, auth_pass),
            daemon=True,
        ).start()
        self._poll_progress(url, auth_user, auth_pass)

    def _poll_progress(self, url: str, auth_user: str = "", auth_pass: str = ""):
        if not self._generating:
            return
        prog = api.get_progress(url, auth_user, auth_pass)
        if prog:
            step = prog["step"]
            total = prog["total_steps"]
            pct = prog["progress"] * 100
            eta = prog["eta"]
            if total > 0:
                self._status_var.set(f"生成中... {step}/{total} step  残り {eta:.1f}s")
            else:
                self._status_var.set(f"生成中... {pct:.0f}%  残り {eta:.1f}s")
            self._progress_var.set(pct)
        self.after(500, self._poll_progress, url, auth_user, auth_pass)

    def _generate_thread(self, prompt: str, count: int, url: str, session_dt: str, auth_user: str = "", auth_pass: str = ""):
        output_dir = Path(self._output_var.get()) / session_dt
        output_dir.mkdir(parents=True, exist_ok=True)
        self._last_output_dir = output_dir

        params = {
            "prompt": prompt,
            "negative_prompt": self._get_combined_negative(),
            "seed": int(self._gen_vars["seed"].get()),
            "width": _parse_resolution(self._resolution_var.get())[0],
            "height": _parse_resolution(self._resolution_var.get())[1],
            "steps": int(self._gen_vars["steps"].get()),
            "cfg_scale": float(self._gen_vars["cfg_scale"].get()),
            "sampler_name": self._sampler_var.get(),
            "batch_size": 1,
            "n_iter": 1,
        }

        # プロンプトをテキストファイルとして保存
        prompt_dir = output_dir / "prompts"
        prompt_dir.mkdir(exist_ok=True)
        (prompt_dir / "positive.txt").write_text(params["prompt"], encoding="utf-8")
        (prompt_dir / "negative.txt").write_text(params["negative_prompt"], encoding="utf-8")

        history_path = BASE_DIR / "history.jsonl"
        generated = 0
        serial = 1

        for _ in range(count):
            if self._stop_requested:
                break
            try:
                results = api.generate(url, params, auth_user, auth_pass)
                for r in results:
                    seed = r["seed"]
                    filename = output_dir / f"{session_dt}_{serial:03d}_seed_{seed}.png"
                    filename.write_bytes(r["image_bytes"])
                    with open(history_path, "a", encoding="utf-8") as f:
                        json.dump({"time": datetime.now().isoformat(),
                                   "seed": seed, "file": str(filename)},
                                  f, ensure_ascii=False)
                        f.write("\n")
                    generated += 1
                    serial += 1
                    self.after(0, self._on_image_saved, filename, generated, count)
            except Exception as e:
                import requests.exceptions
                if isinstance(e, requests.exceptions.Timeout):
                    w, h = params["width"], params["height"]
                    msg = (f"タイムアウトしました。\n"
                           f"解像度: {w}×{h}  /  生成枚数: {count} 枚\n\n"
                           f"タイムアウト時間を延ばすか、解像度・枚数を下げてください。")
                else:
                    msg = str(e)
                self.after(0, self._on_generate_error, msg)
                break

        self.after(0, self._on_generate_done, generated)

    def _on_image_saved(self, filepath: Path, done: int, total: int):
        self._status_var.set(f"{done}/{total} 枚完了")
        self._progress_var.set(done / total * 100)
        self._show_thumbnail(filepath)

    def _on_generate_error(self, msg: str):
        self._status_var.set(f"エラー: {msg}")
        messagebox.showerror("生成エラー", msg)
        self._finish_generate()

    def _on_generate_done(self, count: int):
        self._status_var.set(f"完了: {count} 枚生成しました")
        self._progress_var.set(100)
        self._finish_generate()
        self._open_btn.config(state="normal")

    def _request_stop(self):
        self._stop_requested = True
        self._status_var.set("中断中...")
        self._stop_btn.config(state="disabled")

    def _finish_generate(self):
        self._generating = False
        self._stop_requested = False
        self._gen_btn.config(state="normal")
        self._stop_btn.config(state="disabled")

    def _show_thumbnail(self, filepath: Path):
        try:
            from PIL import Image, ImageTk
            img = Image.open(filepath)
            w = self._thumb_label.winfo_width() or 280
            img.thumbnail((w, w))
            photo = ImageTk.PhotoImage(img)
            self._thumb_label.config(image=photo, text="", width=photo.width(), height=photo.height())
            self._thumb_label._photo = photo
        except ImportError:
            self._thumb_label.config(text=f"保存: {filepath.name}")
        except Exception as e:
            self._thumb_label.config(text=f"表示エラー: {e}")
