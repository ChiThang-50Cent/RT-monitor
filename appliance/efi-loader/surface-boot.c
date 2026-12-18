/*
 * surface-boot.efi: replaces the UEFI shell as the BootShim's second stage.
 *
 * The BootShim manually loads \efi\boot\shell.efi and starts it with its
 * LoadImage/StartImage hooks installed. The EDK2 shell then spends about
 * 130 s between its startup countdown and the first startup.nsh command
 * (owner video, 2026-12-19). This loader reads \startup.nsh in one call,
 * takes the kernel command line that the shell would have executed, and
 * starts the kernel the same way the shell does: gBS->LoadImage (which the
 * BootShim hook satisfies with its manual PE loader) with the whole command
 * line, image path included, as UCS-2 LoadOptions, then gBS->StartImage.
 * The kernel is named by a file device path on this image's volume, so the
 * hook reads it and sets its DeviceHandle exactly as for the shell's request.
 *
 * Any failure before the kernel takes over starts the original shell, which
 * is linked into this image, so the device still boots the old slow way.
 */

typedef unsigned char UINT8;
typedef unsigned short UINT16;
typedef unsigned int UINT32;
typedef unsigned long long UINT64;
typedef UINT32 UINTN;
typedef UINT8 BOOLEAN;
typedef __WCHAR_TYPE__ CHAR16;
typedef UINTN EFI_STATUS;
typedef void *EFI_HANDLE;

#define EFI_SUCCESS 0u
#define EFI_ERROR(status) (((status) & 0x80000000u) != 0)
#define EFI_LOAD_ERROR (0x80000000u | 1u)
#define EFI_BAD_BUFFER_SIZE (0x80000000u | 4u)
#define EFI_NOT_FOUND (0x80000000u | 14u)
#define EFI_FILE_MODE_READ 1ull
#define EFI_LOADER_DATA 2u

typedef struct {
	UINT32 Data1;
	UINT16 Data2;
	UINT16 Data3;
	UINT8 Data4[8];
} EFI_GUID;

typedef struct {
	UINT64 Signature;
	UINT32 Revision;
	UINT32 HeaderSize;
	UINT32 CRC32;
	UINT32 Reserved;
} EFI_TABLE_HEADER;

typedef struct SIMPLE_TEXT_OUTPUT SIMPLE_TEXT_OUTPUT;
struct SIMPLE_TEXT_OUTPUT {
	void *Reset;
	EFI_STATUS (*OutputString)(SIMPLE_TEXT_OUTPUT *This, const CHAR16 *String);
};

typedef struct {
	EFI_TABLE_HEADER Hdr;
	void *RaiseTPL;
	void *RestoreTPL;
	void *AllocatePages;
	void *FreePages;
	void *GetMemoryMap;
	EFI_STATUS (*AllocatePool)(UINT32 PoolType, UINTN Size, void **Buffer);
	EFI_STATUS (*FreePool)(void *Buffer);
	void *CreateEvent;
	void *SetTimer;
	void *WaitForEvent;
	void *SignalEvent;
	void *CloseEvent;
	void *CheckEvent;
	void *InstallProtocolInterface;
	void *ReinstallProtocolInterface;
	void *UninstallProtocolInterface;
	EFI_STATUS (*HandleProtocol)(EFI_HANDLE Handle, const EFI_GUID *Protocol, void **Interface);
	void *Reserved;
	void *RegisterProtocolNotify;
	void *LocateHandle;
	void *LocateDevicePath;
	void *InstallConfigurationTable;
	EFI_STATUS (*LoadImage)(BOOLEAN BootPolicy, EFI_HANDLE ParentImageHandle, void *DevicePath,
				void *SourceBuffer, UINTN SourceSize, EFI_HANDLE *ImageHandle);
	EFI_STATUS (*StartImage)(EFI_HANDLE ImageHandle, UINTN *ExitDataSize, CHAR16 **ExitData);
	void *Exit;
	void *UnloadImage;
	void *ExitBootServices;
	void *GetNextMonotonicCount;
	void *Stall;
	EFI_STATUS (*SetWatchdogTimer)(UINTN Timeout, UINT64 WatchdogCode, UINTN DataSize, CHAR16 *WatchdogData);
} EFI_BOOT_SERVICES;

typedef struct {
	EFI_TABLE_HEADER Hdr;
	CHAR16 *FirmwareVendor;
	UINT32 FirmwareRevision;
	EFI_HANDLE ConsoleInHandle;
	void *ConIn;
	EFI_HANDLE ConsoleOutHandle;
	SIMPLE_TEXT_OUTPUT *ConOut;
	EFI_HANDLE StandardErrorHandle;
	SIMPLE_TEXT_OUTPUT *StdErr;
	void *RuntimeServices;
	EFI_BOOT_SERVICES *BootServices;
} EFI_SYSTEM_TABLE;

typedef struct {
	UINT32 Revision;
	EFI_HANDLE ParentHandle;
	EFI_SYSTEM_TABLE *SystemTable;
	EFI_HANDLE DeviceHandle;
	void *FilePath;
	void *Reserved;
	UINT32 LoadOptionsSize;
	void *LoadOptions;
	void *ImageBase;
	UINT64 ImageSize;
	UINT32 ImageCodeType;
	UINT32 ImageDataType;
	void *Unload;
} EFI_LOADED_IMAGE;

typedef struct EFI_FILE EFI_FILE;
struct EFI_FILE {
	UINT64 Revision;
	EFI_STATUS (*Open)(EFI_FILE *This, EFI_FILE **NewHandle, const CHAR16 *FileName, UINT64 OpenMode,
			   UINT64 Attributes);
	EFI_STATUS (*Close)(EFI_FILE *This);
	void *Delete;
	EFI_STATUS (*Read)(EFI_FILE *This, UINTN *BufferSize, void *Buffer);
	void *Write;
	void *GetPosition;
	void *SetPosition;
	EFI_STATUS (*GetInfo)(EFI_FILE *This, const EFI_GUID *InformationType, UINTN *BufferSize, void *Buffer);
};

typedef struct EFI_SIMPLE_FILE_SYSTEM EFI_SIMPLE_FILE_SYSTEM;
struct EFI_SIMPLE_FILE_SYSTEM {
	UINT64 Revision;
	EFI_STATUS (*OpenVolume)(EFI_SIMPLE_FILE_SYSTEM *This, EFI_FILE **Root);
};

typedef struct {
	UINT64 Size;
	UINT64 FileSize;
	UINT64 PhysicalSize;
	UINT8 Times[48];
	UINT64 Attribute;
	CHAR16 FileName[256];
} EFI_FILE_INFO;

/* Device path node header; Length is little-endian and may be unaligned. */
typedef struct {
	UINT8 Type;
	UINT8 SubType;
	UINT8 Length[2];
} EFI_DEVICE_PATH;

#define END_DEVICE_PATH_TYPE 0x7f
#define END_ENTIRE_DEVICE_PATH_SUBTYPE 0xff
#define MEDIA_DEVICE_PATH 0x04
#define MEDIA_FILEPATH_DP 0x04

#define STARTUP_MAX 8192u
#define LINE_MAX 1024u

#ifndef SURFACE_BOOT_HOST_TEST
static const EFI_GUID LoadedImageGuid = {0x5B1B31A1, 0x9562, 0x11d2, {0x8E, 0x3F, 0x00, 0xA0, 0xC9, 0x69, 0x72, 0x3B}};
static const EFI_GUID SimpleFileSystemGuid = {0x964E5B22, 0x6459, 0x11d2, {0x8E, 0x39, 0x00, 0xA0, 0xC9, 0x69, 0x72, 0x3B}};
static const EFI_GUID FileInfoGuid = {0x09576E92, 0x6D3F, 0x11d2, {0x8E, 0x39, 0x00, 0xA0, 0xC9, 0x69, 0x72, 0x3B}};
static const EFI_GUID DevicePathGuid = {0x09576E91, 0x6D3F, 0x11d2, {0x8E, 0x39, 0x00, 0xA0, 0xC9, 0x69, 0x72, 0x3B}};

/* Linked from the proven EDK2 shell by the build script. */
__asm__(".section .rdata,\"dr\"\n"
	".balign 16\n"
	".globl shell_image\n"
	"shell_image:\n"
	".incbin \"" SHELL_EFI_PATH "\"\n"
	".globl shell_image_end\n"
	"shell_image_end:\n"
	".text\n");
extern const UINT8 shell_image[];
extern const UINT8 shell_image_end[];

static EFI_SYSTEM_TABLE *ST;
static EFI_BOOT_SERVICES *BS;

/* The compiler may lower struct copies and loops to these. */
void *memset(void *dest, int value, UINTN count)
{
	volatile UINT8 *p = dest;
	while (count--)
		*p++ = (UINT8)value;
	return dest;
}

void *memcpy(void *dest, const void *src, UINTN count)
{
	volatile UINT8 *d = dest;
	const UINT8 *s = src;
	while (count--)
		*d++ = *s++;
	return dest;
}

static void print(const CHAR16 *text)
{
	ST->ConOut->OutputString(ST->ConOut, text);
}

static void print_status(const CHAR16 *what, EFI_STATUS status)
{
	CHAR16 hex[11] = L"0x00000000";
	for (int i = 0; i < 8; i++) {
		UINT32 nibble = (status >> (28 - 4 * i)) & 0xf;
		hex[2 + i] = (CHAR16)(nibble < 10 ? L'0' + nibble : L'a' + nibble - 10);
	}
	print(L"surface-boot: ");
	print(what);
	print(L" failed: ");
	print(hex);
	print(L"\r\n");
}
#endif

/*
 * Return the first line of startup.nsh that starts with "\appliance\", which
 * build-internal-efi.py writes as the shell's kernel command. The line must be
 * printable ASCII, and its first word must be a path ending in "\zImage".
 * On success, start and length describe the line and path_length its first word.
 */
int surface_boot_find_command(const char *text, UINTN size, UINTN *start, UINTN *length, UINTN *path_length)
{
	static const char prefix[] = "\\appliance\\";
	static const char kernel[] = "\\zImage";
	UINTN line = 0;
	while (line < size) {
		UINTN end = line;
		while (end < size && text[end] != '\n')
			end++;
		UINTN stop = end;
		if (stop > line && text[stop - 1] == '\r')
			stop--;
		UINTN n = stop - line;
		int match = n >= sizeof(prefix) - 1;
		for (UINTN i = 0; match && i < sizeof(prefix) - 1; i++)
			match = text[line + i] == prefix[i];
		if (match) {
			if (n >= LINE_MAX)
				return 0;
			UINTN word = 0;
			int arguments = 0;
			for (UINTN i = 0; i < n; i++) {
				char c = text[line + i];
				if (c < 0x20 || c > 0x7e)
					return 0;
				if (c == ' ' && word == 0)
					word = i;
				else if (c != ' ' && word != 0)
					arguments = 1;
			}
			if (!arguments || word < sizeof(kernel) - 1)
				return 0;
			for (UINTN i = 0; i < sizeof(kernel) - 1; i++)
				if (text[line + word - (sizeof(kernel) - 1) + i] != kernel[i])
					return 0;
			*start = line;
			*length = n;
			*path_length = word;
			return 1;
		}
		line = end + 1;
	}
	return 0;
}

#ifndef SURFACE_BOOT_HOST_TEST

static EFI_STATUS read_file(EFI_FILE *root, const CHAR16 *name, UINTN limit, void **data, UINTN *size)
{
	EFI_FILE *file;
	EFI_STATUS status = root->Open(root, &file, name, EFI_FILE_MODE_READ, 0);
	if (EFI_ERROR(status))
		return status;
	EFI_FILE_INFO info;
	UINTN info_size = sizeof(info);
	status = file->GetInfo(file, &FileInfoGuid, &info_size, &info);
	if (!EFI_ERROR(status) && (info.FileSize == 0 || info.FileSize > limit))
		status = EFI_BAD_BUFFER_SIZE;
	void *buffer = 0;
	if (!EFI_ERROR(status))
		status = BS->AllocatePool(EFI_LOADER_DATA, (UINTN)info.FileSize, &buffer);
	UINTN done = 0;
	while (!EFI_ERROR(status) && done < (UINTN)info.FileSize) {
		UINTN chunk = (UINTN)info.FileSize - done;
		status = file->Read(file, &chunk, (UINT8 *)buffer + done);
		if (!EFI_ERROR(status) && chunk == 0)
			status = EFI_LOAD_ERROR;
		done += chunk;
	}
	file->Close(file);
	if (EFI_ERROR(status)) {
		if (buffer)
			BS->FreePool(buffer);
		return status;
	}
	*data = buffer;
	*size = done;
	return EFI_SUCCESS;
}

/* Append a file path node for path to the device path of device. */
static EFI_STATUS file_device_path(EFI_HANDLE device, const CHAR16 *path, UINTN path_length, EFI_DEVICE_PATH **result)
{
	UINT8 *prefix;
	EFI_STATUS status = BS->HandleProtocol(device, &DevicePathGuid, (void **)&prefix);
	if (EFI_ERROR(status))
		return status;
	UINTN prefix_size = 0;
	for (;;) {
		EFI_DEVICE_PATH *node = (EFI_DEVICE_PATH *)(prefix + prefix_size);
		UINTN node_size = node->Length[0] | (node->Length[1] << 8);
		if (node->Type == END_DEVICE_PATH_TYPE && node->SubType == END_ENTIRE_DEVICE_PATH_SUBTYPE)
			break;
		if (node_size < 4)
			return EFI_LOAD_ERROR;
		prefix_size += node_size;
	}
	UINTN file_size = 4 + (path_length + 1) * sizeof(CHAR16);
	UINT8 *buffer;
	status = BS->AllocatePool(EFI_LOADER_DATA, prefix_size + file_size + 4, (void **)&buffer);
	if (EFI_ERROR(status))
		return status;
	memcpy(buffer, prefix, prefix_size);
	UINT8 *file = buffer + prefix_size;
	file[0] = MEDIA_DEVICE_PATH;
	file[1] = MEDIA_FILEPATH_DP;
	file[2] = (UINT8)file_size;
	file[3] = (UINT8)(file_size >> 8);
	memcpy(file + 4, path, (path_length + 1) * sizeof(CHAR16));
	UINT8 *end = file + file_size;
	end[0] = END_DEVICE_PATH_TYPE;
	end[1] = END_ENTIRE_DEVICE_PATH_SUBTYPE;
	end[2] = 4;
	end[3] = 0;
	*result = (EFI_DEVICE_PATH *)buffer;
	return EFI_SUCCESS;
}

static EFI_STATUS boot_kernel(EFI_HANDLE self)
{
	EFI_LOADED_IMAGE *image;
	EFI_STATUS status = BS->HandleProtocol(self, &LoadedImageGuid, (void **)&image);
	if (EFI_ERROR(status)) {
		print_status(L"LoadedImage", status);
		return status;
	}
	EFI_SIMPLE_FILE_SYSTEM *volume;
	status = BS->HandleProtocol(image->DeviceHandle, &SimpleFileSystemGuid, (void **)&volume);
	if (EFI_ERROR(status)) {
		print_status(L"SimpleFileSystem", status);
		return status;
	}
	EFI_FILE *root;
	status = volume->OpenVolume(volume, &root);
	if (EFI_ERROR(status)) {
		print_status(L"OpenVolume", status);
		return status;
	}

	char *script;
	UINTN script_size;
	status = read_file(root, L"\\startup.nsh", STARTUP_MAX, (void **)&script, &script_size);
	root->Close(root);
	if (EFI_ERROR(status)) {
		print_status(L"read \\startup.nsh", status);
		return status;
	}
	UINTN start, length, path_length;
	if (!surface_boot_find_command(script, script_size, &start, &length, &path_length)) {
		print(L"surface-boot: no \\appliance\\...\\zImage command in \\startup.nsh\r\n");
		BS->FreePool(script);
		return EFI_NOT_FOUND;
	}

	CHAR16 path[LINE_MAX];
	CHAR16 *options;
	status = BS->AllocatePool(EFI_LOADER_DATA, (length + 1) * sizeof(CHAR16), (void **)&options);
	if (EFI_ERROR(status)) {
		print_status(L"allocate LoadOptions", status);
		BS->FreePool(script);
		return status;
	}
	for (UINTN i = 0; i < length; i++)
		options[i] = (CHAR16)(UINT8)script[start + i];
	options[length] = 0;
	for (UINTN i = 0; i < path_length; i++)
		path[i] = options[i];
	path[path_length] = 0;
	BS->FreePool(script);

	print(L"surface-boot: ");
	print(path);
	print(L"\r\n");

	EFI_DEVICE_PATH *kernel;
	status = file_device_path(image->DeviceHandle, path, path_length, &kernel);
	if (EFI_ERROR(status)) {
		print_status(L"kernel device path", status);
		BS->FreePool(options);
		return status;
	}
	EFI_HANDLE handle;
	status = BS->LoadImage(0, self, kernel, 0, 0, &handle);
	BS->FreePool(kernel);
	if (EFI_ERROR(status)) {
		print_status(L"LoadImage kernel", status);
		BS->FreePool(options);
		return status;
	}
	EFI_LOADED_IMAGE *loaded;
	status = BS->HandleProtocol(handle, &LoadedImageGuid, (void **)&loaded);
	if (EFI_ERROR(status)) {
		print_status(L"kernel LoadedImage", status);
		BS->FreePool(options);
		return status;
	}
	loaded->LoadOptions = options;
	loaded->LoadOptionsSize = (UINT32)((length + 1) * sizeof(CHAR16));
	status = BS->StartImage(handle, 0, 0);
	print_status(L"kernel StartImage", status);
	return EFI_ERROR(status) ? status : EFI_LOAD_ERROR;
}

EFI_STATUS efi_main(EFI_HANDLE self, EFI_SYSTEM_TABLE *system)
{
	ST = system;
	BS = system->BootServices;
	/* The EDK2 shell disarms the boot manager watchdog the same way. */
	BS->SetWatchdogTimer(0, 0, 0, 0);
	print(L"surface-boot: direct kernel start\r\n");
	boot_kernel(self);

	print(L"surface-boot: starting the UEFI shell instead\r\n");
	EFI_HANDLE shell;
	EFI_STATUS status = BS->LoadImage(0, self, 0, (void *)shell_image,
					  (UINTN)(shell_image_end - shell_image), &shell);
	if (EFI_ERROR(status)) {
		print_status(L"LoadImage shell", status);
		return status;
	}
	return BS->StartImage(shell, 0, 0);
}

#endif
