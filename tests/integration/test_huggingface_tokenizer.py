import json
import os
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

import pytest
from tokenizers import Tokenizer, decoders, models, pre_tokenizers

from sjn_grammar import (
    GrammarEngine,
    HuggingFaceTokenizerAdapter,
    TokenizerCompatibilityError,
)


class _LocalFastTokenizer:
    """Expose the fast wrapper contract using a real Rust tokenizer."""

    is_fast = True

    def __init__(self, backend: Tokenizer, eos: int | None = None) -> None:
        self.backend_tokenizer = backend
        self.eos_token_id = eos
        self.all_special_ids = [] if eos is None else [eos]

    def get_vocab(self) -> dict[str, int]:
        return self.backend_tokenizer.get_vocab()

    def encode(self, text: str, *, add_special_tokens: bool) -> list[int]:
        encoded = self.backend_tokenizer.encode(
            text, add_special_tokens=add_special_tokens
        )
        return encoded.ids


def _byte_tokenizer() -> Tokenizer:
    symbols = sorted(pre_tokenizers.ByteLevel.alphabet())
    backend = Tokenizer(models.BPE({symbol: i for i, symbol in enumerate(symbols)}, []))
    backend.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    backend.decoder = decoders.ByteLevel()
    return backend


def test_real_bytelevel_decoder_agrees_for_complete_unicode_and_whitespace() -> None:
    backend = _byte_tokenizer()
    adapter = HuggingFaceTokenizerAdapter(_LocalFastTokenizer(backend))
    expected_fragments = {bytes((byte,)) for byte in range(256)}
    assert set(adapter.vocabulary.token_bytes) == expected_fragments
    text = ' ["é","🚀"]\n'
    token_ids = adapter.encode_prompt(text)
    fragments = adapter.vocabulary.token_bytes
    assert b"".join(fragments[index] or b"" for index in token_ids) == text.encode()
    assert backend.decode(list(token_ids)) == text
    first_byte = fragments.index(b"\xc3")
    second_byte = fragments.index(b"\xa9")
    assert backend.decode([first_byte]) == "\ufffd"
    assert backend.decode([first_byte, second_byte]) == "é"


def test_real_added_tokens_and_padding_are_explicitly_reserved() -> None:
    backend = _byte_tokenizer()
    backend.add_tokens(["<ordinary-added>"])
    backend.add_special_tokens(["<EOS>", "<STOP>", "<PAD>"])
    ids = backend.get_vocab()
    tokenizer = _LocalFastTokenizer(backend, ids["<EOS>"])
    tokenizer.all_special_ids.append(ids["<PAD>"])
    adapter = HuggingFaceTokenizerAdapter(
        tokenizer,
        eos_ids=[ids["<STOP>"]],
        logits_size=len(ids) + 2,
    )
    engine = GrammarEngine.from_ebnf('s = "" | "<ordinary-added>";')
    mask = engine.token_mask(engine.new_parser(), adapter)
    assert len(mask) == len(ids) + 2
    assert adapter.vocabulary.eos_ids == {ids["<STOP>"]}
    for token in ("<ordinary-added>", "<EOS>", "<PAD>"):
        assert adapter.vocabulary.token_bytes[ids[token]] is None
        assert not mask[ids[token]]
    assert mask[ids["<STOP>"]]
    assert mask[-2:] == (False, False)
    assert HuggingFaceTokenizerAdapter(tokenizer).vocabulary.eos_ids == {ids["<EOS>"]}


@pytest.mark.parametrize("kind", ["missing", "metaspace", "sequence"])
def test_rejects_other_decoder_configurations(kind: str) -> None:
    backend = _byte_tokenizer()
    if kind == "missing":
        backend.decoder = None
    elif kind == "metaspace":
        backend.decoder = decoders.Metaspace()
    else:
        backend.decoder = decoders.Sequence([decoders.ByteLevel()])
    with pytest.raises(TokenizerCompatibilityError, match="standalone ByteLevel"):
        HuggingFaceTokenizerAdapter(_LocalFastTokenizer(backend))


def test_slow_tokenizer_ids_and_decoder_fallback_are_rejected() -> None:
    local = _LocalFastTokenizer(_byte_tokenizer())
    local.is_fast = False
    with pytest.raises(TokenizerCompatibilityError, match="fast Hugging Face"):
        HuggingFaceTokenizerAdapter(local)
    local.is_fast = True
    with pytest.raises(TokenizerCompatibilityError, match="output width"):
        HuggingFaceTokenizerAdapter(local, logits_size=255)
    with pytest.raises(TokenizerCompatibilityError, match="must exist"):
        HuggingFaceTokenizerAdapter(local, eos_ids=[999])

    unsupported = Tokenizer(models.BPE({"🦉": 0}, []))
    unsupported.decoder = decoders.ByteLevel()
    with pytest.raises(TokenizerCompatibilityError, match="outside the ByteLevel"):
        HuggingFaceTokenizerAdapter(_LocalFastTokenizer(unsupported))


def test_locally_constructed_transformers_fast_tokenizer() -> None:
    _run_transformers_probe("_check_local_fast_tokenizer")


def test_qwen_tokenizer_from_optional_local_snapshot() -> None:
    directory = os.environ.get("SJN_QWEN_TOKENIZER_DIR")
    if directory is None:
        pytest.skip("set SJN_QWEN_TOKENIZER_DIR to run the Qwen tokenizer smoke test")
    _run_transformers_probe("_check_qwen_tokenizer", directory)


def test_tiny_model_cache_and_logits_processor() -> None:
    if find_spec("torch") is None:
        pytest.skip("install PyTorch for the local model probe")
    _run_transformers_probe("_check_tiny_model")


def test_qwen_model_from_optional_local_snapshot() -> None:
    directory = os.environ.get("SJN_QWEN_MODEL_DIR")
    if directory is None:
        pytest.skip("set SJN_QWEN_MODEL_DIR for the Qwen CPU model check")
    if find_spec("torch") is None:
        pytest.skip("install PyTorch for the Qwen CPU model check")
    _run_transformers_probe("_check_qwen_model", directory)


def _run_transformers_probe(name: str, *args: str) -> None:
    if find_spec("transformers") is None:
        pytest.skip("install the Transformers extra for integration probes")
    # Keep Transformers import side effects out of the core test process.
    script = (
        "import runpy, sys; "
        "runpy.run_path(sys.argv[1])[sys.argv[2]](*sys.argv[3:])"
    )
    subprocess.run([sys.executable, "-c", script, __file__, name, *args], check=True)


def _check_local_fast_tokenizer() -> None:
    from transformers import PreTrainedTokenizerFast

    tokenizer = PreTrainedTokenizerFast(
        tokenizer_object=_byte_tokenizer(), eos_token="<EOS>"
    )
    adapter = HuggingFaceTokenizerAdapter(tokenizer)
    assert adapter.vocabulary.eos_ids == {tokenizer.eos_token_id}
    text = " a , é"
    ids = adapter.encode_prompt(text)
    output = b"".join(adapter.vocabulary.token_bytes[index] or b"" for index in ids)
    decoded = tokenizer.decode(list(ids), clean_up_tokenization_spaces=False)
    assert output.decode() == decoded == text


def _check_qwen_tokenizer(directory: str) -> None:
    from transformers import AutoTokenizer

    local = Path(directory)
    tokenizer = AutoTokenizer.from_pretrained(local, local_files_only=True)
    config = json.loads((local / "config.json").read_text(encoding="utf-8"))
    generation_path = local / "generation_config.json"
    generation = json.loads(generation_path.read_text(encoding="utf-8"))
    eos_ids = set(generation["eos_token_id"])
    adapter = HuggingFaceTokenizerAdapter(
        tokenizer, eos_ids=eos_ids, logits_size=config["vocab_size"]
    )
    assert len(adapter.vocabulary.token_bytes) == config["vocab_size"]
    text = ' ["é","🚀"]'
    token_ids = tokenizer.encode(text, add_special_tokens=False)
    expected = tokenizer.decode(token_ids, clean_up_tokenization_spaces=False)
    assert expected == text
    literal = json.dumps(text, ensure_ascii=False)
    mask_engine = GrammarEngine.from_ebnf(f"s = {literal};")
    parser = mask_engine.new_parser()
    optimizer = mask_engine.mask_optimizer(adapter)
    assert optimizer.dense_mask(parser) == mask_engine.token_mask(parser, adapter)
    assert token_ids[0] in mask_engine.allowed_tokens(
        parser, adapter, optimizer=optimizer
    )
    for index in token_ids:
        fragment = adapter.vocabulary.token_bytes[index]
        assert fragment is not None and parser.advance(fragment)
    assert parser.is_complete()
    assert optimizer.dense_mask(parser) == mask_engine.token_mask(parser, adapter)
    assert mask_engine.allowed_tokens(parser, adapter, optimizer=optimizer) == eos_ids


def _check_tiny_model() -> None:
    import torch
    from transformers import (
        GPT2Config,
        GPT2LMHeadModel,
        LogitsProcessorList,
        PreTrainedTokenizerFast,
    )

    from sjn_grammar import InvalidLogitsError, InvalidPrefixError, NoValidTokensError
    from sjn_grammar.backends import TransformersBackend
    from sjn_grammar.constraints.bitset import PackedMask
    from sjn_grammar.constraints.tensor import packed_batch_to_tensor
    from sjn_grammar.decoding.logits import GrammarLogitsProcessor

    torch.set_num_threads(1)
    torch.manual_seed(11)
    raw = Tokenizer(models.BPE({"a": 0, "b": 1, "x": 2, "y": 3}, []))
    raw.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    raw.decoder = decoders.ByteLevel()
    tokenizer = PreTrainedTokenizerFast(
        tokenizer_object=raw, eos_token="<eos>", pad_token="<pad>"
    )
    eos, pad = tokenizer.eos_token_id, tokenizer.pad_token_id
    model = GPT2LMHeadModel(
        GPT2Config(
            vocab_size=len(tokenizer), n_positions=16, n_embd=8, n_layer=1,
            n_head=1, bos_token_id=None, eos_token_id=eos, pad_token_id=pad,
        )
    )
    backend = TransformersBackend.from_model(model, tokenizer)
    engine = GrammarEngine.from_ebnf('s = "ab";')
    calls = []

    def record(_model, _args, kwargs):
        calls.append((
            kwargs["input_ids"].tolist(),
            kwargs["attention_mask"].shape[-1],
            kwargs["past_key_values"] is not None,
        ))

    hook = model.register_forward_pre_hook(record, with_kwargs=True)
    result = engine.generate(backend=backend, prompt="xy")
    hook.remove()
    assert result.status == "completed" and result.text == "ab"
    assert calls == [([[2, 3]], 2, False), ([[0]], 3, True), ([[1]], 4, True)]

    session = backend.start([2, 3])
    session.next_logits()
    session.append(0)
    cached = torch.tensor(session.next_logits())
    session.close()
    with torch.inference_mode():
        full = model(input_ids=torch.tensor([[2, 3, 0]]), use_cache=False).logits[0, -1]
    torch.testing.assert_close(cached, full, rtol=1e-4, atol=1e-6)

    processor = GrammarLogitsProcessor(
        engine, backend.tokenizer, prompt_width=2, batch_size=2, pad_token_id=pad
    )
    ids = torch.tensor([[2, 3], [3, 2]])
    generated = model.generate(
        input_ids=ids, attention_mask=torch.ones_like(ids),
        logits_processor=LogitsProcessorList([processor]),
        max_new_tokens=4, do_sample=False, eos_token_id=eos, pad_token_id=pad,
    )
    assert generated[:, 2:].tolist() == [[0, 1, eos], [0, 1, eos]]

    engine = GrammarEngine.from_ebnf('s = "a" | "bx";')
    processor = GrammarLogitsProcessor(
        engine, backend.tokenizer, prompt_width=2, batch_size=2, pad_token_id=pad
    )
    scores = torch.zeros((2, len(tokenizer)))
    scores[:, 3] = float("nan")
    histories = torch.tensor([[2, 3, 0], [3, 2, 1]])
    masked = processor(histories, scores)
    assert torch.isfinite(masked).nonzero().tolist() == [[0, eos], [1, 2]]
    assert torch.isnan(scores[:, 3]).all()
    optimized = GrammarLogitsProcessor(
        engine, backend.tokenizer, prompt_width=2, batch_size=2, pad_token_id=pad,
        optimizer=engine.mask_optimizer(backend.tokenizer),
    )
    torch.testing.assert_close(optimized(histories, scores), masked)
    following = torch.tensor([[2, 3, 0, eos], [3, 2, 1, 2]])
    assert torch.isfinite(processor(following, scores)).nonzero().tolist() == [
        [0, pad], [1, eos]
    ]
    torch.testing.assert_close(
        optimized(following, scores), processor(following, scores)
    )
    mask = PackedMask.from_ids(10, (0, 8, 9))
    tensor = packed_batch_to_tensor([mask, mask], torch=torch, device="cpu")
    assert tensor.shape == (2, 10) and tensor.dtype == torch.bool
    assert tensor.tolist() == [list(mask.to_bools())] * 2
    with pytest.raises(InvalidPrefixError, match="after EOS"):
        processor(torch.tensor([[2, 3, 0, eos, 1], [3, 2, 1, 2, eos]]), scores)
    replay = torch.tensor([[2, 3, 1], [3, 2, 0]])
    assert torch.isfinite(processor(replay, scores)).nonzero().tolist() == [
        [0, 2], [1, eos]
    ]
    with pytest.raises(NoValidTokensError):
        processor(replay, torch.full_like(scores, float("-inf")))
    invalid = scores.clone()
    invalid[0, 2] = float("inf")
    with pytest.raises(InvalidLogitsError):
        processor(replay, invalid)


def _check_qwen_model(directory: str) -> None:
    import torch

    from sjn_grammar import GenerationOptions
    from sjn_grammar.backends import TransformersBackend

    torch.set_num_threads(4)
    backend = TransformersBackend(directory, device="cpu", local_files_only=True)
    engine = GrammarEngine.from_ebnf(r's = "yes\nno\n";')
    result = engine.generate(
        backend=backend, prompt="Write yes and no on separate lines.",
        options=GenerationOptions(max_new_tokens=12),
        optimizer=engine.mask_optimizer(backend.tokenizer),
    )
    assert result.status == "completed"
    assert result.text == "yes\nno\n" and len(result.token_ids) >= 2
    assert engine.validate(result.text).grammar_valid
    assert result.metrics[-1].token_id in backend.tokenizer.vocabulary.eos_ids
    print(f"Qwen CPU generated {result.text!r} using token IDs {result.token_ids}")
