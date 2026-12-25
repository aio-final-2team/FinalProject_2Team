import sys, subprocess, numpy as np
raw = subprocess.run(["ffmpeg","-loglevel","error","-i",sys.argv[1],"-ac","1","-ar","16000","-f","s16le","-"],capture_output=True).stdout
x = np.frombuffer(raw, np.int16).astype(float)/32768
print(f"길이 {len(x)/16000:.1f}초")
for i in range(0, len(x)-16000, 16000*2):
    seg = x[i:i+16000]; f = np.abs(np.fft.rfft(seg*np.hanning(len(seg))))
    db = lambda hz: 20*np.log10(f[hz-5:hz+6].max()+1e-9)
    print(f"{i/16000:5.0f}s  440Hz(담임) {db(440):6.1f}dB  1500Hz(보호자) {db(1500):6.1f}dB  바닥 {20*np.log10(np.median(f)+1e-9):6.1f}dB")
