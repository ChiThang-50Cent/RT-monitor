"""Play 48 kHz stereo s16le from stdin on the Surface speakers.

surface_audio.py passes this file to python3 on the Surface over SSH, so nothing is installed there.
"""
import ctypes as C
import sys

RATE = 48000
CHUNK = 480
# Playback starts half full. The empty half takes the burst that follows a network stall.
BUFFER_US = 160000
START = RATE * BUFFER_US // 2000000
# +6 dB, the maximum, so that 70% on the PC is a normal level. The codec powers up at 0, which is mute.
SPEAKER_VOLUME = 127
MIXER, PREPARED, S16_LE, INTERLEAVED, NONBLOCK = 2, 2, 2, 3, 1

alsa = C.CDLL('libasound.so.2')
alsa.snd_strerror.restype = C.c_char_p
alsa.snd_ctl_elem_value_set_integer.argtypes = [C.c_void_p, C.c_uint, C.c_long]
alsa.snd_pcm_avail_update.restype = C.c_long
alsa.snd_pcm_writei.argtypes = [C.c_void_p, C.c_char_p, C.c_ulong]
alsa.snd_pcm_writei.restype = C.c_long


def check(result):
    if result < 0:
        raise SystemExit('speakers: ' + alsa.snd_strerror(result).decode())
    return result


def unmute():
    control, value = C.c_void_p(), C.c_void_p()
    check(alsa.snd_ctl_open(C.byref(control), b'hw:WM8962', 0))
    check(alsa.snd_ctl_elem_value_malloc(C.byref(value)))
    alsa.snd_ctl_elem_value_set_interface(value, MIXER)
    alsa.snd_ctl_elem_value_set_name(value, b'Speaker Volume')
    for channel in range(2):
        alsa.snd_ctl_elem_value_set_integer(value, channel, SPEAKER_VOLUME)
    check(alsa.snd_ctl_elem_write(control, value))
    alsa.snd_ctl_elem_value_free(value)
    alsa.snd_ctl_close(control)


def main():
    pcm = C.c_void_p()
    check(alsa.snd_pcm_open(C.byref(pcm), b'hw:WM8962', 0, NONBLOCK))
    check(alsa.snd_pcm_set_params(pcm, S16_LE, INTERLEAVED, 2, RATE, 0, BUFFER_US))
    unmute()
    size = check(alsa.snd_pcm_avail_update(pcm))
    print('ready', flush=True)
    while len(data := sys.stdin.buffer.read(CHUNK * 4)) == CHUNK * 4:
        free = alsa.snd_pcm_avail_update(pcm)
        if free < 0:  # The buffer ran dry: the PC sends nothing during silence.
            check(alsa.snd_pcm_recover(pcm, free, 1))
            free = check(alsa.snd_pcm_avail_update(pcm))
        if free < CHUNK:  # Drop the chunk instead of adding delay.
            continue
        check(alsa.snd_pcm_writei(pcm, data, CHUNK))
        if size - free + CHUNK >= START and alsa.snd_pcm_state(pcm) == PREPARED:
            check(alsa.snd_pcm_start(pcm))


main()
