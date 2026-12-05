import subprocess
import sys

from sjn_grammar import GenerationOptions, GenerationStatus, Vocabulary


def test_core_import_without_site_packages() -> None:
    subprocess.run(
        [
            sys.executable,
            "-S",
            "-c",
            "import sys; sys.path.insert(0, 'src'); import sjn_grammar",
        ],
        check=True,
    )


def test_public_contracts() -> None:
    vocabulary = Vocabulary((b"yes", b"\xc3", b"\xa9", None), frozenset({3}))

    assert vocabulary.token_bytes[1:3] == (b"\xc3", b"\xa9")
    assert vocabulary.eos_ids == {3}
    assert GenerationOptions().temperature == 0.0
    assert GenerationStatus.TOKEN_LIMIT_REACHED.value == "token_limit_reached"
