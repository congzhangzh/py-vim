"""Every string py-vim shows people, in English, Chinese, Japanese and French.

    from py_vim.ui.i18n import t, set_lang
    t("menu.file")                       # "File" / "文件" / "ファイル" / "Fichier"
    t("status.pos", line=3, col=7)       # "Ln 3, Col 7"

The language: `--lang en|zh|ja|fr`, else the environment (LC_ALL, LC_MESSAGES, LANG, LANGUAGE:
zh_CN.UTF-8 -> zh), else English. A key missing in a language falls back to English, a key
missing everywhere shows itself (so a gap is seen, never a crash). Vim's own messages (E492 …)
are the engine's and ex's; they come through as they are.
"""
from __future__ import annotations

import os

LANGS = ("en", "zh", "ja", "fr")

_T: dict[str, dict[str, str]] = {
    "en": {
        "menu.file": "File", "menu.edit": "Edit", "menu.search": "Search", "menu.view": "View",
        "menu.options": "Options", "menu.help": "Help",
        "btn.help": "Help", "btn.save": "Save", "btn.open": "Open", "btn.find": "Find",
        "btn.menu": "Menu", "btn.quit": "Quit", "btn.normal": "Normal", "btn.cancel": "Cancel",
        "btn.copy": "Copy", "btn.cut": "Cut", "btn.indent": "Indent", "btn.run": "Run",
        "btn.complete": "Complete", "btn.goto": "Go to",
        "mode.normal": "NORMAL", "mode.insert": "INSERT", "mode.replace": "REPLACE",
        "mode.visual": "VISUAL", "mode.visual_line": "V-LINE", "mode.visual_block": "V-BLOCK",
        "mode.cmdline": "COMMAND", "mode.op_pending": "NORMAL", "mode.simple": "SIMPLE",
        "status.pos": "Ln {line}, Col {col}",
        "title.noname": "[No Name]",
        "msg.ctrl_c": "Type  :qa!  and press <Enter> to abandon all changes and exit",
        "msg.saved": "\"{name}\" {lines}L written",
        "msg.no_name": "E32: No file name",
        "msg.fake": "py-vim UI preview: the editing engine is not built in yet",
    },
    "zh": {
        "menu.file": "文件", "menu.edit": "编辑", "menu.search": "搜索", "menu.view": "视图",
        "menu.options": "选项", "menu.help": "帮助",
        "btn.help": "帮助", "btn.save": "保存", "btn.open": "打开", "btn.find": "查找",
        "btn.menu": "菜单", "btn.quit": "退出", "btn.normal": "普通", "btn.cancel": "取消",
        "btn.copy": "复制", "btn.cut": "剪切", "btn.indent": "缩进", "btn.run": "执行",
        "btn.complete": "补全", "btn.goto": "跳转",
        "mode.normal": "普通", "mode.insert": "插入", "mode.replace": "替换",
        "mode.visual": "可视", "mode.visual_line": "可视行", "mode.visual_block": "可视块",
        "mode.cmdline": "命令", "mode.op_pending": "普通", "mode.simple": "简单",
        "status.pos": "行 {line}，列 {col}",
        "title.noname": "[未命名]",
        "msg.ctrl_c": "输入  :qa!  并按 <Enter> 放弃所有修改并退出",
        "msg.saved": "\"{name}\" 已写入 {lines} 行",
        "msg.no_name": "E32: 没有文件名",
        "msg.fake": "py-vim 界面预览：编辑引擎尚未接入",
    },
    "ja": {
        "menu.file": "ファイル", "menu.edit": "編集", "menu.search": "検索", "menu.view": "表示",
        "menu.options": "オプション", "menu.help": "ヘルプ",
        "btn.help": "ヘルプ", "btn.save": "保存", "btn.open": "開く", "btn.find": "検索",
        "btn.menu": "メニュー", "btn.quit": "終了", "btn.normal": "ノーマル", "btn.cancel": "取消",
        "btn.copy": "コピー", "btn.cut": "切り取り", "btn.indent": "字下げ", "btn.run": "実行",
        "btn.complete": "補完", "btn.goto": "移動",
        "mode.normal": "ノーマル", "mode.insert": "挿入", "mode.replace": "置換",
        "mode.visual": "ビジュアル", "mode.visual_line": "行選択", "mode.visual_block": "矩形選択",
        "mode.cmdline": "コマンド", "mode.op_pending": "ノーマル", "mode.simple": "シンプル",
        "status.pos": "{line} 行, {col} 列",
        "title.noname": "[無名]",
        "msg.ctrl_c": "すべての変更を破棄して終了するには  :qa!  と入力し <Enter> を押してください",
        "msg.saved": "\"{name}\" {lines} 行書き込みました",
        "msg.no_name": "E32: ファイル名がありません",
        "msg.fake": "py-vim UI プレビュー: 編集エンジンはまだ組み込まれていません",
    },
    "fr": {
        "menu.file": "Fichier", "menu.edit": "Édition", "menu.search": "Recherche",
        "menu.view": "Affichage", "menu.options": "Options", "menu.help": "Aide",
        "btn.help": "Aide", "btn.save": "Enregistrer", "btn.open": "Ouvrir", "btn.find": "Chercher",
        "btn.menu": "Menu", "btn.quit": "Quitter", "btn.normal": "Normal", "btn.cancel": "Annuler",
        "btn.copy": "Copier", "btn.cut": "Couper", "btn.indent": "Indenter", "btn.run": "Exécuter",
        "btn.complete": "Compléter", "btn.goto": "Aller à",
        "mode.normal": "NORMAL", "mode.insert": "INSERTION", "mode.replace": "REMPLACEMENT",
        "mode.visual": "VISUEL", "mode.visual_line": "V-LIGNE", "mode.visual_block": "V-BLOC",
        "mode.cmdline": "COMMANDE", "mode.op_pending": "NORMAL", "mode.simple": "SIMPLE",
        "status.pos": "Li {line}, Col {col}",
        "title.noname": "[Sans nom]",
        "msg.ctrl_c": "Tapez  :qa!  puis <Entrée> pour abandonner les modifications et quitter",
        "msg.saved": "\"{name}\" {lines}L écrites",
        "msg.no_name": "E32: Pas de nom de fichier",
        "msg.fake": "Aperçu de l'interface py-vim : le moteur d'édition n'est pas encore branché",
    },
}

_lang = "en"


def detect(env: dict[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    for var in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        v = env.get(var, "")
        for part in v.split(":"):
            code = part.split(".")[0].split("_")[0].lower()
            if code in LANGS:
                return code
            if part and code not in ("c", "posix", ""):
                break                    # a real locale we have no strings for: English
    return "en"


def set_lang(lang: str | None) -> str:
    """Set the language (None: from the environment); returns the one in use."""
    global _lang
    lang = (lang or detect()).lower()[:2]
    _lang = lang if lang in LANGS else "en"
    return _lang


def lang() -> str:
    return _lang


def t(key: str, **kw: object) -> str:
    s = _T[_lang].get(key) or _T["en"].get(key) or key
    return s.format(**kw) if kw else s


def keys() -> dict[str, set[str]]:
    """Each language's keys (for the test that no language lacks one)."""
    return {k: set(v) for k, v in _T.items()}
