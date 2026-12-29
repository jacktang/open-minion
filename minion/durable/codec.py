"""Compresses Temporal payloads. Model calls carry file contents, and payloads stop at 2 MB."""

import zlib
from collections.abc import Sequence

from temporalio.api.common.v1 import Payload
from temporalio.converter import DataConverter, PayloadCodec

ENCODING = b"binary/zlib"


class ZlibCodec(PayloadCodec):
    async def encode(self, payloads: Sequence[Payload]) -> list[Payload]:
        return [
            Payload(metadata={"encoding": ENCODING}, data=zlib.compress(p.SerializeToString()))
            for p in payloads
        ]

    async def decode(self, payloads: Sequence[Payload]) -> list[Payload]:
        return [
            Payload.FromString(zlib.decompress(p.data))
            if p.metadata.get("encoding") == ENCODING
            else p
            for p in payloads
        ]


# `PydanticAIPlugin` swaps in its payload converter and keeps the codec.
DATA_CONVERTER = DataConverter(payload_codec=ZlibCodec())
