import ctypes
import importlib.util
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'appliance/efi-loader/surface-boot.c'
sys.path.insert(0, str(ROOT / 'appliance'))
SPEC = importlib.util.spec_from_file_location('build_internal_efi', ROOT / 'appliance/build-internal-efi.py')
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)

RID = '406ba1402f888dcd70fff83c'
PREFIX = '\\appliance\\' + RID + '\\'
CMDLINE = PREFIX + 'zImage initrd=' + PREFIX + 'initramfs dtb=' + PREFIX + 'tegra30-microsoft-surface-rt-efi.dtb console=ttyS0,115200n8 console=tty0 cpuidle.off=1 appliance.release=' + RID + ' efi=noruntime'
LLVM = Path.home() / '.cache/surface-kbuild/LLVM-22.1.8-Linux-X64/bin'
PROVEN_SHELL = ROOT / 'nura/coldboot/nv-efi-kernel-probe/package/EFI/BOOT/shell.efi'


@unittest.skipUnless(shutil.which('cc'), 'host C compiler required')
class StartupCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        library = Path(cls.temp.name) / 'surface-boot.so'
        subprocess.run(['cc', '-shared', '-fPIC', '-O2', '-Wall', '-Werror', '-DSURFACE_BOOT_HOST_TEST', '-o', str(library), str(SOURCE)], check=True)
        cls.lib = ctypes.CDLL(str(library))
        cls.lib.surface_boot_find_command.argtypes = [ctypes.c_char_p, ctypes.c_uint32] + [ctypes.POINTER(ctypes.c_uint32)] * 3
        cls.lib.surface_boot_find_command.restype = ctypes.c_int

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def find(self, text):
        data = text.encode('latin-1')
        start, length, path = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()
        if not self.lib.surface_boot_find_command(data, len(data), ctypes.byref(start), ctypes.byref(length), ctypes.byref(path)):
            return None
        line = data[start.value:start.value + length.value].decode()
        return line, line[:path.value]

    def test_builder_startup_script_yields_kernel_command(self):
        self.assertEqual(self.find(builder.startup_script(CMDLINE)), (CMDLINE, PREFIX + 'zImage'))

    def test_crlf_line_endings(self):
        self.assertEqual(self.find(builder.startup_script(CMDLINE).replace('\n', '\r\n')), (CMDLINE, PREFIX + 'zImage'))

    def test_rejects_scripts_without_a_valid_kernel_command(self):
        cases = {
            'no command': builder.startup_script('echo nothing'),
            'not at line start': builder.startup_script(' ' + CMDLINE),
            'other image': builder.startup_script(CMDLINE.replace('zImage initrd', 'vmlinuz initrd', 1)),
            'no arguments': builder.startup_script(PREFIX + 'zImage'),
            'blank arguments': builder.startup_script(PREFIX + 'zImage  '),
            'non-ascii': builder.startup_script(CMDLINE + ' \xe9'),
            'control byte': builder.startup_script(CMDLINE + '\t'),
            'too long': builder.startup_script(CMDLINE + ' x' * 400),
            'unterminated prefix': '\\appliance\\',
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertIsNone(self.find(text))

    def test_first_matching_line_wins_even_if_invalid(self):
        bad = CMDLINE.replace('zImage initrd', 'vmlinuz initrd', 1)
        for first in (bad, '\\appliance\\'):
            with self.subTest(first):
                self.assertIsNone(self.find(first + '\n' + CMDLINE + '\n'))


@unittest.skipUnless((LLVM / 'lld').exists() and PROVEN_SHELL.exists(), 'cached LLVM toolchain and proven shell required')
class LoaderImageTests(unittest.TestCase):
    def test_image_is_loadable_by_bootshim_and_uefi(self):
        with tempfile.TemporaryDirectory() as temp:
            first, second = Path(temp) / 'a.efi', Path(temp) / 'b.efi'
            for output in (first, second):
                subprocess.run(['bash', str(ROOT / 'appliance/efi-loader/build.sh'), str(output)], check=True, capture_output=True)
            data = first.read_bytes()
            self.assertEqual(data, second.read_bytes(), 'build must be deterministic')
        pe = struct.unpack_from('<I', data, 0x3c)[0]
        self.assertEqual(data[pe:pe + 4], b'PE\0\0')
        machine, sections, _, _, _, optional_size, _ = struct.unpack_from('<HHIIIHH', data, pe + 4)
        self.assertEqual(machine, 0x01c2)
        optional = pe + 24
        self.assertEqual(struct.unpack_from('<H', data, optional)[0], 0x10b)
        entry = struct.unpack_from('<I', data, optional + 16)[0]
        self.assertEqual(entry & 1, 1, 'Thumb entry point must carry bit 0')
        self.assertEqual(struct.unpack_from('<H', data, optional + 68)[0], 10, 'EFI application subsystem')
        directories = optional + 96
        import_rva, import_size = struct.unpack_from('<II', data, directories + 8)
        self.assertEqual((import_rva, import_size), (0, 0))
        reloc_rva, reloc_size = struct.unpack_from('<II', data, directories + 5 * 8)
        table = optional + optional_size
        offset = None
        for index in range(sections):
            header = table + 40 * index
            virtual_size, virtual_address, raw_size, raw_offset = struct.unpack_from('<IIII', data, header + 8)
            if virtual_address <= reloc_rva < virtual_address + max(virtual_size, raw_size):
                offset = raw_offset + reloc_rva - virtual_address
        self.assertIsNotNone(offset)
        types = set()
        position = offset
        while position < offset + reloc_size:
            _, block_size = struct.unpack_from('<II', data, position)
            for (word,) in struct.iter_unpack('<H', data[position + 8:position + block_size]):
                types.add(word >> 12)
            position += block_size
        # BootShim's ManualLoad applies HIGHLOW (3), treats 5 as Thumb MOV32, and skips 7; 0 is block padding.
        self.assertLessEqual(types, {0, 3})
        self.assertIn(PROVEN_SHELL.read_bytes(), data)


if __name__ == '__main__':
    unittest.main()
