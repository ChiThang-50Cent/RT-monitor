#include "sf9_record.h"

/* Tegra TMR microsecond counter (32-bit, 1 MHz). */
#define SF9_TMR_ADDR 0x60005010u

u32 sf9_tmr_read(void)
{
    return *(volatile u32 *)SF9_TMR_ADDR;
}

static u32 sf9_crc32(const unsigned char *data, u32 length)
{
    u32 crc = 0xffffffffu;
    for (u32 i = 0; i < length; i++) {
        crc ^= data[i];
        for (int bit = 0; bit < 8; bit++)
            crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
    }
    return ~crc;
}

void sf9_record_init(struct sf9_record *record)
{
    unsigned char *bytes = (unsigned char *)record;
    for (u32 i = 0; i < SF9_SIZE; i++)
        bytes[i] = 0;
    record->version = SF9_VERSION;
    record->size = SF9_SIZE;
    record->rate_hz = SF9_RATE_HZ;
    for (int i = 0; i < SF9_STAGES; i++)
        record->stage[i] = 0xffffffffu;
}

void sf9_record_mark(struct sf9_record *record, enum sf9_stage stage, u32 tmr_usec)
{
    if (record->magic == SF9_MAGIC)
        return;
    if (stage < 0 || stage >= SF9_STAGES)
        return;
    record->stage[stage] = tmr_usec;
}

void sf9_record_finalize(struct sf9_record *record)
{
    if (record->magic == SF9_MAGIC)
        return;
    record->magic = SF9_MAGIC;
    record->crc32 = sf9_crc32((const unsigned char *)record, SF9_SIZE - 4);
    record->magic = SF9_MAGIC;  /* commit: the CRC covers the magic value */
}
