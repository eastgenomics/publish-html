# tests/test_keys_redact.py
import pytest

from helpers import FIXED_ID
from publish_html.errors import InputError
from publish_html.keys import build_key, build_url, safe_filename
from publish_html.redact import redact


def test_key_uuid_only_by_default():
    assert build_key("dx", "s1.igv.bars.html", FIXED_ID, False) == f"dx/{FIXED_ID}.html"


def test_key_with_filename():
    assert build_key("a/b", "s1.igv.bars.html", FIXED_ID, True) == f"a/b/{FIXED_ID}/s1.igv.bars.html"


def test_key_rejects_non_uuid():
    with pytest.raises(ValueError):
        build_key("dx", "s1.html", "../../etc", False)


@pytest.mark.parametrize("name, expected", [
    ("145338905-26246S0070-26TSOD118-8471-M.igv.bars.html",
     "145338905-26246S0070-26TSOD118-8471-M.igv.bars.html"),
    ("/home/dnanexus/in/html_file/s 1.HTML", "s_1.HTML"),
    ("..hidden.html", "hidden.html"),
    ("a<script>.html", "a_script_.html"),
])
def test_safe_filename(name, expected):
    assert safe_filename(name) == expected


@pytest.mark.parametrize("name", ["report.pdf", ".html", "html", "x.html.gz"])
def test_safe_filename_rejects(name):
    with pytest.raises(InputError):
        safe_filename(name)


def test_build_url_quotes():
    assert build_url("d.example.org", "dx/a b.html") == "https://d.example.org/dx/a%20b.html"


@pytest.mark.parametrize("text, secret, expected", [
    ("plain message", None, "plain message"),
    ("tok=abc.def", "abc.def", "tok=<redacted-token>"),
    ("x eyJhbGciOi.eyJzdWIiOi.sig y", None, "x <redacted-token> y"),
    ("x eyJhbGciOi.eyJzdWIiOi y", None, "x <redacted-token> y"),
    ("x eyAiYWxnIjogIlJTMjU2In0.eyAic3ViIjogIngifQ.c2lnbmF0dXJl y", None, "x <redacted-token> y"),
    ("x eyAiYWxnIjogIlJTMjU2In0.eyAic3ViIjogIngifQ y", None, "x <redacted-token> y"),
    ("cut eyJhbGciOiJSUzI1", None, "cut <redacted-token>"),
    ("monkeyabcdefghijklmnop", None, "monkeyabcdefghijklmnop"),
    ("cancer-igv.s3.eu-west-2.amazonaws.com", None, "cancer-igv.s3.eu-west-2.amazonaws.com"),
    ("igv/d71320d2-e52f-431d-b6ef-6b1e72bab48a.html", None,
     "igv/d71320d2-e52f-431d-b6ef-6b1e72bab48a.html"),
])
def test_redact(text, secret, expected):
    assert redact(text, secret) == expected
