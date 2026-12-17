import asyncio, sys, wave, numpy as np, av, edge_tts
LINES = [
 ("ja-JP-NanamiNeural", "来週の生産計画を確認しましょう。不良率はどのくらいですか？", "test_ja.wav"),
 ("id-ID-GadisNeural", "Untuk line lima ratus sepuluh sudah siap, Pak. Besok kita mulai produksi pagi.", "test_id.wav"),
]
async def tts(v, t, f):
    await edge_tts.Communicate(t, v).save(f)
def to_wav(mp3, out, pad=0.8):
    c = av.open(mp3); rs = av.AudioResampler(format="s16", layout="mono", rate=16000); chunks = []
    for fr in c.decode(audio=0):
        for o in rs.resample(fr): chunks.append(o.to_ndarray().ravel())
    a = np.concatenate(chunks).astype("int16"); z = np.zeros(int(16000*pad), "int16")
    return np.concatenate([z, a, z])
outs = []
for v, t, f in LINES:
    asyncio.run(tts(v, t, f + ".mp3")); a = to_wav(f + ".mp3", f); outs.append(a)
    with wave.open(f, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(a.tobytes())
mix = np.concatenate([outs[0], np.zeros(16000, "int16"), outs[1]])
with wave.open("test_mix.wav", "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(mix.tobytes())
print("ok")
