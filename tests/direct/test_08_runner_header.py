"""Runner-header regression (the cause of 'Could not load contract schema' on Studio).

GenVM reads the contract's runner from the leading comment block with its OWN parser
(executor/src/runners/parse.rs::code_to_archive_from_text): it takes EVERY consecutive leading line that
starts with `#`, treats the first as the version when it starts with `v`, CONCATENATES all the others
(no separator) and parses that text as the runner JSON. Only a non-`#` line (e.g. a blank line) ends the block.
Neither the linter nor Direct Mode exercises this code, so it is ported here from the source.
"""

import json
from pathlib import Path

import pytest

CONTRACT = Path("contracts/proofmarket.py")
V04_RUNNER = "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0"

STUDIO_EXAMPLE = (
    '# v0.4.0\n'
    f'# {{ "Depends": "{V04_RUNNER}" }}\n'
    "\n"
    "# Always put above lines as first in the contract file\n"
    "import genlayer as gl\n"
)


def genvm_runner_header(code: str):
    """Python port of GenVM's `code_to_archive_from_text`. Returns (version, runner_text)."""
    start = next((c for c in ("//", "#", "--") if code.startswith(c)), None)
    if start is None:
        raise ValueError("absent_runner_comment")
    version, comment, first = "", "", True
    for line in code.splitlines():
        if not line.startswith(start):
            break
        line = line[len(start):]
        if first:
            first = False
            if line.strip().startswith("v"):
                version += line
            else:
                comment += line
        else:
            comment += line
    return version.strip(), comment


# ------------------------------------------------------------------ the parser port is trustworthy
def test_port_accepts_the_official_studio_example():
    version, text = genvm_runner_header(STUDIO_EXAMPLE)
    assert version == "v0.4.0"
    assert json.loads(text) == {"Depends": V04_RUNNER}


@pytest.mark.parametrize(
    "glued",
    [
        STUDIO_EXAMPLE.replace('" }\n\n', '" }\n# a comment glued under the header\n\n'),
        STUDIO_EXAMPLE.replace('" }\n\n', '" }\n# ----------------\n\n'),
        STUDIO_EXAMPLE.replace('" }\n\n', '" }\n# GenVM v0.4 SDK generation:\n\n'),
    ],
)
def test_port_rejects_a_comment_glued_under_the_header(glued):
    """Negative control: this is exactly what the first two deliveries did."""
    _, text = genvm_runner_header(glued)
    with pytest.raises(json.JSONDecodeError):
        json.loads(text)


# ------------------------------------------------------------------ the contract file
def test_contract_header_parses_to_exactly_the_v04_runner():
    code = CONTRACT.read_text(encoding="utf-8")
    version, text = genvm_runner_header(code)
    assert version == "v0.4.0"
    assert json.loads(text) == {"Depends": V04_RUNNER}  # nothing else may reach the runner JSON


def test_header_is_the_first_two_lines_followed_by_a_blank_line():
    lines = CONTRACT.read_text(encoding="utf-8").split("\n")
    assert lines[0] == "# v0.4.0"
    assert lines[1] == '# { "Depends": "' + V04_RUNNER + '" }'
    assert lines[2] == ""  # a non-`#` line ends the runner block; comments may follow after it


def test_file_encoding_cannot_hide_the_header():
    raw = CONTRACT.read_bytes()
    assert raw.startswith(b"# v0.4.0\n")  # a BOM or blank first line would make the loader reject the file
    assert b"\r" not in raw  # CRLF would leak into the concatenated runner text
    raw.decode("utf-8")


def test_runner_is_pinned_never_latest_or_test():
    text = genvm_runner_header(CONTRACT.read_text(encoding="utf-8"))[1]
    assert ":latest" not in text and ":test" not in text
    assert json.loads(text)["Depends"].split(":")[1] == V04_RUNNER.split(":")[1]


def test_contract_declares_exactly_one_contract_class(env):
    """`Contract.__init_subclass__` rejects a second subclass: 'only one contract is allowed'."""
    import inspect

    import genlayer as gl

    classes = [c for _, c in inspect.getmembers(env.mod, inspect.isclass) if issubclass(c, gl.contract.Contract) and c is not gl.contract.Contract]
    assert [c.__name__ for c in classes] == ["ProofMarket"]
    assert "__init__" in env.mod.ProofMarket.__dict__  # the schema generator requires an explicit private constructor


def test_a_bare_hash_line_is_harmless_but_text_is_not():
    """Documents the parser: an empty `#` line contributes nothing; any text does."""
    empty = STUDIO_EXAMPLE.replace('" }\n\n', '" }\n#\n\n')
    assert json.loads(genvm_runner_header(empty)[1]) == {"Depends": V04_RUNNER}
