"""Package a zImage so that the Surface firmware refuses it in the way the BootShim can handle.

The firmware answers an unsigned zImage with EFI_INVALID_PARAMETER, and the BootShim gives up.
With a complete PE header and any well-formed signature it answers EFI_SECURITY_VIOLATION, and
the BootShim loads the kernel itself. The signature does not have to be trusted, so every build
signs with its own key and throws the key away.
"""
import struct
import subprocess

# Offsets in the zImage's EFI header (arch/arm/boot/compressed/efi-header.S).
PE = 0x40
OPTIONAL_SIZE = 0x54
CHECKSUM = slice(0x98, 0x9c)
DIRECTORY_COUNT = 0xb4
SECURITY_DIRECTORY = slice(0xd8, 0xe0)
SECTIONS = slice(0xe8, 0x138)
PADDING = slice(0x138, 0x188)
CODE = 0x1000


def complete_header(kernel):
    """Return the kernel with a full 16-entry PE data directory; code from offset 0x1000 is unchanged."""
    layout = (len(kernel) > CODE and len(kernel) % 8 == 0
              and kernel[:2] == b'MZ' and struct.unpack_from('<I', kernel, 0x24)[0] == 0x016f2818
              and struct.unpack_from('<I', kernel, 0x3c)[0] == PE
              and kernel[PE:PE + 4] == b'PE\0\0'
              and struct.unpack_from('<HH', kernel, PE + 4) == (0x01c2, 2)
              and struct.unpack_from('<H', kernel, OPTIONAL_SIZE)[0] == 144
              and struct.unpack_from('<I', kernel, DIRECTORY_COUNT)[0] == 6
              and kernel[PADDING] == bytes.fromhex('00f020e3') * 20)
    if not layout:
        raise ValueError('zImage does not have the expected EFI header layout')
    result = bytearray(kernel)
    result[PADDING] = kernel[SECTIONS]
    result[SECTIONS] = bytes(80)
    struct.pack_into('<H', result, OPTIONAL_SIZE, 224)
    struct.pack_into('<I', result, DIRECTORY_COUNT, 16)
    return bytes(result)


def package(kernel, work):
    """Write the completed, signed copy of the zImage at kernel below work and return its path."""
    unsigned = complete_header(kernel.read_bytes())
    source, signed, key, cert = (work / name for name in ('zImage.unsigned', 'zImage.signed', 'signing.key', 'signing.crt'))
    source.write_bytes(unsigned)
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '3650', '-subj', '/CN=RT-monitor kernel container',
                    '-addext', 'extendedKeyUsage=codeSigning', '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True)
    subprocess.run(['sbsign', '--key', str(key), '--cert', str(cert), '--output', str(signed), str(source)], check=True, capture_output=True)
    key.unlink()
    subprocess.run(['sbverify', '--cert', str(cert), str(signed)], check=True, capture_output=True)
    result = signed.read_bytes()
    offset, size = struct.unpack_from('<II', result, SECURITY_DIRECTORY.start)
    body = bytearray(result[:len(unsigned)])
    body[CHECKSUM] = unsigned[CHECKSUM]
    body[SECURITY_DIRECTORY] = unsigned[SECURITY_DIRECTORY]
    if body != unsigned or offset != len(unsigned) or size == 0 or offset + size != len(result):
        raise ValueError('signing changed more than the signature fields')
    return signed
