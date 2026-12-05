"""Transfer packed boolean masks as one PyTorch batch buffer."""

from collections.abc import Sequence
from types import ModuleType
from typing import Any

from sjn_grammar.constraints.bitset import PackedMask


def packed_batch_to_tensor(
    masks: Sequence[PackedMask], *, torch: ModuleType, device: Any
) -> Any:
    if not masks:
        raise ValueError("a mask batch must contain at least one row")
    width = masks[0].size
    if any(mask.size != width for mask in masks):
        raise ValueError("batch masks must have equal widths")
    if not width:
        return torch.empty((len(masks), 0), dtype=torch.bool, device=device)
    buffer = bytearray().join(mask.data for mask in masks)
    packed = torch.frombuffer(buffer, dtype=torch.uint8).reshape(len(masks), -1)
    packed = packed.to(device=device)
    shifts = torch.arange(8, dtype=torch.uint8, device=device)
    bits = (packed.unsqueeze(-1) >> shifts) & 1
    return bits.reshape(len(masks), -1)[:, :width].bool()
