"""Read the numeric RFC 3161 policy OID from DER (not signature verification)."""
import argparse
from pathlib import Path

MAX_DER = 4 * 1024 * 1024
SIGNED_DATA = "1.2.840.113549.1.7.2"
TST_INFO = "1.2.840.113549.1.9.16.1.4"


class DER:
    def __init__(self, value):
        self.value = memoryview(value)
        self.pos = 0

    def take(self, tag):
        start = self.pos
        data = self.value
        if start + 2 > len(data) or data[start] != tag:
            raise ValueError("Unexpected timestamp DER tag")
        length = data[start + 1]
        start += 2
        if length >= 128:
            count = length & 127
            if not 1 <= count <= 4 or start + count > len(data) or not data[start]:
                raise ValueError("Invalid timestamp DER length")
            length = int.from_bytes(data[start:start + count], "big")
            if length < 128:
                raise ValueError("Non-canonical timestamp DER length")
            start += count
        self.pos = start + length
        if self.pos > len(data):
            raise ValueError("Truncated timestamp DER field")
        return data[start:self.pos]

    def done(self):
        if self.pos != len(self.value):
            raise ValueError("Unexpected timestamp DER fields")


def oid(value):
    if not 0 < len(value) <= 128:
        raise ValueError("Invalid OID length")
    parts = []
    part = 0
    pending = False
    for byte in value:
        if not pending and byte == 128:
            raise ValueError("Non-canonical OID arc")
        part = (part << 7) | (byte & 127)
        pending = bool(byte & 128)
        if not pending:
            parts.append(part)
            part = 0
    if pending:
        raise ValueError("Truncated OID")
    first = min(2, parts[0] // 40)
    return ".".join(map(str, (first, parts[0] - first * 40, *parts[1:])))


def sequence(value):
    wrapper = DER(value)
    result = DER(wrapper.take(0x30))
    wrapper.done()
    return result


def response_policy(response):
    if not 0 < len(response) <= MAX_DER:
        raise ValueError("Invalid timestamp response size")
    reply = sequence(response)
    reply.take(0x30)  # PKIStatusInfo
    content = DER(reply.take(0x30))
    reply.done()
    if oid(content.take(0x06)) != SIGNED_DATA:
        raise ValueError("Timestamp token is not CMS SignedData")
    signed = sequence(content.take(0xA0))
    content.done()
    signed.take(0x02)  # CMS version
    signed.take(0x31)  # digestAlgorithms
    encapsulated = DER(signed.take(0x30))
    if oid(encapsulated.take(0x06)) != TST_INFO:
        raise ValueError("Timestamp token has unexpected signed content")
    octets = DER(encapsulated.take(0xA0))
    encapsulated.done()
    info = sequence(octets.take(0x04))
    octets.done()
    if bytes(info.take(0x02)) != b"\x01":
        raise ValueError("Unsupported TSTInfo version")
    return oid(info.take(0x06))


def request_policy(request):
    if not 0 < len(request) <= MAX_DER:
        raise ValueError("Invalid timestamp query size")
    query = sequence(request)
    if bytes(query.take(0x02)) != b"\x01":
        raise ValueError("Unsupported TimeStampReq version")
    query.take(0x30)  # MessageImprint
    return oid(query.take(0x06))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("response", type=Path)
    with parser.parse_args().response.open("rb") as f:
        print(response_policy(f.read(MAX_DER + 1)))
