# -*- coding: utf-8 -*-
"""Subtitle Rapat - subtitle terjemahan Jepang -> Indonesia untuk meeting Zoom.

Menangkap suara yang keluar dari speaker (WASAPI loopback), memotongnya per kalimat,
mengenali bahasa tiap kalimat, lalu menampilkan subtitle melayang:
  baris 1: teks Jepang asli, baris 2: romaji, baris 3: terjemahan Indonesia.
Online: Groq (Whisper large-v3 + LLM). Offline: faster-whisper + NLLB-200 (CTranslate2).
"""
import os, sys, io, json, time, queue, threading, wave, re, datetime, traceback, webbrowser

APP = "Subtitle Rapat"
VERSION = "1.4.0"
APPDATA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "SubtitleRapat")
LOCALDATA = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "SubtitleRapat")
MODEL_DIR = os.path.join(LOCALDATA, "models")
WHISPER_DIR = os.path.join(MODEL_DIR, "whisper-small")
NLLB_DIR = os.path.join(MODEL_DIR, "nllb-600m")
NOTES_DIR = os.path.join(os.path.expanduser("~"), "Documents", "Subtitle Rapat")
CFG_PATH = os.path.join(APPDATA, "config.json")
LOG_PATH = os.path.join(LOCALDATA, "log.txt")
GROQ = "https://api.groq.com/openai/v1"
LLM_PREF = ["llama-3.3-70b-versatile", "openai/gpt-oss-120b", "openai/gpt-oss-20b",
            "meta-llama/llama-4-maverick-17b-128e-instruct", "llama-3.1-8b-instant"]
WHISPER_REPO = "Systran/faster-whisper-small"
NLLB_REPOS = ["JustFrederik/nllb-200-distilled-600M-ct2-int8", "pulkitchowdry/nllb-600m-ct2-int8"]
NLLB_SPM_REPO = "facebook/nllb-200-distilled-600M"
SR = 16000

DEFAULT_CFG = {
    "api_key": "", "gemini_key": "", "deepgram_key": "", "mode": "auto", "first_run_done": False, "show_ja": True, "show_romaji": True, "show_id_lines": True,
    "font": 18, "width": 900, "opacity": 0.88, "x": None, "y": None, "device": "default",
    "sensitivity": 3, "save_notes": True,
}

os.makedirs(APPDATA, exist_ok=True); os.makedirs(LOCALDATA, exist_ok=True)
# exe tanpa konsol: stdout/stderr = None -> beberapa pustaka (tqdm) crash saat menulis progres
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


def log(*a):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in a) + "\n")
    except Exception:
        pass


def load_cfg():
    c = dict(DEFAULT_CFG)
    try:
        with open(CFG_PATH, encoding="utf-8") as f:
            c.update(json.load(f))
    except Exception:
        pass
    return c


def save_cfg(c):
    try:
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(c, f, indent=1, ensure_ascii=False)
    except Exception as e:
        log("save cfg", e)


# ---------------------------------------------------------------- teks & bahasa
KANA = re.compile(r"[\u3040-\u30ff]")
CJK = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\uff66-\uff9f]")
HALLU = ["ご視聴ありがとうございました", "ご視聴ありがとう", "チャンネル登録", "最後までご視聴", "おやすみなさい",
         "terima kasih telah menonton", "terima kasih sudah menonton", "subtitle by", "thank you for watching",
         "字幕", "amara.org", "ありがとうございました。ありがとうございました"]
LANG_MAP = {"japanese": "ja", "ja": "ja", "indonesian": "id", "id": "id", "malay": "id", "ms": "id",
            "javanese": "id", "jw": "id", "sundanese": "id", "su": "id", "english": "en", "en": "en"}


def decide_lang(detected, text):
    """Tentukan bahasa akhir: ja / id / en, dengan cek huruf sebagai penentu utama."""
    d = LANG_MAP.get((detected or "").lower().strip(), None)
    if CJK.search(text):
        n = len(CJK.findall(text)); latin = len(re.findall(r"[A-Za-z]", text))
        if n >= latin / 3:
            return "ja"
    if d in ("id", "en"):
        return d
    if d == "ja":
        return "id"  # whisper bilang Jepang tapi tulisannya Latin -> anggap Indonesia
    return "id"


def is_hallucination(text):
    t = text.strip().lower()
    if len(t) < 2:
        return True
    for h in HALLU:
        if h.lower() in t and len(t) < len(h) + 12:
            return True
    # pengulangan berlebihan
    if len(t) > 20 and len(set(t)) < 6:
        return True
    return False


_kks = None


def romaji(text):
    global _kks
    try:
        if _kks is None:
            import pykakasi
            _kks = pykakasi.kakasi()
        parts = []
        for it in _kks.convert(text):
            h = it.get("hepburn", "")
            if it.get("orig") == "は" and h == "ha":
                h = "wa"
            parts.append(h)
        s = " ".join(p for p in parts if p)
        s = re.sub(r"\s+([.,!?。、？！])", r"\1", s)
        s = s.replace("。", ".").replace("、", ",").replace("？", "?").replace("！", "!")
        s = s.replace("uu", "ū").replace("ou", "ō")
        return re.sub(r"\s+", " ", s).strip()
    except Exception as e:
        log("romaji", e)
        return ""


def wav_bytes(samples):
    import numpy as np
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm)
    return b.getvalue()


# ---------------------------------------------------------------- mesin ONLINE (Groq)
class OnlineEngine:
    name = "groq"

    def __init__(self, key):
        self.key = key.strip()
        self.llm = None
        self.last_call = 0.0
        self.skip = set()
        self.asr_block = {}
        self.remaining = {}

    def _h(self):
        return {"Authorization": "Bearer " + self.key}

    def check(self):
        import requests
        r = requests.get(GROQ + "/models", headers=self._h(), timeout=15)
        r.raise_for_status()
        ids = [m["id"] for m in r.json().get("data", [])]
        for m in LLM_PREF:
            if m in ids and m not in self.skip:
                self.llm = m
                break
        if not self.llm:
            cands = [i for i in ids if i not in self.skip and "whisper" not in i and "guard" not in i and "tts" not in i
                     and "orpheus" not in i and "compound" not in i]
            self.llm = cands[0] if cands else "llama-3.3-70b-versatile"
        log("online ok, llm =", self.llm)
        return self.llm

    ASR_MODELS = ["whisper-large-v3", "whisper-large-v3-turbo"]  # batas harian dihitung per model

    def transcribe(self, samples):
        import requests
        avail = [m for m in self.ASR_MODELS if time.time() >= self.asr_block.get(m, 0)]
        if not avail:
            wait = min(self.asr_block.values()) - time.time()
            raise RuntimeError("QUOTA_DAY pengenal suara Groq habis, pulih ±%d menit lagi" % max(1, wait // 60))
        gap = time.time() - self.last_call
        if gap < 3.1:  # batas gratis 20 permintaan/menit
            time.sleep(3.1 - gap)
        last_err = None
        for model in avail:
            self.last_call = time.time()
            files = {"file": ("audio.wav", wav_bytes(samples), "audio/wav")}
            data = {"model": model, "response_format": "verbose_json", "temperature": "0"}
            r = requests.post(GROQ + "/audio/transcriptions", headers=self._h(), files=files, data=data, timeout=30)
            if r.status_code == 429:
                txt = r.text
                log("whisper 429", model, txt[:220])
                if "per day" in txt or "RPD" in txt or "ASD" in txt or "audio seconds per day" in txt.lower():
                    self.asr_block[model] = time.time() + self._try_again(txt, 3600)
                    self.remaining[model] = 0
                else:  # batas per menit/jam
                    self.asr_block[model] = time.time() + min(120, self._try_again(txt, 30))
                last_err = RuntimeError("RATE_LIMIT " + txt[:120])
                continue
            r.raise_for_status()
            try:
                self.remaining[model] = int(r.headers.get("x-ratelimit-remaining-requests", -1))
            except Exception:
                pass
            j = r.json()
            segs = j.get("segments") or []
            good = [s for s in segs if not (s.get("no_speech_prob", 0) > 0.6 and s.get("avg_logprob", 0) < -0.8)]
            text = "".join(s.get("text", "") for s in good).strip() if segs else (j.get("text") or "").strip()
            return text, j.get("language", "")
        if all(time.time() < self.asr_block.get(m, 0) and self.remaining.get(m, 1) == 0 for m in self.ASR_MODELS):
            raise RuntimeError("QUOTA_DAY pengenal suara Groq habis untuk hari ini")
        raise last_err or RuntimeError("RATE_LIMIT")

    def quota_text(self):
        parts = [str(self.remaining[m]) for m in self.ASR_MODELS if self.remaining.get(m, -1) >= 0]
        return ("Groq sisa " + "+".join(parts)) if parts else ""

    @staticmethod
    def _try_again(txt, default):
        m = re.search(r"try again in ((?:\d+h)?(?:\d+m)?(?:[\d.]+s)?)", txt)
        if not m or not m.group(1):
            return default
        t = m.group(1); sec = 0.0
        for v, u in re.findall(r"([\d.]+)([hms])", t):
            sec += float(v) * {"h": 3600, "m": 60, "s": 1}[u]
        return max(5, sec + 5)

    @staticmethod
    def _retry_after(r):
        try:
            return min(30.0, float(r.headers.get("retry-after", "5")))
        except Exception:
            return 5.0

    def translate(self, text, src, context):
        last = None
        for _ in range(len(LLM_PREF) + 1):
            try:
                return self._translate(text, src, context)
            except RuntimeError as e:
                last = e
                if "RATE_LIMIT" in str(e) and self.llm:
                    # model ini kena batas -> pindah ke model lain (batasnya terpisah)
                    log("llm 429 di", self.llm, "-> ganti model")
                    self.skip.add(self.llm); self.llm = None
                    continue
                if "model tidak tersedia" in str(e):
                    continue
                raise
        raise last

    def _translate(self, text, src, context):
        import requests
        if not self.llm:
            self.check()
        srcname = {"ja": "Japanese", "en": "English"}.get(src, src)
        sysmsg = ("You are a professional interpreter at PT Asano Gear Indonesia (automotive gear "
                  "manufacturer, Karawang). Translate the user's " + srcname + " sentence from a live meeting "
                  "into natural, concise Indonesian. Keep part numbers, line names, model codes and person "
                  "names as is (add -san if used). Output ONLY the Indonesian translation, nothing else.")
        if src == "ja":
            sysmsg = sysmsg.replace("Output ONLY the Indonesian translation, nothing else.",
                                    'Also give the Hepburn romaji of the Japanese sentence, with words separated by '
                                    'spaces and particles written separately (wa, wo, ni, de, ga, ne, ka). '
                                    'Reply ONLY with JSON: {"id": "<Indonesian translation>", "romaji": "<romaji>"}')
        msgs = [{"role": "system", "content": sysmsg}]
        if context:
            msgs.append({"role": "system", "content": "Previous lines for context (do not translate):\n" + "\n".join(context[-4:])})
        msgs.append({"role": "user", "content": text})
        body = {"model": self.llm, "messages": msgs, "temperature": 0.2, "max_tokens": 400}
        if self.llm.startswith("openai/gpt-oss"):
            body["reasoning_effort"] = "low"
        r = requests.post(GROQ + "/chat/completions", headers=self._h(), json=body, timeout=30)
        if r.status_code == 404 or (r.status_code == 400 and "model" in r.text.lower()):
            self.llm = None
            LLM_PREF.remove(body["model"]) if body["model"] in LLM_PREF else None
            raise RuntimeError("model tidak tersedia: " + body["model"])
        if r.status_code == 429:
            raise RuntimeError("RATE_LIMIT " + r.text[:120])
        r.raise_for_status()
        out = r.json()["choices"][0]["message"]["content"] or ""
        out = re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip()
        return parse_tr(self, text, src, out)


def parse_tr(eng, text, src, out):
    """Ambil terjemahan (+romaji) dari jawaban AI; simpan romaji di eng.romaji_for."""
    eng.romaji_for = (None, None)
    if src == "ja":
        m = re.search(r"\{.*\}", out, re.S)
        if m:
            try:
                j = json.loads(m.group(0))
                tr = (j.get("id") or "").strip()
                ro = (j.get("romaji") or "").strip()
                if tr:
                    if ro:
                        eng.romaji_for = (text, ro)
                    return tr
            except Exception:
                pass
    return out.strip().strip('"').strip()


# ---------------------------------------------------------------- mesin OFFLINE
def offline_ready():
    return (os.path.exists(os.path.join(WHISPER_DIR, "model.bin")) and
            os.path.exists(os.path.join(NLLB_DIR, "model.bin")) and
            os.path.exists(os.path.join(NLLB_DIR, "sentencepiece.bpe.model")))


def download_offline(progress=lambda s: None):
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    from huggingface_hub import snapshot_download, hf_hub_download
    os.makedirs(MODEL_DIR, exist_ok=True)
    if not os.path.exists(os.path.join(WHISPER_DIR, "model.bin")):
        progress("Mengunduh model pengenal suara (±480 MB)...")
        snapshot_download(WHISPER_REPO, local_dir=WHISPER_DIR)
    if not os.path.exists(os.path.join(NLLB_DIR, "model.bin")):
        last = None
        for repo in NLLB_REPOS:
            try:
                progress("Mengunduh model penerjemah (±620 MB)...")
                snapshot_download(repo, local_dir=NLLB_DIR)
                if os.path.exists(os.path.join(NLLB_DIR, "model.bin")):
                    break
            except Exception as e:
                last = e; log("nllb repo gagal", repo, e)
        if not os.path.exists(os.path.join(NLLB_DIR, "model.bin")):
            raise RuntimeError("Gagal mengunduh model penerjemah: %s" % last)
    if not os.path.exists(os.path.join(NLLB_DIR, "sentencepiece.bpe.model")):
        progress("Mengunduh kamus penerjemah...")
        hf_hub_download(NLLB_SPM_REPO, "sentencepiece.bpe.model", local_dir=NLLB_DIR)
    progress("Model offline siap.")


class OfflineEngine:
    NLLB_CODE = {"ja": "jpn_Jpan", "en": "eng_Latn", "id": "ind_Latn"}

    def __init__(self):
        from faster_whisper import WhisperModel
        import ctranslate2, sentencepiece as spm
        th = max(2, (os.cpu_count() or 4) - 1)
        self.asr = WhisperModel(WHISPER_DIR, device="cpu", compute_type="int8", cpu_threads=th)
        self.tr = ctranslate2.Translator(NLLB_DIR, device="cpu", compute_type="int8", intra_threads=th)
        self.sp = spm.SentencePieceProcessor(model_file=os.path.join(NLLB_DIR, "sentencepiece.bpe.model"))

    def transcribe(self, samples):
        segs, info = self.asr.transcribe(samples, beam_size=1, vad_filter=False,
                                         condition_on_previous_text=False, temperature=0.0)
        lang = info.language
        try:
            probs = dict(info.all_language_probs or [])
            if lang not in ("ja", "id", "ms", "en"):
                best = max(("ja", "id", "ms", "en"), key=lambda k: probs.get(k, 0))
                if probs.get(best, 0) > 0.05:
                    segs, info = self.asr.transcribe(samples, beam_size=1, language="id" if best == "ms" else best,
                                                     vad_filter=False, condition_on_previous_text=False)
                    lang = best
        except Exception:
            pass
        out = []
        for s in segs:
            if s.no_speech_prob > 0.6 and s.avg_logprob < -0.8:
                continue
            out.append(s.text)
        return "".join(out).strip(), lang

    def translate(self, text, src, context=None):
        sl = self.NLLB_CODE.get(src, "jpn_Jpan")
        toks = [sl] + self.sp.encode(text, out_type=str) + ["</s>"]
        res = self.tr.translate_batch([toks], target_prefix=[["ind_Latn"]], beam_size=2, max_decoding_length=256)
        hyp = [t for t in res[0].hypotheses[0] if t not in ("ind_Latn", "</s>")]
        return self.sp.decode(hyp).strip()


# ---------------------------------------------------------------- pengenal suara ONLINE utama (Deepgram)
DEEPGRAM = "https://api.deepgram.com/v1"
CJK_SPACE = re.compile(r"(?<=[\u3000-\u30ff\u4e00-\u9fff\uff00-\uffef])\s+(?=[\u3000-\u30ff\u4e00-\u9fff\uff00-\uffef])")


class DeepgramEngine:
    name = "deepgram"
    translate = None  # hanya pengenal suara; terjemahan lewat Groq/Gemini/offline
    # urutan percobaan parameter; yang pertama berhasil dipakai terus
    VARIANTS = [
        [("model", "nova-3"), ("detect_language", "ja"), ("detect_language", "id"), ("detect_language", "en")],
        [("model", "nova-3"), ("detect_language", "true")],
        [("model", "nova-2"), ("detect_language", "ja"), ("detect_language", "id"), ("detect_language", "en")],
        [("model", "nova-2"), ("detect_language", "true")],
    ]

    def __init__(self, key):
        self.key = key.strip()
        self.variant = None
        self.project = None
        self.balance = None
        self.calls = 0

    def _h(self, ctype=None):
        h = {"Authorization": "Token " + self.key}
        if ctype:
            h["Content-Type"] = ctype
        return h

    def check(self):
        import requests
        r = requests.get(DEEPGRAM + "/projects", headers=self._h(), timeout=15)
        if r.status_code in (401, 403):
            raise RuntimeError("401 kunci Deepgram salah")
        r.raise_for_status()
        ps = r.json().get("projects") or []
        self.project = ps[0]["project_id"] if ps else None
        self.refresh_balance()
        log("deepgram ok, project", self.project, "saldo", self.balance)
        return True

    def refresh_balance(self):
        import requests
        if not self.project:
            return
        try:
            r = requests.get("%s/projects/%s/balances" % (DEEPGRAM, self.project), headers=self._h(), timeout=10)
            if r.ok:
                b = r.json().get("balances") or []
                if b:
                    self.balance = float(b[0].get("amount", 0))
        except Exception as e:
            log("saldo deepgram", repr(e))

    def quota_text(self):
        return "Deepgram sisa $%.2f" % self.balance if self.balance is not None else ""

    def transcribe(self, samples):
        import requests
        data = wav_bytes(samples)
        variants = [self.variant] if self.variant else self.VARIANTS
        last = None
        for v in variants:
            params = list(v) + [("smart_format", "true"), ("punctuate", "true")]
            r = requests.post(DEEPGRAM + "/listen", params=params, headers=self._h("audio/wav"), data=data, timeout=30)
            if r.status_code == 400 and self.variant is None:
                log("deepgram varian ditolak", v, r.text[:160]); last = r.text[:120]
                continue
            if r.status_code in (401, 403):
                raise RuntimeError("401 kunci Deepgram salah")
            if r.status_code == 402 or "insufficient" in r.text.lower():
                raise RuntimeError("QUOTA_DAY kredit Deepgram habis")
            if r.status_code == 429:
                raise RuntimeError("RATE_LIMIT deepgram")
            r.raise_for_status()
            if self.variant is None:
                self.variant = v; log("deepgram pakai", v)
            ch = (r.json().get("results", {}).get("channels") or [{}])[0]
            alt = (ch.get("alternatives") or [{}])[0]
            text = CJK_SPACE.sub("", (alt.get("transcript") or "").strip())
            if alt.get("confidence", 1) < 0.35 and len(text) < 12:
                text = ""
            self.calls += 1
            if self.calls % 40 == 0:
                threading.Thread(target=self.refresh_balance, daemon=True).start()
            return text, ch.get("detected_language", "")
        raise RuntimeError("Deepgram menolak semua pengaturan: %s" % last)


# ---------------------------------------------------------------- mesin ONLINE cadangan (Google Gemini)
GEMINI = "https://generativelanguage.googleapis.com/v1beta"


class GeminiEngine:
    name = "gemini"

    def __init__(self, key):
        self.key = key.strip()
        self.model = None
        self._last = (None, None)
        self.last_call = 0.0

    def _h(self):
        return {"x-goog-api-key": self.key, "Content-Type": "application/json"}

    def check(self):
        import requests
        r = requests.get(GEMINI + "/models?pageSize=200", headers=self._h(), timeout=15)
        if r.status_code in (400, 401, 403):
            raise RuntimeError("401 kunci Gemini salah: " + r.text[:100])
        r.raise_for_status()
        names = []
        for m in r.json().get("models", []):
            n = m.get("name", "").replace("models/", "")
            if "generateContent" not in m.get("supportedGenerationMethods", []):
                continue
            if "flash" not in n or any(x in n for x in ("image", "tts", "live", "embed", "transcribe", "audio", "thinking", "exp")):
                continue
            names.append(n)

        def score(n):
            v = re.findall(r"(\d+(?:\.\d+)?)", n)
            ver = float(v[0]) if v else 0
            return (0 if "preview" in n else 1, 1 if "lite" in n else 0, ver, 0 if re.search(r"-\d{3,}", n) else 1)
        names.sort(key=score, reverse=True)
        self.model = names[0] if names else "gemini-2.5-flash"
        log("gemini ok, model =", self.model)
        return self.model

    def _post(self, parts, json_out):
        import requests
        if not self.model:
            self.check()
        gap = time.time() - self.last_call
        if gap < 4.0:  # paket gratis: batasi permintaan per menit
            time.sleep(4.0 - gap)
        self.last_call = time.time()
        body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": {"temperature": 0.1}}
        if json_out:
            body["generationConfig"]["responseMimeType"] = "application/json"
        r = requests.post("%s/models/%s:generateContent" % (GEMINI, self.model), headers=self._h(), json=body, timeout=40)
        if r.status_code == 429:
            raise RuntimeError("RATE_LIMIT gemini " + r.text[:100])
        if r.status_code == 404:
            self.model = None
            raise RuntimeError("model gemini tidak tersedia")
        r.raise_for_status()
        c = r.json().get("candidates") or []
        if not c:
            return ""
        return "".join(p.get("text", "") for p in c[0].get("content", {}).get("parts", []) if not p.get("thought"))

    def transcribe(self, samples):
        import base64
        prompt = ("This audio is from a live business meeting at PT Asano Gear Indonesia (automotive gears). "
                  "Speakers use Japanese, Indonesian, or sometimes English. Transcribe exactly what is said in the "
                  "ORIGINAL language (Japanese in kanji/kana), then translate it into natural Indonesian. "
                  "If there is no clear speech, return empty text. Reply ONLY with JSON: "
                  '{"lang": "ja" or "id" or "en", "text": "<transcript>", "id": "<Indonesian translation>", '
                  '"romaji": "<Hepburn romaji with spaces between words, only if Japanese>"}')
        out = self._post([{"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(wav_bytes(samples)).decode()}},
                          {"text": prompt}], True)
        m = re.search(r"\{.*\}", out, re.S)
        j = json.loads(m.group(0)) if m else {}
        text = (j.get("text") or "").strip()
        self._last = (text, (j.get("id") or "").strip())
        ro = (j.get("romaji") or "").strip()
        self._last_ro = (text, ro) if ro else (None, None)
        return text, j.get("lang", "")

    def translate(self, text, src, context=None):
        if self._last[0] == text and self._last[1]:
            self.romaji_for = getattr(self, "_last_ro", (None, None))
            return self._last[1]
        srcname = {"ja": "Japanese", "en": "English"}.get(src, src)
        if src == "ja":
            p = ("Translate this Japanese sentence from a meeting at an automotive gear factory into natural, concise "
                 "Indonesian, and give its Hepburn romaji with spaces between words. Reply ONLY with JSON: "
                 '{"id": "<Indonesian>", "romaji": "<romaji>"}\n\n' + text)
            return parse_tr(self, text, src, self._post([{"text": p}], True))
        p = ("Translate this %s sentence from a meeting at an automotive gear factory into natural, concise "
             "Indonesian. Output only the translation.\n\n%s" % (srcname, text))
        self.romaji_for = (None, None)
        return self._post([{"text": p}], False).strip().strip('"')


# ---------------------------------------------------------------- pemroses
class Processor:
    """Menerima potongan audio, menghasilkan dict hasil ke out_q.
    Urutan: Groq -> Gemini -> offline (yang tersedia)."""

    def __init__(self, cfg, out_q, status):
        self.cfg, self.out_q, self.status = cfg, out_q, status
        self.engines = {}
        self.offline = None
        self.context = []
        self.fail_until = {}

    def _get_offline(self):
        if self.offline is None:
            if not offline_ready():
                raise RuntimeError("Model offline belum diunduh")
            self.status("Memuat model offline...")
            self.offline = OfflineEngine()
        return self.offline

    CFGKEY = {"deepgram": "deepgram_key", "groq": "api_key", "gemini": "gemini_key"}

    def _get(self, name):
        key = (self.cfg.get(self.CFGKEY[name]) or "").strip()
        if not key:
            return None
        e = self.engines.get(name)
        if e is None or e.key != key:
            e = {"deepgram": DeepgramEngine, "groq": OnlineEngine, "gemini": GeminiEngine}[name](key)
            e.check()
            self.engines[name] = e
        return e

    def _online_names(self, translators=False):
        order = ("groq", "gemini") if translators else ("deepgram", "groq", "gemini")
        return [n for n in order if (self.cfg.get(self.CFGKEY[n]) or "").strip()]

    def process(self, samples, t0):
        mode = self.cfg.get("mode", "auto")
        res, used, errs = None, None, []
        names = self._online_names() if mode in ("auto", "online") else []  # "hemat": suara selalu offline
        for i, n in enumerate(names):
            if time.time() < self.fail_until.get(n, 0):
                continue
            try:
                eng = self._get(n)
                text, lang = eng.transcribe(samples)
                res = self._finish(eng, text, lang)
                used = n
                self.fail_until[n] = 0
                break
            except Exception as e:
                log(n, "gagal:", repr(e))
                errs.append("%s: %s" % (n.capitalize(), self._short(e)))
                if "401" in str(e) or "Invalid API Key" in str(e):
                    self.engines.pop(n, None)
                has_backup = (i + 1 < len(names)) or (mode == "auto" and offline_ready())
                if "QUOTA_DAY" in str(e):
                    pass  # mesin sendiri sudah tahu kapan kuota pulih; penerjemahnya tetap boleh dipakai
                elif has_backup:  # istirahatkan sebentar, pakai cadangan dulu
                    self.fail_until[n] = time.time() + (60 if "RATE_LIMIT" in str(e) else 20)
        if used is None and mode in ("auto", "offline", "hemat") and (mode != "auto" or offline_ready()):
            try:
                eng = self._get_offline()
                text, lang = eng.transcribe(samples)
                res = self._finish(eng, text, lang)
                used = "offline"
            except Exception as e:
                log("offline gagal:", repr(e), traceback.format_exc())
                errs.append("Offline: " + self._short(e))
        if used is None:
            if errs:
                self.status("Gagal (%s), mencoba lagi di kalimat berikutnya" % "; ".join(errs))
            elif mode == "auto" and not names and not offline_ready():
                self.status("Isi kunci API atau unduh model offline dulu")
            return
        if res:
            res["engine"] = used
            res["time"] = t0
            self.out_q.put(res)
        q = " · ".join(t for t in (self.engines[n].quota_text() for n in ("deepgram", "groq")
                                    if n in self.engines and hasattr(self.engines[n], "quota_text")) if t)
        label = used if used != "offline" else ("offline" + (" + terjemah online" if res and res.get("tr_online") else ""))
        self.status("Mendengarkan (%s)" % label + (" — cadangan dipakai" if errs else "") + (" · " + q if q else ""))

    def _translate_any(self, eng, text, lang):
        """Utamakan penerjemah online (lebih bagus), lalu offline. Return (teks, online?)."""
        order = []
        if not isinstance(eng, OfflineEngine) and callable(getattr(eng, "translate", None)):
            order.append(eng)
        for n in self._online_names(translators=True):
            if time.time() < self.fail_until.get(n, 0) and order:
                continue
            try:
                e2 = self._get(n)
                if e2 not in order:
                    order.append(e2)
            except Exception as e:
                log("siapkan penerjemah", n, repr(e))
        if self.cfg.get("mode") == "offline":
            order = []  # offline murni: tidak memakai internet sama sekali
        for e2 in order:
            try:
                tr = e2.translate(text, lang, self.context)
                rf = getattr(e2, "romaji_for", (None, None))
                self.ai_romaji = rf[1] if rf[0] == text else None
                return tr, True
            except Exception as e:
                log("translate gagal", getattr(e2, "name", "?"), repr(e))
        if offline_ready():
            try:
                return self._get_offline().translate(text, lang), False
            except Exception as e:
                log("translate offline gagal", repr(e))
        return "(terjemahan gagal)", False

    def _finish(self, eng, text, lang):
        text = (text or "").strip()
        if not text or is_hallucination(text):
            return None
        lang = decide_lang(lang, text)
        r = {"lang": lang, "src": text, "romaji": "", "id": text}
        if lang in ("ja", "en"):
            self.ai_romaji = None
            r["id"], r["tr_online"] = self._translate_any(eng, text, lang)
            if lang == "ja":
                r["romaji"] = self.ai_romaji or romaji(text)
        self.context.append(text)
        self.context = self.context[-6:]
        return r

    @staticmethod
    def _short(e):
        s = str(e)
        if "401" in s or "Invalid API Key" in s or "API key not valid" in s or "kunci Gemini salah" in s:
            return "kunci API salah"
        if "RATE_LIMIT" in s:
            return "batas gratis per menit tercapai"
        if "ConnectionError" in repr(e) or "Max retries" in s or "timed out" in s.lower():
            return "tidak ada internet"
        return s[:80]


# ---------------------------------------------------------------- penangkap suara
class Segmenter:
    """Memotong aliran audio 16 kHz mono menjadi kalimat berdasarkan jeda hening."""
    FRAME = 320  # 20 ms

    def __init__(self, on_segment, sens=3):
        self.on_segment = on_segment
        self.set_sens(sens)
        self.buf = []
        self.in_speech = False
        self.silence = 0
        self.voiced = 0
        self.floor = 0.003
        self.pre = []
        self.start_time = None
        self.level = 0.0

    def set_sens(self, s):
        s = max(1, min(5, int(s)))
        self.mult = {1: 5.0, 2: 3.8, 3: 3.0, 4: 2.3, 5: 1.8}[s]
        self.min_abs = {1: 0.02, 2: 0.012, 3: 0.008, 4: 0.005, 5: 0.003}[s]

    def feed(self, x):
        import numpy as np
        for i in range(0, len(x) - self.FRAME + 1, self.FRAME):
            f = x[i:i + self.FRAME]
            rms = float(np.sqrt(np.mean(f * f)) + 1e-9)
            self.level = 0.8 * self.level + 0.2 * rms
            thr = max(self.min_abs, self.floor * self.mult)
            speech = rms > thr
            if not self.in_speech:
                self.floor = 0.995 * self.floor + 0.005 * rms if rms < self.floor * 4 else self.floor * 1.0005
                self.floor = min(max(self.floor, 0.0005), 0.05)
                self.pre.append(f); self.pre = self.pre[-15:]
                if speech:
                    self.in_speech = True
                    self.buf = list(self.pre); self.pre = []
                    self.silence = 0; self.voiced = 1
                    self.start_time = time.time()
            else:
                self.buf.append(f)
                if speech:
                    self.voiced += 1; self.silence = 0
                else:
                    self.silence += 1
                n = len(self.buf)
                # hemat kuota: potong di jeda 0,6 dtk hanya kalau sudah >=4 dtk; jeda 1,2 dtk selalu potong
                if (self.silence >= 30 and n >= 200) or (self.silence >= 60 and n >= 50) or n >= 600:
                    self._emit()

    def feed_silence(self, seconds):
        import numpy as np
        if self.in_speech:
            self.feed(np.zeros(int(SR * seconds), dtype="float32"))
        else:
            self.level *= 0.5

    def _emit(self):
        import numpy as np
        seg = np.concatenate(self.buf) if self.buf else None
        voiced = self.voiced
        self.buf = []; self.in_speech = False; self.silence = 0; self.voiced = 0
        if seg is not None and voiced >= 15:  # minimal 0,3 detik suara
            self.on_segment(seg, self.start_time or time.time())


def list_loopback():
    import pyaudiowpatch as pa
    p = pa.PyAudio()
    out = []
    try:
        for d in p.get_loopback_device_info_generator():
            out.append(d["name"])
    finally:
        p.terminate()
    return out


class Capture(threading.Thread):
    def __init__(self, device, seg):
        super().__init__(daemon=True)
        self.device, self.seg = device, seg
        self.stop_ev = threading.Event()
        self.error = None
        self.dev_name = ""

    def run(self):
        import numpy as np
        import pyaudiowpatch as pa
        p = pa.PyAudio()
        stream = None
        try:
            dev = None
            if self.device and self.device != "default":
                for d in p.get_loopback_device_info_generator():
                    if d["name"] == self.device:
                        dev = d
            if dev is None:
                dev = p.get_default_wasapi_loopback()
            self.dev_name = dev["name"]
            ch = max(1, int(dev["maxInputChannels"]))
            rate = int(dev["defaultSampleRate"])
            block = int(rate * 0.05)
            stream = p.open(format=pa.paInt16, channels=ch, rate=rate, input=True,
                            input_device_index=dev["index"], frames_per_buffer=block)
            idle = 0.0
            while not self.stop_ev.is_set():
                avail = stream.get_read_available()
                if avail >= block:
                    raw = stream.read(block, exception_on_overflow=False)
                    a = np.frombuffer(raw, dtype="<i2").astype("float32") / 32768.0
                    a = a.reshape(-1, ch).mean(axis=1)
                    if rate == 48000:
                        a = a[: len(a) // 3 * 3].reshape(-1, 3).mean(axis=1)
                    elif rate != SR:
                        n = int(len(a) * SR / rate)
                        a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype("float32")
                    self.seg.feed(a.astype("float32"))
                    idle = 0.0
                else:
                    time.sleep(0.02); idle += 0.02
                    if idle >= 0.1:  # loopback berhenti mengirim data saat hening
                        self.seg.feed_silence(idle); idle = 0.0
        except Exception as e:
            self.error = e
            log("capture", repr(e), traceback.format_exc())
        finally:
            try:
                if stream:
                    stream.stop_stream(); stream.close()
            except Exception:
                pass
            p.terminate()


# ---------------------------------------------------------------- tampilan
def run_gui():
    import tkinter as tk
    from tkinter import ttk, messagebox
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    cfg = load_cfg()
    out_q = queue.Queue()
    seg_q = queue.Queue()
    status_var = None

    root = tk.Tk()
    root.title("%s %s" % (APP, VERSION))
    root.resizable(False, False)
    try:
        root.iconbitmap(os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(__file__)), "ikon.ico"))
    except Exception:
        pass
    status_var = tk.StringVar(value="Siap. Tekan Mulai saat meeting berjalan.")

    def set_status(s):
        root.after(0, lambda: status_var.set(s))

    proc = Processor(cfg, out_q, set_status)
    state = {"cap": None, "seg": None, "worker": None, "running": False, "notes": None}

    # ---------- jendela subtitle melayang
    ov = tk.Toplevel(root)
    ov.overrideredirect(True)
    ov.attributes("-topmost", True)
    BG = "#111111"
    ov.configure(bg=BG)
    frm = tk.Frame(ov, bg=BG, padx=16, pady=10)
    frm.pack(fill="both", expand=True)
    head = tk.Frame(frm, bg=BG); head.pack(fill="x")
    l_info = tk.Label(head, text="Subtitle Rapat · menunggu suara", fg="#9a9a9a", bg=BG, font=("Segoe UI", 9))
    l_info.pack(side="left")
    l_tag = tk.Label(head, text="", fg="#412402", bg=BG, font=("Segoe UI", 9, "bold"), padx=6)
    l_tag.pack(side="right")
    l_ja = tk.Label(frm, text="", fg="#ffffff", bg=BG, justify="left", anchor="w")
    l_ro = tk.Label(frm, text="", fg="#9FE1CB", bg=BG, justify="left", anchor="w")
    l_id = tk.Label(frm, text="Subtitle akan muncul di sini.", fg="#FAC775", bg=BG, justify="left", anchor="w")
    for w in (l_ja, l_ro, l_id):
        w.pack(fill="x", anchor="w")

    def apply_style():
        f = int(cfg["font"]); W = int(cfg["width"])
        l_ja.config(font=("Yu Gothic UI", max(10, f - 2)), wraplength=W - 40)
        l_ro.config(font=("Segoe UI", max(9, f - 6)), wraplength=W - 40)
        l_id.config(font=("Segoe UI Semibold", f), wraplength=W - 40)
        ov.attributes("-alpha", float(cfg["opacity"]))
        sw, sh = ov.winfo_screenwidth(), ov.winfo_screenheight()
        x = cfg["x"] if cfg["x"] is not None else (sw - W) // 2
        y = cfg["y"] if cfg["y"] is not None else sh - 260
        ov.geometry("%dx%d+%d+%d" % (W, 10, x, y))
        ov.update_idletasks()
        ov.geometry("%dx%d+%d+%d" % (W, frm.winfo_reqheight(), x, y))

    last = {"r": None}

    def show_result(r):
        last["r"] = r
        jp = r["lang"] == "ja"
        if r["lang"] == "id" and not cfg["show_id_lines"]:
            return
        tagc = {"ja": ("JP", "#FAC775", "#412402"), "id": ("ID", "#9FE1CB", "#04342C"), "en": ("EN", "#B5D4F4", "#042C53")}[r["lang"]]
        l_tag.config(text=tagc[0], bg=tagc[1], fg=tagc[2])
        eng_lbl = r.get("engine", "")
        if eng_lbl == "offline" and r.get("tr_online"):
            eng_lbl = "suara offline · terjemah online"
        l_info.config(text="%s · %s" % (time.strftime("%H:%M:%S", time.localtime(r["time"])), eng_lbl))
        show_src = jp or r["lang"] == "en"
        l_ja.config(text=r["src"] if show_src and cfg["show_ja"] else "")
        l_ro.config(text=r["romaji"] if jp and cfg["show_romaji"] else "")
        l_id.config(text=r["id"])
        for w in (l_ja, l_ro):
            if w.cget("text"):
                w.pack(fill="x", anchor="w", before=l_id)
            else:
                w.pack_forget()
        apply_style()

    drag = {}

    def d_start(e):
        drag["x"], drag["y"] = e.x_root - ov.winfo_x(), e.y_root - ov.winfo_y()

    def d_move(e):
        x, y = e.x_root - drag["x"], e.y_root - drag["y"]
        ov.geometry("+%d+%d" % (x, y)); cfg["x"], cfg["y"] = x, y

    def d_end(e):
        save_cfg(cfg)

    for w in (ov, frm, head, l_info, l_ja, l_ro, l_id):
        w.bind("<ButtonPress-1>", d_start); w.bind("<B1-Motion>", d_move); w.bind("<ButtonRelease-1>", d_end)
    menu = tk.Menu(ov, tearoff=0)
    menu.add_command(label="Mulai / Jeda", command=lambda: toggle())
    menu.add_command(label="Buka jendela pengaturan", command=lambda: (root.deiconify(), root.lift()))
    menu.add_command(label="Kembalikan posisi ke bawah tengah", command=lambda: (cfg.update(x=None, y=None), apply_style(), save_cfg(cfg)))
    for w in (ov, frm, l_ja, l_ro, l_id, l_info):
        w.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))

    # ---------- jendela pengaturan
    pad = {"padx": 12, "pady": 4}
    top = ttk.Frame(root, padding=12); top.pack(fill="both")
    ttk.Label(top, text="Subtitle Rapat", font=("Segoe UI Semibold", 14)).grid(row=0, column=0, sticky="w")
    l_mode = ttk.Label(top, text="", foreground="#0F6E56"); l_mode.grid(row=0, column=1, sticky="e")

    lf1 = ttk.LabelFrame(root, text="Kunci AI online (gratis)", padding=8); lf1.pack(fill="x", **pad)
    KEYS = {
        "deepgram": {"cfg": "deepgram_key", "label": "Deepgram (suara, utama)", "url": "https://console.deepgram.com/signup",
                     "re": re.compile(r"\b[0-9a-f]{40}\b"), "cls": DeepgramEngine},
        "groq": {"cfg": "api_key", "label": "Groq (terjemah + suara)", "url": "https://console.groq.com/keys",
                 "re": re.compile(r"gsk_[A-Za-z0-9]{40,}"), "cls": OnlineEngine},
        "gemini": {"cfg": "gemini_key", "label": "Gemini (cadangan)", "url": "https://aistudio.google.com/apikey",
                   "re": re.compile(r"AIza[0-9A-Za-z_\-]{35}"), "cls": GeminiEngine},
    }
    watch = {"name": None, "until": 0, "seen": ""}
    help_lbl = ttk.Label(lf1, text="", foreground="#185FA5", wraplength=420)

    def check_key(name, quiet=False):
        k = KEYS[name]
        def t():
            try:
                k["cls"](cfg[k["cfg"]]).check()
                root.after(0, lambda: k["ok"].config(text="✔ siap", foreground="#0F6E56"))
                set_status("Kunci %s valid." % k["label"])
            except Exception as e:
                msg = Processor._short(e)
                root.after(0, lambda: k["ok"].config(text="✖ " + msg[:22], foreground="#A32D2D"))
                set_status("Kunci %s gagal dicek: %s" % (k["label"], msg))
        if cfg[k["cfg"]]:
            k["ok"].config(text="mengecek...", foreground="#555"); threading.Thread(target=t, daemon=True).start()
        else:
            k["ok"].config(text="belum diisi", foreground="#888")

    def save_key(name):
        k = KEYS[name]
        cfg[k["cfg"]] = k["var"].get().strip(); save_cfg(cfg); proc.engines.pop(name, None)
        check_key(name)

    def start_watch(name):
        k = KEYS[name]
        try:
            watch["seen"] = root.clipboard_get()
        except Exception:
            watch["seen"] = ""
        watch["name"], watch["until"] = name, time.time() + 600
        webbrowser.open(k["url"])
        if name == "deepgram":
            txt = ("Browser terbuka: daftar/login (bisa pakai akun Google) → menu 'API Keys' → 'Create a New API Key' → "
                   "beri nama bebas → Create → klik 'Copy'. Kunci akan terisi sendiri di sini.")
        elif name == "groq":
            txt = ("Browser terbuka: login (bisa pakai akun Google) → klik 'Create API Key' → beri nama bebas → "
                   "Submit → klik 'Copy'. Kunci akan terisi sendiri di sini.")
        else:
            txt = ("Browser terbuka: login akun Google → setujui syarat → klik 'Create API key' → "
                   "klik 'Copy'. Kunci akan terisi sendiri di sini.")
        help_lbl.config(text="⏳ " + txt)
        help_lbl.grid(row=8, column=0, columnspan=4, sticky="w", pady=(6, 0))

    def poll_clip():
        n = watch["name"]
        if n and time.time() < watch["until"]:
            try:
                c = root.clipboard_get()
            except Exception:
                c = ""
            if c and c != watch["seen"]:
                watch["seen"] = c
                m = KEYS[n]["re"].search(c.strip())
                if m:
                    KEYS[n]["var"].set(m.group(0)); save_key(n)
                    watch["name"] = None
                    help_lbl.config(text="✔ Kunci %s tersalin dan tersimpan otomatis." % KEYS[n]["label"])
        elif n:
            watch["name"] = None; help_lbl.grid_remove()
        root.after(700, poll_clip)

    show_k = tk.BooleanVar(value=False)
    for row, name in enumerate(("deepgram", "groq", "gemini")):
        k = KEYS[name]
        ttk.Label(lf1, text=k["label"]).grid(row=row * 2, column=0, columnspan=2, sticky="w")
        k["ok"] = ttk.Label(lf1, text="", width=16); k["ok"].grid(row=row * 2, column=2, columnspan=2, sticky="e")
        k["var"] = tk.StringVar(value=cfg[k["cfg"]])
        k["entry"] = ttk.Entry(lf1, textvariable=k["var"], show="•", width=30)
        k["entry"].grid(row=row * 2 + 1, column=0, sticky="we", pady=(0, 4))
        ttk.Button(lf1, text="Ambil kunci otomatis", command=lambda n=name: start_watch(n)).grid(row=row * 2 + 1, column=1, sticky="w", padx=4, pady=(0, 4))
        ttk.Button(lf1, text="Simpan", width=7, command=lambda n=name: save_key(n)).grid(row=row * 2 + 1, column=2, columnspan=2, sticky="w", pady=(0, 4))
    ttk.Checkbutton(lf1, text="Lihat kunci", variable=show_k,
                    command=lambda: [KEYS[n]["entry"].config(show="" if show_k.get() else "•") for n in KEYS]).grid(row=7, column=0, sticky="w")
    for n in KEYS:
        check_key(n, True)
    root.after(700, poll_clip)

    def first_run():
        if not cfg.get("first_run_done") and not cfg["api_key"] and not cfg["deepgram_key"]:
            cfg["first_run_done"] = True; save_cfg(cfg)
            if messagebox.askyesno(APP, "Selamat datang di Subtitle Rapat!\n\nSupaya online jalan, perlu kunci gratis (sekali saja, ±2 menit "
                                         "per layanan):\n1. Deepgram untuk mengenali suara\n2. Groq untuk menerjemahkan\n\n"
                                         "Buka halaman Deepgram sekarang? Setelah login dan klik 'Copy', kuncinya akan terisi sendiri. "
                                         "Setelah itu klik 'Ambil kunci otomatis' di baris Groq."):
                start_watch("deepgram")
    root.after(800, first_run)

    lf2 = ttk.LabelFrame(root, text="Mode", padding=8); lf2.pack(fill="x", **pad)
    mode_var = tk.StringVar(value=cfg["mode"])
    MODES = [("auto", "Otomatis (online, cadangan Gemini/offline)"),
             ("hemat", "Hemat — suara offline, terjemah online (meeting panjang)"),
             ("online", "Online saja"), ("offline", "Offline saja (tanpa internet)")]
    for i, (v, t) in enumerate(MODES):
        ttk.Radiobutton(lf2, text=t, value=v, variable=mode_var, command=lambda: (cfg.update(mode=mode_var.get()), save_cfg(cfg), refresh())).grid(row=i, column=0, sticky="w")
    off_lbl = ttk.Label(lf2, text=""); off_lbl.grid(row=5, column=0, sticky="w", pady=(6, 0))
    b_dl = ttk.Button(lf2, text="Unduh model offline (±1,1 GB)"); b_dl.grid(row=6, column=0, sticky="w")

    def do_download():
        b_dl.state(["disabled"])
        def t():
            try:
                download_offline(set_status)
            except Exception as e:
                log("download", repr(e), traceback.format_exc())
                set_status("Unduh gagal: " + str(e)[:90])
            root.after(0, lambda: (b_dl.state(["!disabled"]), refresh()))
        threading.Thread(target=t, daemon=True).start()
    b_dl.config(command=do_download)

    lf3 = ttk.LabelFrame(root, text="Tampilan subtitle", padding=8); lf3.pack(fill="x", **pad)
    v_ja = tk.BooleanVar(value=cfg["show_ja"]); v_ro = tk.BooleanVar(value=cfg["show_romaji"]); v_idl = tk.BooleanVar(value=cfg["show_id_lines"])
    def upd_checks():
        cfg.update(show_ja=v_ja.get(), show_romaji=v_ro.get(), show_id_lines=v_idl.get()); save_cfg(cfg)
        if last["r"]:
            show_result(last["r"])
    ttk.Checkbutton(lf3, text="Teks Jepang asli", variable=v_ja, command=upd_checks).grid(row=0, column=0, sticky="w")
    ttk.Checkbutton(lf3, text="Romaji (cara baca)", variable=v_ro, command=upd_checks).grid(row=0, column=1, sticky="w")
    ttk.Checkbutton(lf3, text="Tampilkan kalimat bahasa Indonesia", variable=v_idl, command=upd_checks).grid(row=1, column=0, columnspan=2, sticky="w")

    def slider(row, label, key, lo, hi, res, fmt):
        ttk.Label(lf3, text=label).grid(row=row, column=0, sticky="w", pady=2)
        val = tk.DoubleVar(value=cfg[key]); lab = ttk.Label(lf3, width=5)
        def ch(_=None):
            v = round(val.get() / res) * res
            cfg[key] = int(v) if res >= 1 else round(v, 2); lab.config(text=fmt(cfg[key])); apply_style()
        s = ttk.Scale(lf3, from_=lo, to=hi, variable=val, command=ch, length=200)
        s.grid(row=row, column=1, sticky="we"); lab.grid(row=row, column=2); s.bind("<ButtonRelease-1>", lambda e: save_cfg(cfg))
        lab.config(text=fmt(cfg[key]))
    slider(2, "Ukuran huruf", "font", 12, 36, 1, str)
    slider(3, "Lebar subtitle", "width", 500, 1600, 10, str)
    slider(4, "Transparansi", "opacity", 0.4, 1.0, 0.05, lambda v: "%d%%" % round(v * 100))

    lf4 = ttk.LabelFrame(root, text="Suara", padding=8); lf4.pack(fill="x", **pad)
    ttk.Label(lf4, text="Sumber suara").grid(row=0, column=0, sticky="w")
    dev_var = tk.StringVar(value=cfg["device"])
    try:
        devs = ["default"] + list_loopback()
    except Exception as e:
        devs = ["default"]; log("list dev", e)
    cb = ttk.Combobox(lf4, textvariable=dev_var, values=devs, width=36, state="readonly"); cb.grid(row=0, column=1, sticky="we")
    cb.bind("<<ComboboxSelected>>", lambda e: (cfg.update(device=dev_var.get()), save_cfg(cfg)))
    ttk.Label(lf4, text="Kepekaan").grid(row=1, column=0, sticky="w")
    sens = tk.IntVar(value=cfg["sensitivity"])
    def ch_sens(_=None):
        cfg["sensitivity"] = int(round(sens.get())); save_cfg(cfg)
        if state["seg"]:
            state["seg"].set_sens(cfg["sensitivity"])
    ttk.Scale(lf4, from_=1, to=5, variable=sens, command=ch_sens, length=200).grid(row=1, column=1, sticky="w")
    meter = tk.Canvas(lf4, width=260, height=8, bg="#e6e6e6", highlightthickness=0); meter.grid(row=2, column=1, sticky="w", pady=4)
    bar = meter.create_rectangle(0, 0, 0, 8, fill="#1D9E75", width=0)
    ttk.Label(lf4, text="Level suara").grid(row=2, column=0, sticky="w")

    bot = ttk.Frame(root, padding=(12, 6, 12, 4)); bot.pack(fill="x")
    b_start = ttk.Button(bot, text="▶  Mulai", width=14); b_start.pack(side="left")
    ttk.Button(bot, text="Buka folder notulen", command=lambda: (os.makedirs(NOTES_DIR, exist_ok=True), os.startfile(NOTES_DIR))).pack(side="left", padx=8)
    ttk.Button(bot, text="Log", width=5, command=lambda: os.startfile(LOG_PATH) if os.path.exists(LOG_PATH) else None).pack(side="left")
    ttk.Label(root, textvariable=status_var, foreground="#555", padding=(12, 0, 12, 10), wraplength=430).pack(fill="x")

    def refresh():
        m = cfg["mode"]
        ready = offline_ready()
        off_lbl.config(text="Model offline: " + ("sudah terpasang" if ready else "belum diunduh"))
        if ready:
            b_dl.grid_remove()
        else:
            b_dl.grid()
        txt = {"auto": "Otomatis", "online": "Online", "offline": "Offline", "hemat": "Hemat"}.get(m, m)
        l_mode.config(text=txt)

    # ---------- alur kerja
    def on_segment(samples, t0):
        if seg_q.qsize() > 4:  # tertinggal jauh: buang yang terlama
            try:
                seg_q.get_nowait()
            except queue.Empty:
                pass
        seg_q.put((samples, t0))

    def worker():
        while state["running"] or not seg_q.empty():
            try:
                s, t0 = seg_q.get(timeout=0.3)
            except queue.Empty:
                continue
            try:
                proc.process(s, t0)
            except Exception as e:
                log("process", repr(e), traceback.format_exc())

    def toggle():
        if state["running"]:
            state["running"] = False
            if state["cap"]:
                state["cap"].stop_ev.set()
            b_start.config(text="▶  Mulai"); set_status("Dijeda.")
            l_info.config(text="Subtitle Rapat · dijeda")
            return
        if cfg["mode"] in ("offline", "hemat") and not offline_ready():
            messagebox.showinfo(APP, "Mode ini butuh model offline. Klik 'Unduh model offline' dulu (sekali saja), atau pilih mode Otomatis/Online.")
            return
        has_key = bool(cfg["api_key"] or cfg["gemini_key"] or cfg["deepgram_key"])
        if cfg["mode"] in ("online",) and not has_key:
            messagebox.showinfo(APP, "Isi kunci Groq atau Gemini dulu untuk mode online (klik 'Ambil kunci otomatis').")
            return
        if cfg["mode"] == "auto" and not has_key and not offline_ready():
            messagebox.showinfo(APP, "Isi kunci Groq/Gemini (online) atau unduh model offline dulu.")
            return
        seg = Segmenter(on_segment, cfg["sensitivity"])
        cap = Capture(cfg["device"], seg)
        state.update(seg=seg, cap=cap, running=True)
        if cfg.get("save_notes", True):
            os.makedirs(NOTES_DIR, exist_ok=True)
            state["notes"] = os.path.join(NOTES_DIR, "Notulen %s.txt" % time.strftime("%Y-%m-%d %H%M"))
        cap.start()
        state["worker"] = threading.Thread(target=worker, daemon=True); state["worker"].start()
        b_start.config(text="❚❚  Jeda")
        l_info.config(text="Subtitle Rapat · mendengarkan")
        set_status("Mendengarkan suara dari speaker...")
        root.after(1500, check_cap)

    def check_cap():
        c = state["cap"]
        if c and state["running"]:
            if c.error:
                state["running"] = False; b_start.config(text="▶  Mulai")
                set_status("Gagal menangkap suara: %s" % str(c.error)[:90])
            elif c.dev_name:
                set_status("Mendengarkan: " + c.dev_name)

    b_start.config(command=toggle)

    def write_note(r):
        if not state["notes"]:
            return
        try:
            new = not os.path.exists(state["notes"])
            with open(state["notes"], "a", encoding="utf-8-sig" if new else "utf-8") as f:
                ts = time.strftime("%H:%M:%S", time.localtime(r["time"]))
                if r["lang"] == "id":
                    f.write("[%s] [ID] %s\n" % (ts, r["src"]))
                else:
                    f.write("[%s] [%s] %s\n" % (ts, r["lang"].upper(), r["src"]))
                    if r["romaji"]:
                        f.write("           %s\n" % r["romaji"])
                    f.write("        -> %s\n" % r["id"])
        except Exception as e:
            log("note", e)

    def poll():
        try:
            while True:
                r = out_q.get_nowait()
                show_result(r); write_note(r)
        except queue.Empty:
            pass
        s = state["seg"]
        lv = min(1.0, (s.level if (s and state["running"]) else 0) * 12)
        meter.coords(bar, 0, 0, int(260 * lv), 8)
        root.after(80, poll)

    def on_close():
        state["running"] = False
        if state["cap"]:
            state["cap"].stop_ev.set()
        save_cfg(cfg)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    refresh(); apply_style(); poll()
    root.mainloop()


# ---------------------------------------------------------------- uji mandiri (dipakai saat build)
def selftest(paths, out_json):
    import numpy as np
    res = {"ok": False, "steps": []}
    try:
        download_offline(lambda s: res["steps"].append(s))
        eng = OfflineEngine()
        p = Processor({"mode": "offline"}, queue.Queue(), lambda s: res["steps"].append(s))
        p.offline = eng
        res["items"] = []
        for path in paths:
            with wave.open(path) as w:
                a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype("float32") / 32768.0
                if w.getnchannels() > 1:
                    a = a.reshape(-1, w.getnchannels()).mean(axis=1)
                assert w.getframerate() == SR
            segs = []
            sg = Segmenter(lambda s, t: segs.append(s), 3)
            sg.feed(a); sg.feed_silence(1.5)
            t = time.time()
            for s in segs:
                p.process(s, t)
            items = []
            while not p.out_q.empty():
                items.append(p.out_q.get())
            res["items"].append({"file": os.path.basename(path), "segments": len(segs),
                                 "results": [{k: v for k, v in r.items() if k != "time"} for r in items],
                                 "sec": round(time.time() - t, 1)})
        res["romaji_test"] = romaji("来週の生産計画を確認しましょう。")
        res["decide"] = [decide_lang("malay", "Untuk line 510 sudah siap"), decide_lang("chinese", "安全第一でお願いします")]
        res["ok"] = True
    except Exception as e:
        res["error"] = traceback.format_exc()
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--selftest":
        selftest(sys.argv[3:], sys.argv[2])
    else:
        try:
            run_gui()
        except Exception:
            log("FATAL", traceback.format_exc())
            raise
