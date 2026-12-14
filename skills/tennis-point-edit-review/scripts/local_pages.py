"""Use the editor's own controls on self-contained coaching pages."""

from pathlib import Path

WEB = Path(__file__).with_name("local_web")


def page_template(name):
    """Expand trusted styles before any user content is inserted."""
    text = (WEB / name).read_text(encoding="utf-8")
    for marker, css in (
        ("__COURT__", "court.css"),
        ("__SHEET__", "standalone.css"),
        ("__STYLE__", "coach.css"),
    ):
        if marker in text:
            text = text.replace(marker, (WEB / css).read_text(encoding="utf-8"))
    return text
