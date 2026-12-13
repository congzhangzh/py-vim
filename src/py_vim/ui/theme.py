"""The looks: "blue" (the default: the MS-DOS Editor's blue page, grey bars), "dark" and "light".

A theme maps a role ("text", "menubar", "key" …) to a Style. The colours are 24-bit; the
renderer brings them to 256 or 16 colours for an older terminal (term/render.py), so a theme
is written once. The blue theme is built on the VGA's own 16 colours (the DOS Editor's), so on
a 16-colour terminal it is exactly the DOS look, never a muddy guess.
"""
from __future__ import annotations

from py_vim.term.screen import Style, intern

# the VGA colours by name (term/render.py VGA16)
BLACK, BLUE, GREEN, CYAN, RED, MAGENTA = 0x000000, 0x0000AA, 0x00AA00, 0x00AAAA, 0xAA0000, 0xAA00AA
BROWN, GREY, DARKGREY, LBLUE, LGREEN, LCYAN = 0xAA5500, 0xAAAAAA, 0x555555, 0x5555FF, 0x55FF55, 0x55FFFF
LRED, LMAGENTA, YELLOW, WHITE = 0xFF5555, 0xFF55FF, 0xFFFF55, 0xFFFFFF

ROLES = (
    "text",          # the page and its text
    "nontext",       # ~ past the end, ^X for a control character, > for a wide one cut by a wrap
    "title",         # the window's top rule
    "title_name",    # the file name in it (the current window)
    "title_name_nc", # the file name in another window
    "gutter",        # line numbers
    "gutter_cur",    # the cursor line's number
    "sign_add", "sign_change", "sign_delete",   # io's change marks
    "visual",        # the selection
    "scroll", "scroll_thumb",                   # the scroll bar's track and thumb (and arrows)
    "menubar", "menubar_hot",                   # the menu bar, the Alt+letter of each menu
    "bar", "bar_key", "bar_dim",                # the bottom bar, a button's key, the motto
    "status", "status_unsaved",                 # the clickable status, the unsaved dot
    "mode_normal", "mode_insert", "mode_visual", "mode_replace", "mode_cmdline", "mode_simple",
    "cmdline", "msg_error", "msg_warning", "showcmd",
    "menu", "menu_key", "menu_title", "menu_sel", "menu_sel_hot", "menu_sel_key", "shadow",  # drop-downs
    "ov_text", "ov_head", "ov_slogan", "ov_title", "ov_key",                               # the overview
    "syn_comment", "syn_string", "syn_number", "syn_keyword", "syn_constant", "syn_function",
    "syn_builtin", "syn_preproc", "syn_error", "syn_add", "syn_delete",                     # colours
    "tabline", "tabline_sel", "debug", "banner", "banner_key",
)


def _blue() -> dict[str, Style]:
    page = BLUE
    return {
        "text": Style(GREY, page),
        "nontext": Style(LBLUE, page),
        "title": Style(GREY, page),
        "title_name": Style(BLUE, GREY),
        "title_name_nc": Style(GREY, page),
        "gutter": Style(CYAN, page),
        "gutter_cur": Style(YELLOW, page, bold=True),
        "sign_add": Style(LGREEN, page), "sign_change": Style(YELLOW, page),
        "sign_delete": Style(LRED, page),
        "visual": Style(BLACK, CYAN),
        "scroll": Style(GREY, page), "scroll_thumb": Style(GREY, page),
        "menubar": Style(BLACK, GREY), "menubar_hot": Style(WHITE, GREY, bold=True),
        "bar": Style(BLACK, GREY), "bar_key": Style(BLACK, CYAN), "bar_dim": Style(DARKGREY, GREY),
        "status": Style(BLACK, GREY), "status_unsaved": Style(RED, GREY, bold=True),
        "mode_normal": Style(BLACK, CYAN, bold=True), "mode_insert": Style(WHITE, GREEN, bold=True),
        "mode_visual": Style(WHITE, MAGENTA, bold=True), "mode_replace": Style(WHITE, RED, bold=True),
        "mode_cmdline": Style(BLACK, YELLOW, bold=True), "mode_simple": Style(WHITE, BLUE, bold=True),
        "cmdline": Style(WHITE, page), "msg_error": Style(WHITE, RED, bold=True),
        "msg_warning": Style(YELLOW, page, bold=True), "showcmd": Style(GREY, page),
        "menu": Style(BLACK, GREY), "menu_key": Style(DARKGREY, GREY), "menu_title": Style(BLACK, GREY, bold=True),
        "menu_sel": Style(GREY, BLACK), "menu_sel_hot": Style(WHITE, BLACK, bold=True),
        "menu_sel_key": Style(GREY, BLACK), "shadow": Style(DARKGREY, BLACK),
        "ov_text": Style(GREY, page), "ov_head": Style(BLACK, GREY, bold=True),
        "ov_slogan": Style(DARKGREY, GREY), "ov_title": Style(YELLOW, page, bold=True),
        "ov_key": Style(LCYAN, page, bold=True),
        # syntax on blue: the VGA colours that read on it (16-colour terminals get exactly these)
        "syn_comment": Style(CYAN, page), "syn_string": Style(YELLOW, page),
        "syn_number": Style(LMAGENTA, page), "syn_keyword": Style(WHITE, page, bold=True),
        "syn_constant": Style(LMAGENTA, page, bold=True), "syn_function": Style(LGREEN, page),
        "syn_builtin": Style(LCYAN, page), "syn_preproc": Style(LRED, page),
        "syn_error": Style(WHITE, RED), "syn_add": Style(LGREEN, page), "syn_delete": Style(LRED, page),
        "tabline": Style(BLACK, CYAN), "tabline_sel": Style(WHITE, page, bold=True),
        "debug": Style(BLACK, LGREEN),
        "banner": Style(WHITE, RED, bold=True), "banner_key": Style(BLACK, GREY),
    }


def _dark() -> dict[str, Style]:
    bg, fg, bar = 0x1C1C1C, 0xD0D0D0, 0x3A3A3A
    return {
        "text": Style(fg, bg), "nontext": Style(0x5F87AF, bg),
        "title": Style(0x6C6C6C, bg), "title_name": Style(0x1C1C1C, 0xA8A8A8),
        "title_name_nc": Style(0x8A8A8A, bg),
        "gutter": Style(0x6C6C6C, bg), "gutter_cur": Style(0xFFD75F, bg, bold=True),
        "sign_add": Style(0x5FD75F, bg), "sign_change": Style(0xFFD75F, bg),
        "sign_delete": Style(0xFF5F5F, bg),
        "visual": Style(None, 0x3A5F87),
        "scroll": Style(0x4E4E4E, bg), "scroll_thumb": Style(0x8A8A8A, bg),
        "menubar": Style(fg, bar), "menubar_hot": Style(0xFFFFFF, bar, bold=True, underline=True),
        "bar": Style(fg, bar), "bar_key": Style(0x1C1C1C, 0x87AFD7), "bar_dim": Style(0x808080, bar),
        "status": Style(fg, bar), "status_unsaved": Style(0xFF8787, bar, bold=True),
        "mode_normal": Style(0x1C1C1C, 0x87AFD7, bold=True),
        "mode_insert": Style(0x1C1C1C, 0x87D787, bold=True),
        "mode_visual": Style(0x1C1C1C, 0xD7AFFF, bold=True),
        "mode_replace": Style(0x1C1C1C, 0xFF8787, bold=True),
        "mode_cmdline": Style(0x1C1C1C, 0xFFD787, bold=True),
        "mode_simple": Style(0x1C1C1C, 0xD0D0D0, bold=True),
        "cmdline": Style(fg, bg), "msg_error": Style(0xFFFFFF, 0xAF0000, bold=True),
        "msg_warning": Style(0xFFD75F, bg, bold=True), "showcmd": Style(0x8A8A8A, bg),
        "menu": Style(fg, bar), "menu_key": Style(0x9E9E9E, bar), "menu_title": Style(0xFFFFFF, bar, bold=True),
        "menu_sel": Style(0x1C1C1C, 0x87AFD7), "menu_sel_hot": Style(0x000000, 0x87AFD7, bold=True),
        "menu_sel_key": Style(0x1C1C1C, 0x87AFD7), "shadow": Style(0x4E4E4E, 0x080808),
        "ov_text": Style(fg, bg), "ov_head": Style(fg, bar, bold=True), "ov_slogan": Style(0x808080, bar),
        "ov_title": Style(0xFFD75F, bg, bold=True), "ov_key": Style(0x87D7FF, bg, bold=True),
        "syn_comment": Style(0x808080, bg), "syn_string": Style(0x98C379, bg),
        "syn_number": Style(0xD19A66, bg), "syn_keyword": Style(0xC678DD, bg, bold=True),
        "syn_constant": Style(0xD19A66, bg, bold=True), "syn_function": Style(0x61AFEF, bg),
        "syn_builtin": Style(0x56B6C2, bg), "syn_preproc": Style(0xE5C07B, bg),
        "syn_error": Style(0xFFFFFF, 0xAF0000), "syn_add": Style(0x98C379, bg), "syn_delete": Style(0xE06C75, bg),
        "tabline": Style(0xA8A8A8, 0x303030), "tabline_sel": Style(0xFFFFFF, bg, bold=True),
        "debug": Style(0x000000, 0x87D787),
        "banner": Style(0xFFFFFF, 0x870000, bold=True), "banner_key": Style(0x000000, 0xD0D0D0),
    }


def _light() -> dict[str, Style]:
    bg, fg, bar = 0xFFFFFF, 0x1C1C1C, 0xD0D0D0
    return {
        "text": Style(fg, bg), "nontext": Style(0x5F87D7, bg),
        "title": Style(0xA8A8A8, bg), "title_name": Style(0xFFFFFF, 0x5F5F87),
        "title_name_nc": Style(0x6C6C6C, bg),
        "gutter": Style(0x9E9E9E, bg), "gutter_cur": Style(0xAF5F00, bg, bold=True),
        "sign_add": Style(0x008700, bg), "sign_change": Style(0xAF8700, bg),
        "sign_delete": Style(0xD70000, bg),
        "visual": Style(None, 0xAFD7FF),
        "scroll": Style(0xBCBCBC, bg), "scroll_thumb": Style(0x808080, bg),
        "menubar": Style(fg, bar), "menubar_hot": Style(0x000000, bar, bold=True, underline=True),
        "bar": Style(fg, bar), "bar_key": Style(0xFFFFFF, 0x005F87), "bar_dim": Style(0x6C6C6C, bar),
        "status": Style(fg, bar), "status_unsaved": Style(0xD70000, bar, bold=True),
        "mode_normal": Style(0xFFFFFF, 0x005F87, bold=True),
        "mode_insert": Style(0xFFFFFF, 0x008700, bold=True),
        "mode_visual": Style(0xFFFFFF, 0x8700AF, bold=True),
        "mode_replace": Style(0xFFFFFF, 0xD70000, bold=True),
        "mode_cmdline": Style(0x000000, 0xFFD700, bold=True),
        "mode_simple": Style(0xFFFFFF, 0x5F5F87, bold=True),
        "cmdline": Style(fg, bg), "msg_error": Style(0xFFFFFF, 0xD70000, bold=True),
        "msg_warning": Style(0xAF5F00, bg, bold=True), "showcmd": Style(0x6C6C6C, bg),
        "menu": Style(fg, bar), "menu_key": Style(0x6C6C6C, bar), "menu_title": Style(0x000000, bar, bold=True),
        "menu_sel": Style(0xFFFFFF, 0x005F87), "menu_sel_hot": Style(0xFFFFFF, 0x005F87, bold=True),
        "menu_sel_key": Style(0xFFFFFF, 0x005F87), "shadow": Style(0x808080, 0x9E9E9E),
        "ov_text": Style(fg, bg), "ov_head": Style(fg, bar, bold=True), "ov_slogan": Style(0x6C6C6C, bar),
        "ov_title": Style(0xAF5F00, bg, bold=True), "ov_key": Style(0x005F87, bg, bold=True),
        "syn_comment": Style(0x8A8A8A, bg), "syn_string": Style(0x008700, bg),
        "syn_number": Style(0xAF5F00, bg), "syn_keyword": Style(0x8700AF, bg, bold=True),
        "syn_constant": Style(0xAF5F00, bg, bold=True), "syn_function": Style(0x005FAF, bg),
        "syn_builtin": Style(0x008787, bg), "syn_preproc": Style(0xAF0000, bg),
        "syn_error": Style(0xFFFFFF, 0xD70000), "syn_add": Style(0x008700, bg), "syn_delete": Style(0xD70000, bg),
        "tabline": Style(0x303030, 0xD0D0D0), "tabline_sel": Style(0x000000, bg, bold=True),
        "debug": Style(0x000000, 0xAFD7AF),
        "banner": Style(0xFFFFFF, 0xAF0000, bold=True), "banner_key": Style(0x000000, 0xE4E4E4),
    }


_BUILDERS = {"blue": _blue, "dark": _dark, "light": _light}
NAMES = tuple(_BUILDERS)
DEFAULT = "blue"


class Theme:
    def __init__(self, name: str = DEFAULT):
        if name not in _BUILDERS:
            name = DEFAULT
        self.name = name
        self.styles = {k: intern(v) for k, v in _BUILDERS[name]().items()}
        self._mix: dict[tuple[str, str], Style] = {}

    def __getitem__(self, role: str) -> Style:
        return self.styles[role]

    def over(self, role: str, base: str) -> Style:
        """`role`'s colours where it has them, `base`'s elsewhere (a selection over a sign)."""
        key = (role, base)
        s = self._mix.get(key)
        if s is None:
            a, b = self.styles[role], self.styles[base]
            s = intern(Style(a.fg if a.fg is not None else b.fg, a.bg if a.bg is not None else b.bg,
                             a.bold or b.bold, a.reverse, a.underline))
            self._mix[key] = s
        return s
