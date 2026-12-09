export type ReframeModeId = 'greenscreen' | 'track' | 'split' | 'blur';

export interface StreamerCredit {
  platform: 'youtube' | 'twitch' | 'kick';
  channelName: string;
  channelUrl: string;
}

export interface ReframeModeSpec {
  id: ReframeModeId;
  displayName: string;
  shortLabel: string;
  tag: string;
  summary: string;
  bestFor: string;
  cliFlag: string;
  timecode: string;
  localVideoSrc: string;
  videoSrc: string;
  posterSrc: string;
  credit?: StreamerCredit;
}

export interface PipelineStageSpec {
  step: string;
  title: string;
  detail: string;
  artifacts: string[];
}

export interface SpecMetric {
  label: string;
  value: string;
  note: string;
}

export interface QuickstartTab {
  id: string;
  label: string;
  hint: string;
  code: string;
}

export interface McpToolSpec {
  name: string;
  access: 'Read' | 'Write';
  summary: string;
}

export type WorkflowPlatformId = 'twitch' | 'youtube';

export interface WorkflowStepSpec {
  step: string;
  title: string;
  toolCall: string;
  detail: string;
  artifacts: string[];
}

export interface WorkflowSignalSpec {
  label: string;
  note: string;
  weight: number;
  emphasis: 'primary' | 'secondary' | 'muted';
}

export interface WorkflowPlatformSpec {
  id: WorkflowPlatformId;
  label: string;
  badge: string;
  headline: string;
  summary: string;
  tradeoffNote?: string;
  agentPrompt: string;
  cliCommand: string;
  steps: WorkflowStepSpec[];
  signals: WorkflowSignalSpec[];
}

export const PACKAGE_VERSION = '3.3.0';
export const GITHUB_URL = 'https://github.com/kyrdevv/QuiK-Clip';
export const SHOWCASE_CDN = 'https://github.com/kyrdevv/QuiK-Clip/releases/download/showcase-clips';

const SHOWCASE_CREDIT: StreamerCredit = {
  platform: 'youtube',
  channelName: 'IShowSpeed',
  channelUrl: 'https://www.youtube.com/channel/UCWsDFcIhY2DBi3GB5uykGXA'
};

export const REFRAME_MODES: ReframeModeSpec[] = [
  {
    id: 'split',
    displayName: 'Smart split stack',
    shortLabel: 'Smart split',
    tag: 'Default',
    summary:
      'Stacks a confident stationary corner facecam (35%) above 60 Hz tracked vertical gameplay (65%), and automatically falls back to Cinema blur when no corner cam is detected (use --mode dual to force a 50/50 dual-cam stack).',
    bestFor: 'Gaming streams, Twitch VODs, horror games, reactions, commentary',
    cliFlag: '--mode split',
    timecode: '08:25:46 -> 08:26:16',
    localVideoSrc: './clips/split.mp4',
    videoSrc: `${SHOWCASE_CDN}/split.mp4`,
    posterSrc: './clips/split.jpg',
    credit: SHOWCASE_CREDIT
  },
  {
    id: 'blur',
    displayName: 'Cinema blur',
    shortLabel: 'Cinema blur',
    tag: 'Primary fallback',
    summary:
      'Keeps the complete 16:9 frame sharp in the center over a darkened blurred vertical backdrop with zero crop — the best and first automatic fallback for split, pip, and dynamic when no confident corner facecam is detected.',
    bestFor: 'HUD-heavy esports, non-facecam clips, slides, cinematic plays',
    cliFlag: '--mode blur',
    timecode: '08:40:17 -> 08:40:35',
    localVideoSrc: './clips/blur.mp4',
    videoSrc: `${SHOWCASE_CDN}/blur.mp4`,
    posterSrc: './clips/blur.jpg',
    credit: SHOWCASE_CREDIT
  },
  {
    id: 'greenscreen',
    displayName: 'Facecam over gameplay',
    shortLabel: 'Facecam PiP',
    tag: 'Optional PiP',
    summary:
      'Detects a confident corner webcam automatically, frames the speaker cleanly in a rounded dual-bezel PiP bottom-left over 60 Hz tracked gameplay, and falls back to Cinema blur if no stationary corner cam is present.',
    bestFor: 'Corner-facecam gameplay streams when you prefer a floating PiP overlay',
    cliFlag: '--mode pip',
    timecode: '02:00:50 -> 02:01:24',
    localVideoSrc: './clips/greenscreen.mp4',
    videoSrc: `${SHOWCASE_CDN}/greenscreen.mp4`,
    posterSrc: './clips/greenscreen.jpg',
    credit: SHOWCASE_CREDIT
  },
  {
    id: 'track',
    displayName: 'Auto-follow camera',
    shortLabel: 'Auto-follow',
    tag: '60 Hz PCHIP',
    summary:
      'Spring-damped virtual camera follows the active subject across 16:9 footage with challenger hysteresis and instant snap on scene cuts.',
    bestFor: 'IRL streams, vlogs, tutorials, solo commentary',
    cliFlag: '--mode track',
    timecode: '00:34:38 -> 00:35:08',
    localVideoSrc: './clips/track.mp4',
    videoSrc: `${SHOWCASE_CDN}/track.mp4`,
    posterSrc: './clips/track.jpg',
    credit: SHOWCASE_CREDIT
  }
];

export const SPEC_METRICS: SpecMetric[] = [
  {
    label: 'Output master',
    value: '1080x1920',
    note: 'NVENC / VideoToolbox / AMF / QSV / VAAPI, -14 LUFS'
  },
  {
    label: 'License',
    value: '100% Free OSS',
    note: 'MIT licensed, zero limits, optional local Ollama/LLM'
  },
  {
    label: 'Layout modes',
    value: '4 styles',
    note: '5 caption presets + 6 ducked BG presets'
  },
  {
    label: 'Agent interface',
    value: '12 MCP tools',
    note: 'stdio, Streamable HTTP, SSE'
  }
];

export const RUNTIME_STACK: string[] = [
  'Python 3.12',
  'FFmpeg Auto-HW',
  'YOLOv11n ByteTrack',
  'faster-whisper',
  'PySceneDetect',
  'yt-dlp',
  'SQLite WAL',
  'FastMCP'
];

export const PIPELINE_STAGES: PipelineStageSpec[] = [
  {
    step: '01',
    title: 'Ingest & stage cache',
    detail:
      'Accepts local OBS recordings or YouTube/Twitch URLs. Pulls audio, heatmaps, and live chat first and records a pipeline stamp so reruns skip completed stages.',
    artifacts: ['16 kHz WAV', 'live_chat', 'pipeline_stamp.json']
  },
  {
    step: '02',
    title: 'Multi-signal scoring',
    detail:
      'Combines RMS dBFS energy, spectral centroid peaks, PySceneDetect cuts, YouTube most-replayed heatmaps, chat spike velocity, and word-level Whisper transcripts for unlimited viral clip detection per VOD, automatically highlighting the Top 5 by 0–100 Virality Score.',
    artifacts: ['Unlimited viral windows', 'Top-5 Virality highlights', 'sentence snap']
  },
  {
    step: '03',
    title: 'Vertical reframing',
    detail:
      'Runs tighter stationary corner facecam gating for Smart Split (default) with automatic Cinema blur fallback when no confident corner cam is found, plus optional rounded dual-bezel PiP, 60 Hz PCHIP ByteTrack panning, explicit dual 50/50, and experimental dynamic cuts.',
    artifacts: ['split (default)', 'blur (fallback)', 'pip / greenscreen', 'track', 'dynamic (experimental)']
  },
  {
    step: '04',
    title: 'Single-pass master & kit',
    detail:
      'Burns word-synced ASS karaoke captions (5 presets), exports .srt subtitles, supports optional --trim-silence jump-cutting and procedural DMCA-safe SFX stingers, ducks music with sidechain compression and limiter, and exports a Publish Kit with cover frame, post copy, CMX 3600 EDL, and FCPXML 1.10.',
    artifacts: ['.mp4', '.srt', '.cover.jpg', '.post.txt', '.edl', '.fcpxml', '.kit.zip']
  }
];

export const QUICKSTART_TABS: QuickstartTab[] = [
  {
    id: 'uvx',
    label: 'uvx / PyPI',
    hint: 'Zero-clone MCP & CLI package',
    code: `# Run the FastMCP server directly over stdio
uvx quik-clip-mcp

# Or install CLI + MCP globally
pip install quik-clip-mcp
quik-clip --version
quik-clip check --json`
  },
  {
    id: 'claude',
    label: 'Claude Code',
    hint: 'One-command registration',
    code: `# Register QuiK-Clip MCP in Claude Code
claude mcp add quik-clip -- uvx quik-clip-mcp

# Or install directly from GitHub Release v3.3.0
claude mcp add quik-clip -- uvx --from git+https://github.com/kyrdevv/QuiK-Clip@v3.3.0 quik-clip-mcp`
  },
  {
    id: 'cursor',
    label: 'Cursor / Codex',
    hint: '.mcp.json config',
    code: `{
  "mcpServers": {
    "quik-clip": {
      "command": "uvx",
      "args": ["quik-clip-mcp"],
      "startup_timeout_sec": 120
    }
  }
}`
  },
  {
    id: 'cli',
    label: 'CLI & Publish Kits',
    hint: 'Local render + EDL + ZIP kit',
    code: `# Preview highlight timestamps without rendering
quik-clip detect /abs/path/stream.mp4 --top 5 --json

# Render 9:16 clips with cover, post copy, CMX 3600 EDL, and ZIP kit
quik-clip run /abs/path/stream.mp4 \\
  --mode split \\
  --bg-preset cozy_lofi \\
  --export-kits --json`
  },
  {
    id: 'remote',
    label: 'Remote HTTP',
    hint: 'Bearer auth + user isolation',
    code: `export QUIK_CLIP_API_KEYS_JSON='{"qc_live_key":{"user_id":"creator1"}}'
export QUIK_CLIP_PUBLIC_BASE_URL="https://clip.example.com"

quik-clip mcp \\
  --transport streamable-http \\
  --host 0.0.0.0 \\
  --port 8000 \\
  --stateless`
  }
];

export const MCP_TOOLS: McpToolSpec[] = [
  { name: 'get_version', access: 'Read', summary: 'Package version, install mode, and data/cache paths' },
  { name: 'check_health', access: 'Read', summary: 'CUDA GPU, FFmpeg, yt-dlp, Whisper, and YOLO model cache check' },
  { name: 'get_config', access: 'Read', summary: '9-section config JSON with API keys redacted' },
  { name: 'list_styles', access: 'Read', summary: 'All 4 vertical layout modes and 6 DMCA-safe audio presets' },
  { name: 'list_recordings', access: 'Read', summary: 'Scan local OBS capture folder newest-first (stdio only)' },
  { name: 'detect_highlights', access: 'Read', summary: 'Rank [start, end] clip windows without rendering MP4s' },
  { name: 'submit_clip_job', access: 'Write', summary: 'Enqueue async SQLite WAL render job with progress & cancellation' },
  { name: 'get_job_status', access: 'Read', summary: 'Poll stage, progress, ETA, poll_after_sec, and Publish Kits' },
  { name: 'cancel_job', access: 'Write', summary: 'Terminate active FFmpeg/yt-dlp procs and keep finished clips' },
  { name: 'list_jobs', access: 'Read', summary: 'List recent jobs (scoped to caller on remote HTTP)' },
  { name: 'render_segment', access: 'Write', summary: 'Synchronously render one [start, end] clip + optional kit' },
  { name: 'inspect_audio', access: 'Read', summary: 'LUFS/true-peak loudness, Silero VAD speech map, and low-confidence ASR QA' }
];

export const WORKFLOW_PLATFORMS: WorkflowPlatformSpec[] = [
  {
    id: 'twitch',
    label: 'Twitch VOD',
    badge: 'Recommended',
    headline: 'Full chat-replay velocity with emote-weighted highlight ranking',
    summary:
      'QuiK-Clip automatically invokes TwitchDownloaderCLI to fetch the complete timestamped .chat.json replay. Emote-weighted chat spikes (KEKW, LUL, POG, CLUTCH weighted 2.5 to 3x) with bot filtering combine with Silero VAD audio energy and faster-whisper ASR.',
    agentPrompt:
      'Clip the best moments from https://www.twitch.tv/videos/2345678901 in Smart Split mode and export Publish Kits.',
    cliCommand:
      'quik-clip run "https://www.twitch.tv/videos/2345678901" --mode split --export-kits',
    steps: [
      {
        step: '01',
        title: 'Send Twitch VOD URL',
        toolCall: 'detect_highlights(source)',
        detail:
          'Probes VOD metadata, pulls lightweight 16 kHz audio, and auto-runs TwitchDownloaderCLI to save the full .chat.json replay.',
        artifacts: ['16 kHz WAV', '.chat.json', 'pipeline_stamp.json']
      },
      {
        step: '02',
        title: 'Score chat spikes and speech',
        toolCall: '0–100 Virality Score',
        detail:
          'Fuses emote-weighted chat velocity (2.5–3x), bot filtering, RMS and Silero VAD energy, Whisper ASR, and "Clip It" voice bookmarks across unlimited windows to surface the Top 5.',
        artifacts: ['Unlimited windows', 'Top-5 highlights', 'sentence snap']
      },
      {
        step: '03',
        title: 'Slice and render 9:16 kits',
        toolCall: 'submit_clip_job(source, mode="split", export_kits=true)',
        detail:
          'Downloads only winning 1080p60 windows via yt-dlp --download-sections, reframes in Smart Split (auto-falling back to Cinema blur when no corner cam is detected), burns karaoke captions, masters to -14 LUFS, and supports inspect_audio() QA.',
        artifacts: ['--download-sections', '-14 LUFS .mp4', '.kit.zip']
      }
    ],
    signals: [
      {
        label: 'TwitchDownloaderCLI chat velocity',
        note: 'KEKW / LUL / POG / CLUTCH 2.5–3x',
        weight: 0.96,
        emphasis: 'primary'
      },
      {
        label: 'faster-whisper ASR and voice bookmarks',
        note: 'Sentence snap and spoken cue detection',
        weight: 0.88,
        emphasis: 'secondary'
      },
      {
        label: 'RMS dBFS and Silero VAD energy',
        note: 'Speech bursts and reaction peaks',
        weight: 0.84,
        emphasis: 'secondary'
      },
      {
        label: 'PySceneDetect cut boundaries',
        note: 'Instant camera snap on transitions',
        weight: 0.72,
        emphasis: 'muted'
      }
    ]
  },
  {
    id: 'youtube',
    label: 'YouTube VOD',
    badge: 'Supported',
    headline: 'Zero-OOM heatmap fast-path without multi-GB upfront downloads',
    summary:
      'probe_url_metadata() reads YouTube Most-Replayed heatmaps and automatically activates the zero-OOM heatmap fast-path on long VODs (over 1 hour without live chat, or over 2 hours with a heatmap), falling back to audio-only, auto-subs or live_chat, and section downloads.',
    tradeoffNote:
      'YouTube VODs often lack downloadable live chat replay, so Twitch VODs deliver higher chat-spike precision.',
    agentPrompt:
      'Find the top 5 moments from https://www.youtube.com/watch?v=qSyo5d-dVzA in Smart Split mode with Publish Kits.',
    cliCommand:
      'quik-clip run "https://www.youtube.com/watch?v=qSyo5d-dVzA" --mode split --export-kits',
    steps: [
      {
        step: '01',
        title: 'Probe heatmap fast-path',
        toolCall: 'probe_url_metadata(source)',
        detail:
          'Reads Most-Replayed heatmap peaks directly from metadata on long VODs (>1h without live chat or >2h with heatmap) to skip downloading gigabytes of source video.',
        artifacts: ['heatmap JSON', 'zero-OOM fast-path', 'auto-subs / live_chat']
      },
      {
        step: '02',
        title: 'Rank peaks and transcripts',
        toolCall: 'detect_highlights(source)',
        detail:
          'Scores Most-Replayed peaks alongside lightweight audio RMS, Silero VAD speech maps, Whisper word timestamps, and "Clip It" voice bookmarks into Top 5 candidates.',
        artifacts: ['Top-5 Virality Score', '16 kHz WAV', 'Whisper JSON']
      },
      {
        step: '03',
        title: 'Fetch slices and master',
        toolCall: 'submit_clip_job / render_segment',
        detail:
          'Pulls only winning timestamp ranges via yt-dlp --download-sections, stacks facecam and gameplay in Smart Split, burns ASS captions, and exports the full Publish Kit.',
        artifacts: ['--download-sections', 'Smart Split 9:16', '.edl / .fcpxml']
      }
    ],
    signals: [
      {
        label: 'YouTube Most-Replayed heatmap',
        note: 'Zero-OOM fast-path on long VODs',
        weight: 0.92,
        emphasis: 'primary'
      },
      {
        label: 'RMS dBFS and Silero VAD energy',
        note: 'Lightweight audio-only hype scoring',
        weight: 0.86,
        emphasis: 'secondary'
      },
      {
        label: 'faster-whisper ASR and voice bookmarks',
        note: 'Word-level sentence alignment',
        weight: 0.84,
        emphasis: 'secondary'
      },
      {
        label: 'Live chat or auto-subs fallback',
        note: 'Used automatically when available',
        weight: 0.44,
        emphasis: 'muted'
      }
    ]
  }
];
