# sd-seed-harvest
stable-diffusion-apiを叩くクライアントツール

## 主な機能
- txt2imgのAPIコール
- プロンプト管理システム
  - プロンプトの保存、ロード、修正
  - プロンプト群をスタイルとして管理

## 起動
### PyInstallerをインストール（未インストールの場合）
```
pip install pyinstaller
```

### exe化（1ファイルにまとめる場合）
```
pyinstaller --onefile main.py
```

### GUIアプリでコンソールを出したくない場合
```
pyinstaller --onefile --noconsole main.py
```