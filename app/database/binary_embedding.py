import json
import math
import struct
import os
from sqlalchemy.types import TypeDecorator, JSON

MAGIC = b"AXV1"
DIMENSIONS = 768
FORMAT = "<768d"
PAYLOAD_SIZE = struct.calcsize(FORMAT)

def binary_payload(value):
    if type(value) not in (list, tuple) or len(value) != DIMENSIONS:
        return None
    try:
        if not all(type(x) in (float, int) for x in value):
            return None
        if not all(map(math.isfinite, value)):
            return None
        norm = math.hypot(*value)
        if not math.isfinite(norm) or norm <= 0:
            return None
        payload = struct.pack(FORMAT, *value)
        if any(a != b for a,b in zip(value,struct.unpack(FORMAT,payload))):
            return None
        return MAGIC + payload
    except (TypeError, ValueError, OverflowError, struct.error):
        return None

def encode_embedding(value):
    payload = binary_payload(value)
    return payload if payload is not None else json.dumps(value)

def decode_embedding(value):
    if isinstance(value,str):
        return json.loads(value)
    if isinstance(value,(bytes,bytearray,memoryview)):
        raw = bytes(value)
        if not raw.startswith(MAGIC) or len(raw) != len(MAGIC)+PAYLOAD_SIZE:
            return None
        return list(struct.unpack(FORMAT,raw[len(MAGIC):]))
    return value

class SQLiteEmbeddingType(TypeDecorator):
    impl = JSON
    cache_ok = True
    def bind_processor(self,dialect):
        legacy = self.impl_instance.bind_processor(dialect)
        def process(value):
            if os.getenv("AXIO_BINARY_EMBEDDINGS","0")=="1":
                payload = binary_payload(value)
                if payload is not None:
                    return payload
            return legacy(value) if legacy else value
        return process
    def result_processor(self,dialect,coltype):
        legacy = self.impl_instance.result_processor(dialect,coltype)
        def process(value):
            if isinstance(value,(bytes,bytearray,memoryview)):
                return decode_embedding(value)
            return legacy(value) if legacy else value
        return process
