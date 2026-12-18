/* SF-009 EFI timing record (separate EFI research; not in the Linux candidate).
 *
 * The record is written at real EFI execution boundaries by a hook on
 * gBS->LoadImage / gBS->StartImage (or the retained BootShim's boundary
 * instrumentation), never by a standalone function sampling the counter.
 *
 * The target page must be claimed first:
 *   AllocatePages(AllocateAddress, EfiLoaderData, 1, &address)
 * where `address` is a page reserved by the diagnostic DTB (reserved-memory).
 * If the allocation fails, the writer must not write at all.
 */
#ifndef SF9_RECORD_H
#define SF9_RECORD_H

typedef unsigned int u32;
typedef unsigned short u16;

#define SF9_MAGIC 0x54394653u
#define SF9_VERSION 2u
#define SF9_SIZE 40u
#define SF9_RATE_HZ 1000000u
#define SF9_STAGES 4

enum sf9_stage {
    SF9_STAGE_LOAD_IMAGE = 0,
    SF9_STAGE_START_IMAGE = 1,
    SF9_STAGE_SHELL = 2,
    SF9_STAGE_HANDOFF = 3,
};

struct sf9_record {
    u32 magic;             /* written last: a torn record has no magic */
    u16 version;
    u16 size;
    u32 rate_hz;
    u32 flags;
    u32 stage[SF9_STAGES]; /* raw TMR usec; 0xffffffff = not reached */
    u32 reserved;
    u32 crc32;             /* over the 36 bytes before this field */
} __attribute__((packed));

/* Zero the record, set identity, and clear every stage (magic stays 0). */
void sf9_record_init(struct sf9_record *record);
/* Capture one real boundary; ignored if the record is already committed. */
void sf9_record_mark(struct sf9_record *record, enum sf9_stage stage, u32 tmr_usec);
/* CRC, then commit by writing the magic last. */
void sf9_record_finalize(struct sf9_record *record);
u32 sf9_tmr_read(void);

#endif
