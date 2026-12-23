"""Equalize and master existing Sound recordings for periodic playback."""
import wave
import numpy as np

for name, slope in [('white', 0), ('pink', .5), ('brown', 1)]:
    source = 'white' if name == 'pink' else name
    with wave.open(source+'.wav') as src:
        samples = np.frombuffer(src.readframes(src.getnframes()), '<i2').reshape(-1,2).mean(axis=1)[48000:-48000]
    spectrum = np.fft.rfft(samples)
    freq = np.fft.rfftfreq(len(samples), 1/48000)
    # Circular all-pass dispersion spreads recorded transients across the loop.
    # Preserve the source spectrum and use the same filter at every wrap.
    # Cascaded phase filters with non-uniform group delays avoid a linear sweep.
    for delay in (0.023, 0.0913, 0.1371, 0.3397, 0.5179, 1.2713):
        spectrum *= np.exp(9j*np.sin(2*np.pi*freq*delay))
    # Shape recorded audio, avoiding sub-bass below the small speaker's range.
    weights = np.maximum(freq, 100)**(-slope)
    weights *= np.sin(np.clip((freq-60)/60, 0, 1)*np.pi/2)**2
    weights *= np.cos(np.clip((freq-15500)/4000, 0, 1)*np.pi/2)**2
    # Alternate spectrum correction and soft peak reduction to tame transients.
    for _ in range(12):
        spectrum *= weights / np.maximum(1e-12, abs(spectrum))
        out = np.fft.irfft(spectrum)
        out = np.tanh(out / (2.5*out.std()))
        spectrum = np.fft.rfft(out)
    # Level the existing recording with overlapping Hann windows. Circular
    # convolution keeps gain continuous across the last/first sample.
    window = np.hanning(4801)
    kernel = np.roll(np.pad(window/window.sum(), (0,len(out)-len(window))), -2400)
    for _ in range(2):
        power = np.fft.irfft(np.fft.rfft(out**2)*np.fft.rfft(kernel))
        out *= (np.mean(power)/np.maximum(power, 1e-10))**0.42
    out -= out.mean()
    out *= min(.26/out.std(), .89/max(abs(out)))
    print(name, 'RMS', out.std(), 'peak', max(abs(out)), 'block variation',
          np.percentile(out.reshape(-1,4800).std(axis=1),[1,99]))
    with wave.open('loops/'+name+'.wav','w') as dst:
        dst.setparams((1,2,48000,len(out),'NONE',''))
        dst.writeframes((out*32767).astype('<i2').tobytes())
