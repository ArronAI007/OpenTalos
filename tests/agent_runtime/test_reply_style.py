"""Reply style suffix (015 T038/T044)."""

from agent_runtime.reply_style import reply_style_suffix


def test_reply_style_suffixes_are_short_and_distinct() -> None:
    concise = reply_style_suffix("concise")
    detailed = reply_style_suffix("detailed")
    assert concise and detailed and concise != detailed
    assert len(concise) < 200 and len(detailed) < 300
    assert reply_style_suffix("balanced") == ""
    assert reply_style_suffix("unknown") == ""
