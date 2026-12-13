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

# batch 2: the menus, the overview, About (merged into _T below)
_MORE: dict[str, dict[str, str]] = {
    "en": {
        "mi.open": "Open…", "mi.save": "Save", "mi.quit": "Quit", "mi.undo": "Undo", "mi.redo": "Redo",
        "mi.cut": "Cut", "mi.copy": "Copy", "mi.paste": "Paste", "mi.select_all": "Select all",
        "mi.find": "Find…", "mi.replace": "Replace…", "mi.goto": "Go to line…", "mi.split": "Split",
        "mi.numbers": "Line numbers", "mi.relative": "Relative numbers", "mi.wrap": "Wrap long lines",
        "mi.menubar": "Menu bar", "mi.simple": "Simple mode (no Vim keys)", "mi.theme_blue": "Blue theme",
        "mi.theme_dark": "Dark theme", "mi.theme_light": "Light theme", "mi.overview": "Overview",
        "mi.about": "About py-vim",
        "ov.title": "Overview", "ov.vim": "Vim keys", "ov.simple_mode": "Simple mode", "ov.close": "close",
        "ov.move": "Move", "ov.edit": "Edit", "ov.select": "Select", "ov.search": "Search",
        "ov.files": "Files", "ov.windows": "Windows and tabs", "ov.agents": "With agents",
        "ov.mouse": "Mouse", "ov.vimkeys": "Vim keys",
        "ov.hjkl": "left, down, up, right", "ov.words": "next word, back, word end",
        "ov.line": "line start, first letter, end", "ov.file_ends": "first line, last line",
        "ov.goto": "go to line 42", "ov.half": "half a page down, up", "ov.match": "the matching bracket",
        "ov.insert": "type before, after, on a new line", "ov.normal": "back to Normal mode",
        "ov.delete": "delete a letter, a line", "ov.change": "change a word",
        "ov.yank_put": "copy a line, paste after, before", "ov.undo": "undo, redo",
        "ov.repeat": "repeat the last change", "ov.indent": "indent, unindent",
        "ov.visual": "select letters, lines, a block", "ov.vis_ops": "copy, cut, change it",
        "ov.vis_indent": "indent it", "ov.find": "find forward, backward", "ov.next": "next, previous",
        "ov.star": "the word under the cursor", "ov.subst": "replace every a with b",
        "ov.save": "save", "ov.quit": "quit, quit without saving", "ov.save_quit": "save and quit",
        "ov.open": "open a file", "ov.open_line": "open it at line 42",
        "ov.split": "split across, side by side", "ov.next_win": "the next window",
        "ov.tabs": "a new tab, the next tab", "ov.changes": "next, previous changed line",
        "ov.jump": "open where an agent points", "ov.click": "put the cursor there",
        "ov.drag": "select", "ov.word_line": "select a word, a line", "ov.wheel": "scroll",
        "ov.right": "Cut, Copy, Paste", "ov.arrows": "move", "ov.home_end": "line start, end",
        "ov.pages": "a page up, down", "ov.type": "type to write", "ov.shift_select": "select",
        "ov.select_all": "select all", "ov.cut_copy_paste": "cut, copy, paste",
        "ov.replace": "replace", "ov.quit_ask": "quit (asks when unsaved)",
        "ov.to_vim": "click: Vim keys", "ov.menu": "the menus",
        "about.title": "About py-vim", "about.ok": "OK", "ov.more": "a wider window shows more",
    },
    "zh": {
        "mi.open": "打开…", "mi.save": "保存", "mi.quit": "退出", "mi.undo": "撤销", "mi.redo": "重做",
        "mi.cut": "剪切", "mi.copy": "复制", "mi.paste": "粘贴", "mi.select_all": "全选",
        "mi.find": "查找…", "mi.replace": "替换…", "mi.goto": "跳到行…", "mi.split": "分割窗口",
        "mi.numbers": "行号", "mi.relative": "相对行号", "mi.wrap": "长行折行",
        "mi.menubar": "菜单栏", "mi.simple": "简单模式（不用 Vim 键）", "mi.theme_blue": "蓝色主题",
        "mi.theme_dark": "深色主题", "mi.theme_light": "浅色主题", "mi.overview": "速览",
        "mi.about": "关于 py-vim",
        "ov.title": "速览", "ov.vim": "Vim 键", "ov.simple_mode": "简单模式", "ov.close": "关闭",
        "ov.move": "移动", "ov.edit": "编辑", "ov.select": "选择", "ov.search": "搜索",
        "ov.files": "文件", "ov.windows": "窗口和标签页", "ov.agents": "与智能体协作",
        "ov.mouse": "鼠标", "ov.vimkeys": "Vim 键",
        "ov.hjkl": "左、下、上、右", "ov.words": "下一个词、上一个词、词尾",
        "ov.line": "行首、第一个字、行尾", "ov.file_ends": "第一行、最后一行",
        "ov.goto": "跳到第 42 行", "ov.half": "向下、向上半页", "ov.match": "匹配的括号",
        "ov.insert": "在前、在后、在新行输入", "ov.normal": "回到普通模式",
        "ov.delete": "删除一个字、一行", "ov.change": "修改一个词",
        "ov.yank_put": "复制一行，粘贴到后面、前面", "ov.undo": "撤销、重做",
        "ov.repeat": "重复上次修改", "ov.indent": "缩进、取消缩进",
        "ov.visual": "选择字、行、矩形块", "ov.vis_ops": "复制、剪切、修改选中内容",
        "ov.vis_indent": "缩进选中内容", "ov.find": "向后、向前查找", "ov.next": "下一个、上一个",
        "ov.star": "光标下的词", "ov.subst": "把所有 a 替换成 b",
        "ov.save": "保存", "ov.quit": "退出、不保存退出", "ov.save_quit": "保存并退出",
        "ov.open": "打开文件", "ov.open_line": "打开并跳到第 42 行",
        "ov.split": "上下分割、左右分割", "ov.next_win": "下一个窗口",
        "ov.tabs": "新标签页、下一个标签页", "ov.changes": "下一处、上一处修改",
        "ov.jump": "打开智能体指出的位置", "ov.click": "把光标放到那里",
        "ov.drag": "选择", "ov.word_line": "选择一个词、一行", "ov.wheel": "滚动",
        "ov.right": "剪切、复制、粘贴", "ov.arrows": "移动", "ov.home_end": "行首、行尾",
        "ov.pages": "向上、向下翻页", "ov.type": "直接输入", "ov.shift_select": "选择",
        "ov.select_all": "全选", "ov.cut_copy_paste": "剪切、复制、粘贴",
        "ov.replace": "替换", "ov.quit_ask": "退出（未保存时会询问）",
        "ov.to_vim": "点击：切到 Vim 键", "ov.menu": "菜单",
        "about.title": "关于 py-vim", "about.ok": "确定", "ov.more": "窗口更宽可显示更多",
    },
    "ja": {
        "mi.open": "開く…", "mi.save": "保存", "mi.quit": "終了", "mi.undo": "元に戻す", "mi.redo": "やり直し",
        "mi.cut": "切り取り", "mi.copy": "コピー", "mi.paste": "貼り付け", "mi.select_all": "すべて選択",
        "mi.find": "検索…", "mi.replace": "置換…", "mi.goto": "行へ移動…", "mi.split": "ウィンドウ分割",
        "mi.numbers": "行番号", "mi.relative": "相対行番号", "mi.wrap": "長い行を折り返す",
        "mi.menubar": "メニューバー", "mi.simple": "シンプルモード（Vim キーなし）", "mi.theme_blue": "青のテーマ",
        "mi.theme_dark": "ダークテーマ", "mi.theme_light": "ライトテーマ", "mi.overview": "早見表",
        "mi.about": "py-vim について",
        "ov.title": "早見表", "ov.vim": "Vim キー", "ov.simple_mode": "シンプルモード", "ov.close": "閉じる",
        "ov.move": "移動", "ov.edit": "編集", "ov.select": "選択", "ov.search": "検索",
        "ov.files": "ファイル", "ov.windows": "ウィンドウとタブ", "ov.agents": "エージェントと",
        "ov.mouse": "マウス", "ov.vimkeys": "Vim キー",
        "ov.hjkl": "左、下、上、右", "ov.words": "次の単語、前の単語、単語の末尾",
        "ov.line": "行頭、最初の文字、行末", "ov.file_ends": "最初の行、最後の行",
        "ov.goto": "42 行目へ", "ov.half": "半ページ下、上", "ov.match": "対応する括弧",
        "ov.insert": "前、後、新しい行に入力", "ov.normal": "ノーマルモードに戻る",
        "ov.delete": "一文字、一行を削除", "ov.change": "単語を変更",
        "ov.yank_put": "一行コピー、後、前に貼り付け", "ov.undo": "元に戻す、やり直し",
        "ov.repeat": "直前の変更を繰り返す", "ov.indent": "字下げ、字下げ解除",
        "ov.visual": "文字、行、矩形を選択", "ov.vis_ops": "コピー、切り取り、変更",
        "ov.vis_indent": "選択を字下げ", "ov.find": "前方、後方を検索", "ov.next": "次、前",
        "ov.star": "カーソル下の単語", "ov.subst": "すべての a を b に置換",
        "ov.save": "保存", "ov.quit": "終了、保存せず終了", "ov.save_quit": "保存して終了",
        "ov.open": "ファイルを開く", "ov.open_line": "42 行目で開く",
        "ov.split": "上下に分割、左右に分割", "ov.next_win": "次のウィンドウ",
        "ov.tabs": "新しいタブ、次のタブ", "ov.changes": "次、前の変更行",
        "ov.jump": "エージェントが示す場所を開く", "ov.click": "そこにカーソルを置く",
        "ov.drag": "選択", "ov.word_line": "単語、行を選択", "ov.wheel": "スクロール",
        "ov.right": "切り取り、コピー、貼り付け", "ov.arrows": "移動", "ov.home_end": "行頭、行末",
        "ov.pages": "1 ページ上、下", "ov.type": "そのまま入力", "ov.shift_select": "選択",
        "ov.select_all": "すべて選択", "ov.cut_copy_paste": "切り取り、コピー、貼り付け",
        "ov.replace": "置換", "ov.quit_ask": "終了（未保存なら確認）",
        "ov.to_vim": "クリック: Vim キーへ", "ov.menu": "メニュー",
        "about.title": "py-vim について", "about.ok": "OK", "ov.more": "ウィンドウを広げるともっと表示されます",
    },
    "fr": {
        "mi.open": "Ouvrir…", "mi.save": "Enregistrer", "mi.quit": "Quitter", "mi.undo": "Annuler",
        "mi.redo": "Rétablir", "mi.cut": "Couper", "mi.copy": "Copier", "mi.paste": "Coller",
        "mi.select_all": "Tout sélectionner", "mi.find": "Chercher…", "mi.replace": "Remplacer…",
        "mi.goto": "Aller à la ligne…", "mi.split": "Diviser", "mi.numbers": "Numéros de ligne",
        "mi.relative": "Numéros relatifs", "mi.wrap": "Couper les lignes longues",
        "mi.menubar": "Barre de menus", "mi.simple": "Mode simple (sans touches Vim)",
        "mi.theme_blue": "Thème bleu", "mi.theme_dark": "Thème sombre", "mi.theme_light": "Thème clair",
        "mi.overview": "Aide-mémoire", "mi.about": "À propos de py-vim",
        "ov.title": "Aide-mémoire", "ov.vim": "touches Vim", "ov.simple_mode": "mode simple",
        "ov.close": "fermer",
        "ov.move": "Se déplacer", "ov.edit": "Modifier", "ov.select": "Sélectionner",
        "ov.search": "Chercher", "ov.files": "Fichiers", "ov.windows": "Fenêtres et onglets",
        "ov.agents": "Avec les agents", "ov.mouse": "Souris", "ov.vimkeys": "Touches Vim",
        "ov.hjkl": "gauche, bas, haut, droite", "ov.words": "mot suivant, précédent, fin du mot",
        "ov.line": "début de ligne, première lettre, fin", "ov.file_ends": "première, dernière ligne",
        "ov.goto": "aller à la ligne 42", "ov.half": "une demi-page vers le bas, le haut",
        "ov.match": "la parenthèse correspondante",
        "ov.insert": "écrire avant, après, sur une nouvelle ligne", "ov.normal": "revenir au mode Normal",
        "ov.delete": "effacer une lettre, une ligne", "ov.change": "changer un mot",
        "ov.yank_put": "copier une ligne, coller après, avant", "ov.undo": "annuler, rétablir",
        "ov.repeat": "répéter la dernière modification", "ov.indent": "indenter, désindenter",
        "ov.visual": "sélectionner lettres, lignes, un bloc", "ov.vis_ops": "la copier, couper, changer",
        "ov.vis_indent": "l'indenter", "ov.find": "chercher en avant, en arrière",
        "ov.next": "suivant, précédent", "ov.star": "le mot sous le curseur",
        "ov.subst": "remplacer chaque a par b",
        "ov.save": "enregistrer", "ov.quit": "quitter, quitter sans enregistrer",
        "ov.save_quit": "enregistrer et quitter", "ov.open": "ouvrir un fichier",
        "ov.open_line": "l'ouvrir à la ligne 42", "ov.split": "diviser en haut/bas, côte à côte",
        "ov.next_win": "la fenêtre suivante", "ov.tabs": "nouvel onglet, onglet suivant",
        "ov.changes": "ligne changée suivante, précédente", "ov.jump": "ouvrir là où un agent pointe",
        "ov.click": "y placer le curseur", "ov.drag": "sélectionner",
        "ov.word_line": "sélectionner un mot, une ligne", "ov.wheel": "défiler",
        "ov.right": "Couper, Copier, Coller", "ov.arrows": "se déplacer",
        "ov.home_end": "début, fin de ligne", "ov.pages": "une page vers le haut, le bas",
        "ov.type": "taper pour écrire", "ov.shift_select": "sélectionner",
        "ov.select_all": "tout sélectionner", "ov.cut_copy_paste": "couper, copier, coller",
        "ov.replace": "remplacer", "ov.quit_ask": "quitter (demande si non enregistré)",
        "ov.to_vim": "clic : touches Vim", "ov.menu": "les menus",
        "about.title": "À propos de py-vim", "about.ok": "OK", "ov.more": "une fenêtre plus large en montre plus",
    },
}
_BATCH3: dict[str, dict[str, str]] = {
    "en": {"mi.syntax": "Syntax colours", "mi.debug": "Debug overlay", "mi.whatsnew": "What's new",
           "mi.whatsnew_auto": "Show what's new after an update", "wn.title": "What's new in py-vim {version}",
           "wn.close": "any key closes",
           "bn.changed": '"{name}" changed on disk, and you have unsaved changes',
           "bn.deleted": '"{name}" was deleted on disk, and you have unsaved changes',
           "bn.compared": '"{name}": yours and the disk side by side, then keep or take',
           "bn.swap": '"{name}": unsaved work ({lines} lines) from a session that ended {when}',
           "bn.keep": "Keep mine", "bn.take": "Take theirs", "bn.compare": "Compare",
           "bn.recover": "Recover", "bn.discard": "Discard"},
    "zh": {"mi.syntax": "语法着色", "mi.debug": "调试信息", "mi.whatsnew": "新功能",
           "mi.whatsnew_auto": "更新后显示新功能", "wn.title": "py-vim {version} 新功能",
           "wn.close": "按任意键关闭",
           "bn.changed": "“{name}”在磁盘上被改动了，而你有未保存的修改",
           "bn.deleted": "“{name}”在磁盘上被删除了，而你有未保存的修改",
           "bn.compared": "“{name}”：你的版本和磁盘上的并排显示，然后选保留或采用",
           "bn.swap": "“{name}”：上次会话 {when} 意外结束，留下未保存的内容（{lines} 行）",
           "bn.keep": "保留我的", "bn.take": "采用磁盘的", "bn.compare": "比较",
           "bn.recover": "恢复", "bn.discard": "丢弃"},
    "ja": {"mi.syntax": "構文の色", "mi.debug": "デバッグ表示", "mi.whatsnew": "新機能",
           "mi.whatsnew_auto": "更新後に新機能を表示", "wn.title": "py-vim {version} の新機能",
           "wn.close": "何かキーを押すと閉じます",
           "bn.changed": "「{name}」がディスク上で変更されました（未保存の変更があります）",
           "bn.deleted": "「{name}」がディスク上で削除されました（未保存の変更があります）",
           "bn.compared": "「{name}」：自分の版とディスクの版を並べて表示、保持か採用を選択",
           "bn.swap": "「{name}」：{when} に終了したセッションの未保存の内容（{lines} 行）",
           "bn.keep": "自分のを保持", "bn.take": "ディスクのを採用", "bn.compare": "比較",
           "bn.recover": "復元", "bn.discard": "破棄"},
    "fr": {"mi.syntax": "Couleurs de syntaxe", "mi.debug": "Infos de débogage", "mi.whatsnew": "Nouveautés",
           "mi.whatsnew_auto": "Montrer les nouveautés après une mise à jour",
           "wn.title": "Nouveautés de py-vim {version}", "wn.close": "une touche pour fermer",
           "bn.changed": "« {name} » a changé sur le disque, et vous avez des modifications non enregistrées",
           "bn.deleted": "« {name} » a été supprimé du disque, et vous avez des modifications non enregistrées",
           "bn.compared": "« {name} » : votre version et celle du disque côte à côte, puis garder ou prendre",
           "bn.swap": "« {name} » : travail non enregistré ({lines} lignes) d'une session terminée le {when}",
           "bn.keep": "Garder la mienne", "bn.take": "Prendre le disque", "bn.compare": "Comparer",
           "bn.recover": "Récupérer", "bn.discard": "Abandonner"},
}
for _l, _d in _BATCH3.items():
    _MORE[_l].update(_d)
_NATIVE = {"lang.en": "English", "lang.zh": "中文", "lang.ja": "日本語", "lang.fr": "Français"}
for _l, _d in _MORE.items():
    _T[_l].update(_d)
    _T[_l].update(_NATIVE)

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
