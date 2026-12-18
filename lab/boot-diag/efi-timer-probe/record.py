"""Record format and TMR conversion for the SF-009 EFI probe.

Separate EFI research artifact; the Linux diagnostic candidate does not use it.
Signed 32-bit differences handle the 32-bit 1 MHz counter wrap for intervals
shorter than 2^31 us (~35.8 min), which every boot measurement is.
"""
import struct
import zlib

MAGIC = 0x54394653
VERSION = 2
SIZE = 40
RATE_HZ = 1_000_000
STAGES = 4
UNSET = 0xFFFFFFFF
WRAP = 1 << 32

PREFIX = struct.Struct('<IHHII')   # magic, version, size, rate, flags
STAGE = struct.Struct('<4I')
RESERVED = struct.Struct('<I')


def pack(stages, flags=0):
    body = PREFIX.pack(MAGIC, VERSION, SIZE, RATE_HZ, flags) + STAGE.pack(*stages) + RESERVED.pack(0)
    crc = zlib.crc32(body) & 0xFFFFFFFF
    return body + struct.pack('<I', crc)


def parse(data):
    if len(data) < SIZE:
        raise ValueError('record too short')
    magic, version, size, rate, flags = PREFIX.unpack_from(data)
    stages = STAGE.unpack_from(data, PREFIX.size)
    reserved = RESERVED.unpack_from(data, PREFIX.size + STAGE.size)[0]
    crc = struct.unpack_from('<I', data, SIZE - 4)[0]
    body = data[:SIZE - 4]
    if magic != MAGIC:
        raise ValueError('bad magic')
    if version != VERSION or size != SIZE:
        raise ValueError('unsupported version/size')
    if rate != RATE_HZ:
        raise ValueError('unexpected timer rate')
    if (zlib.crc32(body) & 0xFFFFFFFF) != crc:
        raise ValueError('crc mismatch')
    return {'flags': flags, 'stages': list(stages), 'reserved': reserved}


def signed_delta(after, before):
    """Signed 32-bit TMR difference; positive if after is later."""
    return ((after - before + (1 << 31)) % WRAP) - (1 << 31)


def kernel_time(tmr, tmr_at_kernel_start):
    return signed_delta(tmr, tmr_at_kernel_start) / RATE_HZ


def tmr_at_start(tmr_sample, kernel_seconds):
    return (tmr_sample - int(kernel_seconds * RATE_HZ)) % WRAP
