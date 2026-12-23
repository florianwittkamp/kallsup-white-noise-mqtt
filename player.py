"""One process per start so CoreAudio gets a fresh device list."""
import struct
import ctypes
import os
import sys
import wave
import time
import select
import numpy as np
import sounddevice as sd

def stream_device(stream):
    # sounddevice exposes a PortAudio stream pointer, not a CoreAudio ID.
    fn = ctypes.CDLL(sd._libname).PaMacCore_GetStreamOutputDevice
    fn.argtypes = [ctypes.c_void_p]
    fn.restype = ctypes.c_uint32
    return fn(int(sd._ffi.cast('uintptr_t', stream._ptr)))

def output(remote, callback):
    expected = remote.speakerOutput()
    if not expected:
        raise RuntimeError('Configured speaker is unavailable')
    for device in sd.query_devices():
        if device['name'] != os.environ.get('KALLSUP_NAME', 'KALLSUP') or device['max_output_channels'] < 2:
            continue
        try:
            stream = sd.OutputStream(device=device['index'], channels=2,
                                     samplerate=48000, blocksize=4096, latency="high",
                                     dtype='float32', callback=callback)
        except sd.PortAudioError:
            continue
        try:
            if stream_device(stream) == expected == remote.speakerOutput():
                return stream, expected
        except Exception:
            stream.close()
            raise
        stream.close()
    raise RuntimeError('No verified speaker output')

def read_volume(fd):
    # Each byte is one complete command. Discard superseded slider positions.
    data = os.read(fd, 4096)
    if not data:
        return None
    if data[-1] > 100:
        raise ValueError('Invalid volume')
    return len(data), data[-1]

def fade_gain(volume, frames_played, fade_frames):
    return volume / 100 * (min(1., frames_played / fade_frames) if fade_frames else 1.)

def play(name, volume, fade_seconds=0):
    with wave.open('loops/'+name+'.wav') as f:
        data = np.frombuffer(f.readframes(f.getnframes()), '<i2').astype('float32') / 32768
    pos = 0
    gain = 0.
    played = 0
    fade_frames = 48000 * fade_seconds
    requested = (0, volume)
    applied = None
    def fill(out, frames, timing, status):
        nonlocal pos, gain, played, applied
        current = requested
        played += frames
        target = fade_gain(current[1], played, fade_frames)
        out[:] = data.take(np.arange(pos,pos+frames), mode='wrap')[:,None]
        out *= np.linspace(gain,target,frames)[:,None]
        applied = current
        gain = target
        pos = (pos+frames)%len(data)

    remote = ctypes.CDLL('./audio.dylib')
    remote.speakerOutput.restype = ctypes.c_uint32
    stream, expected = output(remote, fill)
    with stream:
        remote.registerControls()
        last = None
        check_at = 0
        while stream.active:
            if time.monotonic() >= check_at:
                if remote.speakerOutput() != expected or stream_device(stream) != expected:
                    return
                check_at = time.monotonic() + 0.5
            remote.pumpControls()
            confirmed = applied
            if confirmed is not None and confirmed != last:
                os.write(1, struct.pack('!QB', *confirmed))
                last = confirmed
            if select.select([0],[],[],.01)[0]:
                command = read_volume(0)
                if command is None:
                    requested = (requested[0]+1, 0)
                    time.sleep(.22)
                    return
                count, value = command
                requested = (requested[0] + count, value)

if __name__ == '__main__':
    play(sys.argv[1],int(sys.argv[2]),int(sys.argv[3]) if len(sys.argv)>3 else 0)
