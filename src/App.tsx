import { useEffect, useMemo, useRef, useState } from 'react';

type Page = 'studio' | 'voices' | 'packs' | 'library';

interface Voice {
  id: string;
  name: string;
  duration: number | null;
  dataUrl: string | null;      // dev/browser fallback only
  samplePath?: string | null;  // real app-data file (engine-saved)
  createdAt: number;
}

interface LibraryItem {
  id: string;
  title: string;
  voiceName: string;
  packName: string;
  createdAt: number;
  estimatedSeconds: number;
  audioUrl: string | null;
}

interface Pack {
  id: string;
  name: string;
  tagline: string;
  size: string;
  badge?: string;
  warning?: string;
}

const PACKS: Pack[] = [
  { id: 'english-light', name: 'English Light', tagline: 'Fast on GPU, gentle on CPU PCs', size: '1.94 GB', badge: 'Recommended' },
  { id: 'english-pro', name: 'English Pro', tagline: 'Best English quality · emotion tags like [laugh]', size: '~3.0 GB' },
  { id: 'multilingual', name: 'Multilingual', tagline: '23 languages in one pack, Hindi included', size: '~3.2 GB' },
  { id: 'hindi-special', name: 'Hindi Special', tagline: 'Dedicated Hindi model for stronger delivery', size: '~3.2 GB' },
  { id: 'bangla-beta', name: 'Bangla Beta', tagline: 'Experimental Bangla model', size: '~3.2 GB', badge: 'Beta', warning: 'Experimental: Bangla pronunciation and voice match may be poor. Test a short line first.' },
];

const PRESETS = [
  { name: 'Natural', emotion: 50, stability: 50, creativity: 30 },
  { name: 'Documentary', emotion: 42, stability: 68, creativity: 24 },
  { name: 'Dramatic', emotion: 78, stability: 38, creativity: 46 },
  { name: 'Calm', emotion: 28, stability: 76, creativity: 18 },
];

const WAVE = [10, 18, 26, 15, 32, 22, 38, 28, 16, 34, 24, 12, 30, 40, 26, 14, 33, 21, 37, 17, 28, 11, 24, 35, 19, 29, 13, 22];
// The Tauri shell injects the sidecar's free port before the UI loads;
// in a plain browser/dev we fall back to the dev engine port.
let ENGINE: string =
  (window as unknown as { __VOICEFORGE_ENGINE__?: string }).__VOICEFORGE_ENGINE__ ??
  'http://127.0.0.1:8765';

async function resolveEngineUrl(): Promise<void> {
  // Installed app: ask the Tauri shell which free port the sidecar got.
  const tauri = (window as unknown as {
    __TAURI__?: { core?: { invoke?: (cmd: string) => Promise<string> } };
  }).__TAURI__;
  try {
    const url = await tauri?.core?.invoke?.('engine_url');
    if (url) ENGINE = url;
  } catch { /* browser/dev: keep the default dev port */ }
}
const STORE_KEY = 'voiceforge-local-v1';
const MAX_WORDS = 2000;
const CREATOR_NAME = 'Saiful Noble';
const CREATOR_URL = 'https://www.facebook.com/saifulnoble';

function countWords(text: string): number {
  const trimmed = text.trim();
  return trimmed ? trimmed.split(/\s+/).length : 0;
}

interface Persisted {
  voices: Voice[];
  activeVoiceId: string | null;
  installedPacks: string[];
  activePackId: string;
  library: LibraryItem[];
  script: string;
  preset: string;
  settings: { emotion: number; stability: number; creativity: number };
}

const DEFAULTS: Persisted = {
  voices: [],
  activeVoiceId: null,
  installedPacks: [],
  activePackId: 'english-light',
  library: [],
  script: 'Welcome to VoiceForge. Paste your full documentary script here, and listen as your own voice brings every line to life.',
  preset: 'Natural',
  settings: { emotion: 50, stability: 50, creativity: 30 },
};

function loadState(): Persisted {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    if (raw) return { ...DEFAULTS, ...JSON.parse(raw) };
  } catch { /* corrupted storage falls back to defaults */ }
  return DEFAULTS;
}

function chunkCount(text: string): number {
  const sentences = text.split(/[.!?…।॥。！？]+/).map((s) => s.trim()).filter(Boolean);
  let chunks = 0;
  let current = 0;
  for (const s of sentences) {
    if (current === 0) { chunks += 1; current = s.length; }
    else if (current + 1 + s.length <= 220) current += 1 + s.length;
    else { chunks += 1; current = s.length; }
    while (current > 250) { chunks += 1; current -= 250; }
  }
  return Math.max(chunks, text.trim() ? 1 : 0);
}

function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = reject;
    reader.readAsDataURL(blob);
  });
}

function audioDuration(src: string): Promise<number | null> {
  return new Promise((resolve) => {
    const audio = new Audio();
    audio.preload = 'metadata';
    audio.onloadedmetadata = () => resolve(Number.isFinite(audio.duration) ? audio.duration : null);
    audio.onerror = () => resolve(null);
    audio.src = src;
  });
}

export default function App() {
  const [page, setPage] = useState<Page>('studio');
  const [state, setState] = useState<Persisted>(loadState);
  const [engineOnline, setEngineOnline] = useState<boolean | null>(null);
  const [deviceLabel, setDeviceLabel] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [genProgress, setGenProgress] = useState(0);
  const [genStatus, setGenStatus] = useState('Everything stays on this PC');
  const [downloads, setDownloads] = useState<Record<string, number>>({});
  const [lastItem, setLastItem] = useState<LibraryItem | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  // Add-voice form
  const [voiceName, setVoiceName] = useState('');
  const [consent, setConsent] = useState(false);
  const [pendingSample, setPendingSample] = useState<{ dataUrl: string; duration: number | null; label: string } | null>(null);
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const recordTimer = useRef<number | null>(null);

  useEffect(() => {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(state)); }
    catch { setNotice('Local storage is full — a large voice sample could not be saved in this prototype.'); }
  }, [state]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      await resolveEngineUrl();
      try {
        const health = await fetch(`${ENGINE}/health`);
        if (!health.ok) throw new Error('engine unhealthy');
        const healthData = await health.json().catch(() => null);
        if (cancelled) return;
        setEngineOnline(true);
        // Show exactly what generation will run on, so the user can see
        // whether their GPU is being used (GPU by default, CPU fallback).
        const dev = healthData?.device;
        if (dev?.device === 'cuda' && dev.gpu_name) {
          setDeviceLabel(`GPU · ${dev.gpu_name}${dev.vram_gb ? ` · ${dev.vram_gb} GB` : ''}`);
        } else if (dev) {
          setDeviceLabel('CPU mode');
        }
        // Installed state is verified by the engine on disk, not trusted
        // from localStorage (a simulated install must not survive here).
        const packsRes = await fetch(`${ENGINE}/packs`);
        if (packsRes.ok && !cancelled) {
          const data = await packsRes.json();
          const installed = (data.packs ?? [])
            .filter((p: { installed?: boolean }) => p.installed)
            .map((p: { id: string }) => p.id);
          setState((s) => ({ ...s, installedPacks: installed }));
          // Resume progress display for a download already running.
          for (const p of data.packs ?? []) {
            if (p.download?.state === 'downloading') {
              setDownloads((d) => ({ ...d, [p.id]: p.download.percent ?? 0 }));
              void pollPackDownload(p.id);
            }
          }
        }
        const voicesRes = await fetch(`${ENGINE}/voices`);
        if (voicesRes.ok && !cancelled) {
          const data = await voicesRes.json();
          const engineVoices: Voice[] = (data.voices ?? []).map(
            (v: { id: string; name: string; sample_path: string;
                  duration_seconds: number | null; created_at: number }) => ({
              id: v.id, name: v.name, duration: v.duration_seconds,
              dataUrl: null, samplePath: v.sample_path,
              createdAt: v.created_at * 1000,
            }));
          if (engineVoices.length) {
            setState((s) => {
              const known = new Set(engineVoices.map((v) => v.id));
              const localOnly = s.voices.filter((v) => !known.has(v.id) && !v.samplePath);
              return { ...s, voices: [...engineVoices, ...localOnly],
                       activeVoiceId: s.activeVoiceId ?? engineVoices[0].id };
            });
          }
        }
      } catch {
        if (!cancelled) setEngineOnline(false);
      }
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const activeVoice = state.voices.find((v) => v.id === state.activeVoiceId) ?? state.voices[0] ?? null;
  const activePack = PACKS.find((p) => p.id === state.activePackId) ?? PACKS[0];
  const scriptStats = useMemo(() => ({
    words: countWords(state.script),
    chars: state.script.length,
    chunks: chunkCount(state.script),
    seconds: Math.max(0, Math.round(state.script.trim().length / 13)),
  }), [state.script]);

  function patch(part: Partial<Persisted>) {
    setState((s) => ({ ...s, ...part }));
  }

  function playVoiceSample(voice: Voice) {
    if (voice.samplePath) { playDataUrl(`${ENGINE}/voices/${voice.id}/sample`); return; }
    playDataUrl(voice.dataUrl);
  }

  function playDataUrl(dataUrl: string | null) {
    if (!dataUrl) { setNotice('No playable sample stored for this voice in the prototype.'); return; }
    if (playing && audioRef.current) { audioRef.current.pause(); setPlaying(false); return; }
    const audio = new Audio(dataUrl);
    audioRef.current = audio;
    audio.onended = () => setPlaying(false);
    audio.play().then(() => setPlaying(true)).catch(() => setNotice('Could not play this audio sample.'));
  }

  async function onUpload(file: File | undefined) {
    if (!file) return;
    if (file.size > 8 * 1024 * 1024) {
      setNotice('That file is large for prototype browser storage. A 10–30 second sample is plenty.');
      return;
    }
    const dataUrl = await blobToDataUrl(file);
    const duration = await audioDuration(dataUrl);
    setPendingSample({ dataUrl, duration, label: file.name });
    if (!voiceName) setVoiceName(file.name.replace(/\.[^.]+$/, ''));
  }

  async function toggleRecording() {
    if (recording) { recorderRef.current?.stop(); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      const parts: Blob[] = [];
      const started = Date.now();
      recorder.ondataavailable = (e) => parts.push(e.data);
      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        if (recordTimer.current) window.clearInterval(recordTimer.current);
        setRecording(false);
        const elapsed = (Date.now() - started) / 1000;
        const dataUrl = await blobToDataUrl(new Blob(parts, { type: recorder.mimeType || 'audio/webm' }));
        const duration = (await audioDuration(dataUrl)) ?? elapsed;
        setPendingSample({ dataUrl, duration, label: 'Recorded sample' });
      };
      recorderRef.current = recorder;
      recorder.start();
      setRecording(true);
      setRecordSeconds(0);
      recordTimer.current = window.setInterval(() => setRecordSeconds((s) => s + 1), 1000);
    } catch {
      setNotice('Microphone is unavailable or permission was denied. You can upload a sample instead.');
    }
  }

  async function saveVoice() {
    if (!pendingSample || !consent || !voiceName.trim()) return;
    if (pendingSample.duration !== null && pendingSample.duration < 3) {
      setNotice('That sample is too short. Record 10–30 seconds of clean speech.');
      return;
    }
    const name = voiceName.trim();
    // Real path: engine saves the sample as a file in the app-data
    // voices folder; the profile keeps that path for generation.
    if (engineOnline) {
      try {
        const filename = pendingSample.label.includes('.')
          ? pendingSample.label : 'recorded-sample.webm';
        const res = await fetch(`${ENGINE}/voices/sample`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name, filename,
            duration_seconds: pendingSample.duration,
            consent_confirmed: true,
            audio_base64: pendingSample.dataUrl,
          }),
        });
        const data = await res.json();
        if (!res.ok) {
          setNotice(data?.error?.message ?? 'The engine could not save this sample.');
          return;
        }
        const voice: Voice = {
          id: data.voice.id, name: data.voice.name,
          duration: data.voice.duration_seconds, dataUrl: null,
          samplePath: data.voice.sample_path, createdAt: Date.now(),
        };
        patch({ voices: [...state.voices, voice], activeVoiceId: voice.id });
        setPendingSample(null); setVoiceName(''); setConsent(false);
        setNotice(`“${voice.name}” is ready. Sample saved on this PC — zero-shot cloning needs no training. Pick a pack, write, and generate.`);
        setPage('studio');
        return;
      } catch { /* fall through to browser fallback below */ }
    }
    // Dev/browser fallback only (engine offline): localStorage data URL.
    // Generation needs the engine, so this voice cannot generate until
    // it is re-added with the engine running.
    const voice: Voice = {
      id: Math.random().toString(36).slice(2, 10),
      name, duration: pendingSample.duration,
      dataUrl: pendingSample.dataUrl, samplePath: null,
      createdAt: Date.now(),
    };
    patch({ voices: [...state.voices, voice], activeVoiceId: voice.id });
    setPendingSample(null); setVoiceName(''); setConsent(false);
    setNotice(`“${voice.name}” saved in this browser only (engine offline). In the installed app the sample is saved as a file on your PC.`);
    setPage('studio');
  }

  async function pollPackDownload(packId: string) {
    // Poll the engine job until done/error; progress is real bytes.
    for (;;) {
      await new Promise((r) => setTimeout(r, 800));
      try {
        const res = await fetch(`${ENGINE}/packs/${packId}/download`);
        if (!res.ok) throw new Error('status failed');
        const job = await res.json();
        if (job.state === 'downloading') {
          setDownloads((d) => ({ ...d, [packId]: job.percent ?? 0 }));
          continue;
        }
        setDownloads((d) => { const copy = { ...d }; delete copy[packId]; return copy; });
        if (job.state === 'done' && job.installed) {
          setState((s) => ({
            ...s,
            installedPacks: s.installedPacks.includes(packId)
              ? s.installedPacks : [...s.installedPacks, packId],
            activePackId: packId,
          }));
          setNotice('Pack downloaded and verified. It now works fully offline.');
        } else if (job.state === 'error') {
          setNotice(job.error?.message
            ? `${job.error.message}${job.error.hint ? ` ${job.error.hint}` : ''}`
            : 'Download failed. Check your connection and tap GET again — it resumes where it stopped.');
        }
        return;
      } catch {
        setDownloads((d) => { const copy = { ...d }; delete copy[packId]; return copy; });
        setNotice('Lost contact with the engine during download. Reopen the app and tap GET — the download resumes.');
        return;
      }
    }
  }

  async function downloadPack(pack: Pack) {
    if (state.installedPacks.includes(pack.id) || downloads[pack.id] !== undefined) return;
    if (engineOnline) {
      // Real download: engine fetches the pinned files, resumable and
      // checksum-verified, with byte progress polled into the ring.
      try {
        const res = await fetch(`${ENGINE}/packs/${pack.id}/download`, { method: 'POST' });
        const data = await res.json();
        if (!res.ok) {
          setNotice(data?.error?.message
            ? `${data.error.message}${data.error.hint ? ` ${data.error.hint}` : ''}`
            : 'This pack cannot be downloaded yet.');
          return;
        }
        setDownloads((d) => ({ ...d, [pack.id]: data.percent ?? 0 }));
        setNotice(`Downloading “${pack.name}” (${pack.size}). You can keep using the app; it resumes if interrupted.`);
        void pollPackDownload(pack.id);
        return;
      } catch { /* engine vanished: fall through to labelled simulation */ }
    }
    // Simulation ONLY when the engine is offline (browser/dev review).
    setNotice(`Simulation only: “${pack.name}” is not really downloading because the engine is offline. In the installed app, GET downloads the pack once, verifies it, then works offline.`);
    setDownloads((d) => ({ ...d, [pack.id]: 0 }));
    const timer = window.setInterval(() => {
      setDownloads((d) => {
        const next = Math.min(100, (d[pack.id] ?? 0) + Math.random() * 11 + 5);
        if (next >= 100) {
          window.clearInterval(timer);
          setState((s) => ({
            ...s,
            installedPacks: s.installedPacks.includes(pack.id) ? s.installedPacks : [...s.installedPacks, pack.id],
            activePackId: pack.id,
          }));
          const copy = { ...d };
          delete copy[pack.id];
          return copy;
        }
        return { ...d, [pack.id]: next };
      });
    }, 300);
  }

  async function generate() {
    if (!activeVoice) { setNotice('Add your voice first — record or upload a 10–30 second sample.'); setPage('voices'); return; }
    if (!state.script.trim()) { setNotice('Type or paste some text first.'); return; }
    if (scriptStats.words > MAX_WORDS) {
      setNotice(`One generation can be at most ${MAX_WORDS.toLocaleString()} words. Your script has ${scriptStats.words.toLocaleString()} words — remove ${(scriptStats.words - MAX_WORDS).toLocaleString()} words, or generate it in parts.`);
      return;
    }
    if (!state.installedPacks.includes(activePack.id)) {
      setNotice(`Download the “${activePack.name}” pack first, then generation works offline.`);
      setPage('packs');
      return;
    }
    setGenerating(true);
    setGenProgress(0);
    setLastItem(null);
    setGenStatus('Preparing your voice…');
    try {
      const res = await fetch(`${ENGINE}/generate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          async: true,
          text: state.script,
          voice_id: activeVoice.samplePath ? activeVoice.id : undefined,
          voice_sample_path: activeVoice.samplePath ?? '',
          pack_id: activePack.id,
          language: activePack.id === 'hindi-special' ? 'hi' : activePack.id === 'bangla-beta' ? 'bn' : 'en',
          settings: {
            temperature: 0.3,
            exaggeration: state.settings.emotion / 100,
            cfg_weight: state.settings.stability / 100,
            repetition_penalty: 1.2,
          },
        }),
      });
      let data = await res.json();
      if (!res.ok) {
        const err = data?.error;
        setGenProgress(0);
        setGenStatus('Generation did not run');
        setNotice(err ? `${err.message}${err.hint ? ` ${err.hint}` : ''}` : 'The engine returned an error.');
        return;
      }
      // Real chunk progress from the engine (part X of Y), polled until
      // done/error. Long scripts run many minutes; no fake progress bar.
      while (data.state === 'running') {
        const total = data.chunks_total || 0;
        const done = data.chunks_done || 0;
        setGenProgress(total ? Math.round((done / total) * 100) : 0);
        setGenStatus(total
          ? `Creating part ${Math.min(done + 1, total)} of ${total}${deviceLabel ? ` · ${deviceLabel}` : ''}`
          : 'Preparing your voice…');
        await new Promise((r) => window.setTimeout(r, 900));
        const statusRes = await fetch(`${ENGINE}/generate/status`);
        data = await statusRes.json();
      }
      if (data.state === 'error') {
        const err = data.error;
        setGenProgress(0);
        setGenStatus('Generation did not finish');
        setNotice(err ? `${err.message}${err.hint ? ` ${err.hint}` : ''}` : 'The engine returned an error.');
        return;
      }
      setGenProgress(100);
      setGenStatus('Done — saved to your Library');
      const item: LibraryItem = {
        id: Math.random().toString(36).slice(2, 10),
        title: `voiceforge-${new Date().toISOString().slice(0, 10)}.wav`,
        voiceName: activeVoice.name,
        packName: activePack.name,
        createdAt: Date.now(),
        estimatedSeconds: scriptStats.seconds,
        audioUrl: `${ENGINE}/files/output.wav`,
      };
      patch({ library: [item, ...state.library] });
      setLastItem(item);
    } catch {
      setGenProgress(0);
      setGenStatus('Engine offline');
      setNotice('The local engine is not running, so no audio was generated. Start it with “npm run engine”. Real generation also needs the bundled Chatterbox runtime and a downloaded pack — this prototype never fakes audio.');
    } finally {
      setGenerating(false);
    }
  }

  const navItems: { id: Page; label: string; icon: string }[] = [
    { id: 'studio', label: 'Studio', icon: 'M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3ZM5 11a7 7 0 0 0 14 0M12 18v3' },
    { id: 'voices', label: 'Voices', icon: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM4 21c1.5-4 5-6 8-6s6.5 2 8 6' },
    { id: 'packs', label: 'Packs', icon: 'M12 4v11m0 0 4.5-4.5M12 15 7.5 10.5M5 20h14' },
    { id: 'library', label: 'Library', icon: 'M5 5v14M10 5v14M15 5v14M20 5v14' },
  ];

  function packAction(pack: Pack) {
    const pct = downloads[pack.id];
    if (pct !== undefined) {
      return (
        <span className="ring-wrap" role="status" aria-label={`Downloading ${pack.name}, ${Math.floor(pct)} percent`}>
          <svg className="ring" width="30" height="30" viewBox="0 0 30 30" aria-hidden="true">
            <circle cx="15" cy="15" r="12" stroke="rgba(120,120,140,.25)" />
            <circle cx="15" cy="15" r="12" stroke="#7c6cf0" strokeDasharray="75.4" strokeDashoffset={75.4 * (1 - pct / 100)} />
          </svg>
          <span className="muted small strong">{Math.floor(pct)}%</span>
        </span>
      );
    }
    if (state.activePackId === pack.id && state.installedPacks.includes(pack.id)) {
      return <span className="active-label">Active</span>;
    }
    if (state.installedPacks.includes(pack.id)) {
      return <button className="get" onClick={() => patch({ activePackId: pack.id })}>USE</button>;
    }
    return <button className="get" onClick={() => downloadPack(pack)} aria-label={`Download ${pack.name} pack`}>GET</button>;
  }

  function packRow(pack: Pack, deletable = false) {
    return (
      <div className="row" key={pack.id}>
        <div className="row-main">
          <div className="row-title">
            {pack.name}
            {pack.badge && <span className="badge">{pack.badge}</span>}
          </div>
          <div className="muted small">{pack.tagline} · {pack.size}{state.installedPacks.includes(pack.id) ? ' · Installed · Offline' : ''}</div>
          {pack.warning && <div className="warning small">{pack.warning}</div>}
        </div>
        {packAction(pack)}
        {deletable && state.installedPacks.includes(pack.id) && (
          <button
            className="text-btn danger"
            aria-label={`Delete ${pack.name} pack`}
            onClick={() => patch({ installedPacks: state.installedPacks.filter((id) => id !== pack.id) })}
          >
            Delete
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="app">
      <aside className="sidebar" aria-label="Main">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2.4" strokeLinecap="round"><path d="M4 10v4M8 7v10M12 4v16M16 8v8M20 11v2" /></svg>
          </div>
          <strong>VoiceForge</strong>
        </div>
        <nav>
          {navItems.map((item) => (
            <button key={item.id} className={`nav ${page === item.id ? 'on' : ''}`} onClick={() => setPage(item.id)} aria-current={page === item.id ? 'page' : undefined}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d={item.icon} /></svg>
              {item.label}
            </button>
          ))}
        </nav>
        <div className="privacy-card">
          <strong>Private by design</strong>
          <span>Your voice never leaves this PC.</span>
        </div>
        <div className="engine-status" role="status">
          <span className={`dot ${engineOnline ? 'ok' : ''}`} aria-hidden="true" />
          {engineOnline === null ? 'Checking engine…' : engineOnline ? 'Engine connected' : 'Prototype mode'}
        </div>
        {engineOnline && deviceLabel && (
          <div className="device-status" role="status">{deviceLabel}</div>
        )}
        <div className="credit">
          Created by{' '}
          <a href={CREATOR_URL} target="_blank" rel="noreferrer">{CREATOR_NAME}</a>
        </div>
      </aside>

      <main className="main">
        {notice && (
          <div className="notice" role="status">
            <span>{notice}</span>
            <button className="text-btn" onClick={() => setNotice(null)} aria-label="Dismiss message">Dismiss</button>
          </div>
        )}

        {page === 'studio' && (
          <>
            <div className="eyebrow">Studio</div>
            <h1>Create with<br />your voice.</h1>
            <p className="lede">Clone once. Then write, generate and export —<br />beautifully, offline, unlimited.</p>

            <section className="group hero" aria-label="Your voice">
              <div className={`orb ${playing || generating || recording ? 'live' : ''}`} aria-hidden="true" />
              <div className="hero-main">
                {activeVoice ? (
                  <>
                    <div className="hero-title">{activeVoice.name}<span className="badge">Ready</span></div>
                    <div className="muted small">{activeVoice.duration ? `${activeVoice.duration.toFixed(1)} seconds` : 'Sample saved'} · Clean sample · Zero-shot clone, no training</div>
                  </>
                ) : (
                  <>
                    <div className="hero-title">Add your voice</div>
                    <div className="muted small">Record or upload 10–30 seconds. Cloning is instant — no long training.</div>
                  </>
                )}
                <div className={`wave ${playing || generating ? 'playing' : ''}`} aria-hidden="true">
                  {WAVE.map((h, i) => <i key={i} style={{ height: h, animationDelay: `${i * 0.045}s` }} />)}
                </div>
              </div>
              {activeVoice ? (
                <button className="play-btn" onClick={() => playVoiceSample(activeVoice)} aria-label={playing ? 'Pause voice sample' : 'Play voice sample'}>
                  {playing ? '❚❚' : '▶'}
                </button>
              ) : (
                <button className="get big" onClick={() => setPage('voices')}>ADD</button>
              )}
            </section>

            <section className="group editor" aria-label="Text to voice">
              <div className="editor-head">
                <div className="editor-icon" aria-hidden="true">
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2.2" strokeLinecap="round"><path d="M12 3a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3ZM5 11a7 7 0 0 0 14 0M12 18v3" /></svg>
                </div>
                <div>
                  <label className="editor-title" htmlFor="script">Text to Voice</label>
                  <div className="muted small">Type or paste your script here — then press Generate to hear it in your cloned voice.</div>
                </div>
                <span className="badge">Main</span>
              </div>
              <textarea
                id="script"
                value={state.script}
                onChange={(e) => patch({ script: e.target.value })}
                placeholder="Write or paste your text here… (up to 2,000 words)"
              />
              <div className="editor-meta">
                <span className={scriptStats.words > MAX_WORDS ? 'over-limit' : undefined}>
                  {scriptStats.words.toLocaleString()} / {MAX_WORDS.toLocaleString()} words · {scriptStats.chars} characters · ~{scriptStats.seconds} seconds
                </span>
                <span>{scriptStats.words > MAX_WORDS
                  ? `${(scriptStats.words - MAX_WORDS).toLocaleString()} words over the limit — shorten it or generate in parts`
                  : 'Up to 2,000 words per generation, split and joined automatically'}</span>
              </div>
              <div className="segmented" role="group" aria-label="Voice style presets">
                {PRESETS.map((preset) => (
                  <button
                    key={preset.name}
                    className={state.preset === preset.name ? 'on' : ''}
                    aria-pressed={state.preset === preset.name}
                    onClick={() => patch({ preset: preset.name, settings: { emotion: preset.emotion, stability: preset.stability, creativity: preset.creativity } })}
                  >
                    {preset.name}
                  </button>
                ))}
              </div>
            </section>

            <section className="group" aria-label="Language packs">
              {packRow(activePack)}
              {packRow(PACKS.find((p) => p.id !== activePack.id && !state.installedPacks.includes(p.id)) ?? PACKS[3])}
            </section>

            <section className="group" aria-label="Voice controls">
              {(['emotion', 'stability', 'creativity'] as const).map((key) => (
                <div className="row slider-row" key={key}>
                  <label htmlFor={`slider-${key}`}>{key[0].toUpperCase() + key.slice(1)}</label>
                  <input
                    id={`slider-${key}`}
                    type="range"
                    min={0}
                    max={100}
                    value={state.settings[key]}
                    style={{ '--p': `${state.settings[key]}%` } as React.CSSProperties}
                    onChange={(e) => patch({ settings: { ...state.settings, [key]: Number(e.target.value) } })}
                  />
                  <span className="muted small strong slider-value">{(state.settings[key] / 100).toFixed(2)}</span>
                </div>
              ))}
            </section>

            <div className="generate-block">
              <button className="primary" onClick={generate} disabled={generating || scriptStats.words > MAX_WORDS}>
                {generating ? 'Creating…' : 'Generate'}
              </button>
              <div className="bar" role="progressbar" aria-valuenow={Math.floor(genProgress)} aria-valuemin={0} aria-valuemax={100} aria-label="Generation progress">
                <div className="fill" style={{ width: `${genProgress}%` }} />
              </div>
              <div className="muted small center" role="status">{genStatus}</div>
            </div>

            {lastItem && (
              <section className="group reveal" aria-label="Generated audio">
                <div className="row">
                  <button className="round-tint" onClick={() => playDataUrl(lastItem.audioUrl)} aria-label="Play generated audio">▶</button>
                  <div className="row-main">
                    <div className="row-title">{lastItem.title}</div>
                    <div className="muted small">{lastItem.voiceName} · {lastItem.packName} · AI voice</div>
                  </div>
                  {lastItem.audioUrl && <a className="get link-btn" href={lastItem.audioUrl} download>EXPORT</a>}
                </div>
              </section>
            )}
          </>
        )}

        {page === 'voices' && (
          <>
            <div className="eyebrow">Voices</div>
            <h1>Your voice,<br />ready in seconds.</h1>
            <p className="lede">Add a clean 10–30 second sample. Zero-shot cloning<br />means no training wait — then type and generate.</p>

            <section className="group pad" aria-label="Add a voice">
              <label className="field-label" htmlFor="voice-name">Voice name</label>
              <input id="voice-name" className="text-input" value={voiceName} onChange={(e) => setVoiceName(e.target.value)} placeholder="My Voice" />
              <div className="voice-actions">
                <button className={`pill-btn ${recording ? 'recording' : ''}`} onClick={toggleRecording} aria-pressed={recording}>
                  {recording ? `Stop · ${recordSeconds}s` : '● Record sample'}
                </button>
                <label className="pill-btn file-label">
                  Upload audio
                  <input type="file" accept="audio/*" className="sr-only" onChange={(e) => onUpload(e.target.files?.[0])} />
                </label>
              </div>
              {pendingSample && (
                <div className="pending" role="status">
                  <span>{pendingSample.label}{pendingSample.duration ? ` · ${pendingSample.duration.toFixed(1)} seconds` : ''}</span>
                  <button className="text-btn" onClick={() => playDataUrl(pendingSample.dataUrl)}>Play</button>
                </div>
              )}
              <label className="consent">
                <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
                <span>I confirm this is my voice, or I have permission from the speaker to clone it.</span>
              </label>
              <button className="primary" disabled={!pendingSample || !consent || !voiceName.trim()} onClick={saveVoice}>
                Save voice &amp; clone
              </button>
              <p className="muted small center">Stored only on this PC. Never uploaded.</p>
            </section>

            {state.voices.length > 0 && (
              <section className="group" aria-label="Saved voices" style={{ marginTop: 16 }}>
                {state.voices.map((voice) => (
                  <div className="row" key={voice.id}>
                    <button className="round-tint" onClick={() => playVoiceSample(voice)} aria-label={`Play ${voice.name} sample`}>▶</button>
                    <div className="row-main">
                      <div className="row-title">{voice.name}{activeVoice?.id === voice.id && <span className="badge">Active</span>}</div>
                      <div className="muted small">{voice.duration ? `${voice.duration.toFixed(1)} seconds` : 'Sample saved'} · Local only</div>
                    </div>
                    {activeVoice?.id !== voice.id && (
                      <button className="get" onClick={() => patch({ activeVoiceId: voice.id })}>USE</button>
                    )}
                    <button
                      className="text-btn danger"
                      aria-label={`Delete ${voice.name}`}
                      onClick={() => {
                        if (voice.samplePath && engineOnline) {
                          void fetch(`${ENGINE}/voices/${voice.id}`, { method: 'DELETE' }).catch(() => {});
                        }
                        patch({
                          voices: state.voices.filter((v) => v.id !== voice.id),
                          activeVoiceId: state.activeVoiceId === voice.id ? null : state.activeVoiceId,
                        });
                      }}
                    >
                      Delete
                    </button>
                  </div>
                ))}
              </section>
            )}
          </>
        )}

        {page === 'packs' && (
          <>
            <div className="eyebrow">Language Packs</div>
            <h1>Download only<br />what you need.</h1>
            <p className="lede">One click, verified, resumable — then fully offline.<br />The voice engine is already inside the app.</p>
            <section className="group" aria-label="All language packs">
              {PACKS.map((pack) => packRow(pack, true))}
            </section>
            <p className="muted small" style={{ marginTop: 14, lineHeight: 1.6 }}>
              Model files are data, not programs. Shared files download once and are reused across packs.
              Delete a pack anytime to free space.
            </p>
          </>
        )}

        {page === 'library' && (
          <>
            <div className="eyebrow">Library</div>
            <h1>Everything you<br />have created.</h1>
            {state.library.length === 0 ? (
              <section className="group pad empty">
                <div className="orb small-orb" aria-hidden="true" />
                <strong>Nothing here yet</strong>
                <span className="muted small">Generate your first voice in Studio and it will appear here.</span>
                <button className="get big" onClick={() => setPage('studio')}>OPEN STUDIO</button>
              </section>
            ) : (
              <section className="group" aria-label="Generated audio">
                {state.library.map((item) => (
                  <div className="row" key={item.id}>
                    <button className="round-tint" onClick={() => playDataUrl(item.audioUrl)} aria-label={`Play ${item.title}`}>▶</button>
                    <div className="row-main">
                      <div className="row-title">{item.title}</div>
                      <div className="muted small">{item.voiceName} · {item.packName} · ~{item.estimatedSeconds}s · AI voice</div>
                    </div>
                    {item.audioUrl && <a className="get link-btn" href={item.audioUrl} download>EXPORT</a>}
                    <button className="text-btn danger" aria-label={`Delete ${item.title}`} onClick={() => patch({ library: state.library.filter((i) => i.id !== item.id) })}>
                      Delete
                    </button>
                  </div>
                ))}
              </section>
            )}
          </>
        )}
      </main>
    </div>
  );
}
