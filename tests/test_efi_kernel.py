from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'appliance'))
import efi_kernel


def zimage():
    """Return a minimal image with the EFI header layout of an ARM zImage."""
    data = bytearray(0x3000)
    data[:2] = b'MZ'
    struct.pack_into('<I', data, 0x24, 0x016f2818)
    struct.pack_into('<I', data, 0x3c, 0x40)
    data[0x40:0x44] = b'PE\0\0'
    struct.pack_into('<HHIIIHH', data, 0x44, 0x01c2, 2, 0, 0, 0, 144, 0x206)
    # Magic, linker, code/init/bss sizes, entry, code and data base, image base, alignments.
    struct.pack_into('<HBBIIIIIIIII', data, 0x58, 0x10b, 2, 20, 0x1000, 0x1000, 0, 0x1000, 0x1000, 0x2000, 0, 0x1000, 0x200)
    struct.pack_into('<IIIHH', data, 0x58 + 56, 0x3000, 0x1000, 0, 10, 0)
    struct.pack_into('<I', data, 0xb4, 6)
    struct.pack_into('<8sIIIIIIHHI', data, 0xe8, b'.text', 0x1000, 0x1000, 0x1000, 0x1000, 0, 0, 0, 0, 0x60000020)
    struct.pack_into('<8sIIIIIIHHI', data, 0x110, b'.data', 0x1000, 0x2000, 0x1000, 0x2000, 0, 0, 0, 0, 0xc0000040)
    data[0x138:0x188] = bytes.fromhex('00f020e3') * 20
    data[0x1000:] = bytes(range(256)) * 32
    return bytes(data)


class KernelContainerTests(unittest.TestCase):
    def test_header_is_completed_without_touching_the_code(self):
        kernel = zimage()
        result = efi_kernel.complete_header(kernel)
        self.assertEqual(len(result), len(kernel))
        self.assertEqual(result[0x1000:], kernel[0x1000:])
        self.assertEqual(struct.unpack_from('<H', result, 0x54)[0], 224)
        self.assertEqual(struct.unpack_from('<I', result, 0xb4)[0], 16)
        # The section table follows the optional header, which starts at 0x58.
        self.assertEqual(result[0x58 + 224:0x58 + 224 + 80], kernel[0xe8:0x138])
        self.assertEqual(result[0xe8:0x138], bytes(80))

    def test_other_layouts_are_refused(self):
        completed = efi_kernel.complete_header(zimage())
        cases = {'already packaged': completed, 'truncated': zimage()[:0x800], 'empty': b''}
        for name, offset in (('machine', 0x44), ('sections', 0x46), ('zImage magic', 0x24), ('padding', 0x140)):
            changed = bytearray(zimage())
            changed[offset] ^= 0xff
            cases[name] = bytes(changed)
        for name, data in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, 'EFI header layout'):
                efi_kernel.complete_header(data)

    @unittest.skipUnless(shutil.which('sbsign') and shutil.which('openssl'), 'sbsigntool and openssl required')
    def test_package_appends_a_certificate_and_drops_the_key(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            source = work / 'zImage'
            source.write_bytes(zimage())
            result = efi_kernel.package(source, work).read_bytes()
            offset, size = struct.unpack_from('<II', result, 0xd8)
            self.assertEqual((offset, offset + size), (len(zimage()), len(result)))
            self.assertEqual(struct.unpack_from('<HH', result, offset + 4), (0x200, 2))
            self.assertEqual(result[0x1000:offset], zimage()[0x1000:])
            self.assertFalse((work / 'signing.key').exists())


if __name__ == '__main__':
    unittest.main()
