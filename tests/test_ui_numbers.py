""":set nu / rnu through the real engine and UI (they crashed on 20261213.3: AttributeError numberwidth;
found by Boss Cong on Windows, reproduced on Linux by comp-io). Relative numbers as Vim: 0 on the cursor
line with rnu alone, the absolute number there with nu + rnu."""
import pytest

from py_vim.ui.app import Args, headless


def text_rows(app):
    app.step() if hasattr(app, "step") else None
    return [r.rstrip() for r in app.screen.text()]


@pytest.fixture
def app(tmp_path):
    p = tmp_path / "abc.txt"
    p.write_text("a\nb\nc\n", encoding="utf-8")
    return headless(Args(screen="40x10", files=[str(p)]))


def gutter(app):
    return [r[:6] for r in text_rows(app) if r[1:6].strip().isdigit()]


@pytest.mark.parametrize("cmd", [":set nu", ":set rnu", ":set nu rnu", ":set nuw=6 nu"])
def test_number_options_draw_without_a_crash(app, cmd):
    app.feed_keys(cmd + "<CR>")
    rows = text_rows(app)
    # the first line drawn with a number before it: "1 a", "0 a", or nu+rnu's left-aligned "1   a"
    assert any(r.split()[:2] in (["1", "a"], ["0", "a"]) for r in rows if r.strip()), rows
    assert not any("Error" in r for r in rows), rows


def test_rnu_alone_shows_0_on_the_cursor_line(app):
    app.feed_keys(":set rnu<CR>j")
    nums = [r.split()[0] for r in text_rows(app) if r.strip()[:1].isdigit()]
    assert nums[:3] == ["1", "0", "1"], nums


def test_nu_and_rnu_show_the_absolute_number_on_the_cursor_line(app):
    app.feed_keys(":set nu rnu<CR>j")
    nums = [r.split()[0] for r in text_rows(app) if r.strip()[:1].isdigit()]
    assert nums[:3] == ["1", "2", "1"], nums
