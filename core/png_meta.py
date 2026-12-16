"""在 PNG 的 iTXt 块里读写少量元数据，用于区域影像的地理锚点自描述。"""
import json
import struct
import zlib

_PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
_TEXT_CHUNKS = (b'tEXt', b'iTXt')


def _iter_chunks(data):
    offset = 8
    while offset + 8 <= len(data):
        length, kind = struct.unpack('>I4s', data[offset:offset + 8])
        start = offset + 8
        end = start + length
        if end + 4 > len(data):
            break
        yield kind, data[start:end], offset, end + 4
        offset = end + 4


def _decode_chunk(kind, payload):
    try:
        if kind == b'tEXt':
            keyword, sep, text = payload.partition(b'\x00')
            if not sep:
                return None
            return keyword.decode('latin-1'), text.decode('latin-1')
        keyword, sep, rest = payload.partition(b'\x00')
        if not sep or len(rest) < 2:
            return None
        compressed = rest[0]
        rest = rest[2:]
        _language, _, rest = rest.partition(b'\x00')
        _translated, _, text = rest.partition(b'\x00')
        if compressed:
            text = zlib.decompress(text)
        return keyword.decode('latin-1'), text.decode('utf-8')
    except Exception:
        return None


def read_png_text(path, key):
    try:
        with open(path, 'rb') as handle:
            data = handle.read()
        if data[:8] != _PNG_SIGNATURE:
            return None
        for kind, payload, _start, _end in _iter_chunks(data):
            if kind not in _TEXT_CHUNKS:
                continue
            decoded = _decode_chunk(kind, payload)
            if decoded is not None and decoded[0] == key:
                return decoded[1]
    except Exception:
        return None
    return None


def write_png_text(path, key, value):
    """在 IEND 前写入/替换指定关键字的 iTXt（UTF-8）块。"""
    with open(path, 'rb') as handle:
        data = handle.read()
    if data[:8] != _PNG_SIGNATURE:
        raise ValueError("目标文件不是 PNG")
    payload = key.encode('latin-1') + b'\x00\x00\x00\x00\x00' + value.encode('utf-8')
    chunk = (
        struct.pack('>I', len(payload)) + b'iTXt' + payload
        + struct.pack('>I', zlib.crc32(b'iTXt' + payload) & 0xffffffff)
    )
    output = [_PNG_SIGNATURE]
    inserted = False
    for kind, payload_bytes, start, end in _iter_chunks(data):
        if kind in _TEXT_CHUNKS:
            decoded = _decode_chunk(kind, payload_bytes)
            if decoded is not None and decoded[0] == key:
                continue
        if kind == b'IEND' and not inserted:
            output.append(chunk)
            inserted = True
        output.append(data[start:end])
    if not inserted:
        return False
    with open(path, 'wb') as handle:
        handle.write(b''.join(output))
    return True


def read_png_json(path, key):
    text = read_png_text(path, key)
    if not text:
        return None
    try:
        value = json.loads(text)
    except (ValueError, TypeError):
        return None
    return value if isinstance(value, dict) else None
