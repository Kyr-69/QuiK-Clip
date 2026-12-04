export type ReframeModeId = 'greenscreen' | 'track' | 'split' | 'blur' | 'dual';

export interface ReframeModeSpec {
  id: ReframeModeId;
  displayName: string;
  shortLabel: string;
  tag: string;
  summary: string;
  bestFor: string;
  cliFlag: string;
  timecode: string;
  videoSrc: string;
  posterSrc: string;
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

export const PACKAGE_VERSION = '0.2.0';
export const GITHUB_URL = 'https://github.com/Kyr-69/QuiK-Clip';
export const SHOWCASE_CDN = 'https://github.com/Kyr-69/QuiK-Clip/releases/download/showcase-clips';

export const REFRAME_MODES: ReframeModeSpec[] = [
  {
    id: 'greenscreen',
    displayName: 'Facecam over gameplay',
    shortLabel: 'Facecam PiP',
    tag: 'Default',
    summary:
      'Detects the corner webcam automatically, frames the speaker cleanly in a rounded dual-bezel PiP bottom-left, and tracks vertical gameplay at 60 Hz behind it.',
    bestFor: 'Gaming streams, live reactions, commentary',
    cliFlag: '--mode pip',
    timecode: '00:13:35 -> 00:14:05',
    videoSrc: `${SHOWCASE_CDN}/greenscreen.mp4`,
    posterSrc: './clips/greenscreen.jpg'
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
    timecode: '00:08:12 -> 00:08:42',
    videoSrc: `${SHOWCASE_CDN}/track.mp4`,
    posterSrc: './clips/track.jpg'
  },
  {
    id: 'split',
    displayName: 'Cam + game stack',
    shortLabel: 'Cam + game',
    tag: 'Classic split',
    summary:
      'Extracts the webcam corner onto the upper deck and locks full vertical gameplay beneath it so big reactions stay readable.',
    bestFor: 'Twitch VODs, horror games, reaction moments',
    cliFlag: '--mode split',
    timecode: '00:41:10 -> 00:41:40',
    videoSrc: `${SHOWCASE_CDN}/split.mp4`,
    posterSrc: './clips/split.jpg'
  },
  {
    id: 'blur',
    displayName: 'Cinema blur',
    shortLabel: 'Cinema blur',
    tag: 'Zero crop',
    summary:
      'Keeps the complete 16:9 frame sharp in the center over a darkened blurred vertical backdrop so minimaps and HUD stay intact.',
    bestFor: 'HUD-heavy esports, slides, cinematic plays',
    cliFlag: '--mode blur',
    timecode: '01:02:18 -> 01:02:48',
    videoSrc: `${SHOWCASE_CDN}/blur.mp4`,
    posterSrc: './clips/blur.jpg'
  },
  {
    id: 'dual',
    displayName: 'Two-person split',
    shortLabel: 'Dual split',
    tag: '50/50 stack',
    summary:
      'Splits side-by-side cameras cleanly into a top-and-bottom 1080x960 stack for conversations without horizontal panning.',
    bestFor: 'Podcasts, interviews, co-op streams, debates',
    cliFlag: '--mode dual',
    timecode: '00:24:05 -> 00:24:35',
    videoSrc: `${SHOWCASE_CDN}/dual.mp4`,
    posterSrc: './clips/dual.jpg'
  }
];

export const SPEC_METRICS: SpecMetric[] = [
  {
    label: 'Output master',
    value: '1080x1920',
    note: 'NVENC / VideoToolbox / AMF / QSV / VAAPI, -14 LUFS'
  },
  {
    label: 'API cost',
    value: '$0 local',
    note: 'Optional Ollama / BYO-LLM story-arc selection'
  },
  {
    label: 'Layout modes',
    value: '5 styles',
    note: '5 caption presets + 6 ducked BG presets'
  },
  {
    label: 'Agent interface',
    value: '11 MCP tools',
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
      'Combines RMS dBFS energy, spectral centroid peaks, PySceneDetect cuts, YouTube most-replayed heatmaps, chat spike velocity, and word-level Whisper transcripts.',
    artifacts: ['Ranked [start, end] windows', 'sentence snap']
  },
  {
    step: '03',
    title: 'Vertical reframing',
    detail:
      'Runs stationary corner facecam detection, rounded dual-bezel PiP framing, or 60 Hz PCHIP ByteTrack fluid-head panning tailored to the selected layout mode.',
    artifacts: ['pip / greenscreen', 'track', 'split', 'blur', 'dual']
  },
  {
    step: '04',
    title: 'Single-pass master & kit',
    detail:
      'Burns word-synced ASS karaoke captions (5 presets), ducks DMCA-safe music with sidechain compression and limiter, and exports a Publish Kit with cover frame, post copy, CMX 3600 EDL, and FCPXML 1.10.',
    artifacts: ['.mp4', '.cover.jpg', '.post.txt', '.edl', '.fcpxml', '.kit.zip']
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

# Or install directly from GitHub Release v0.2.0
claude mcp add quik-clip -- uvx --from git+https://github.com/Kyr-69/QuiK-Clip@v0.2.0 quik-clip-mcp`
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
  --mode greenscreen \\
  --bg-preset cozy_lofi \\
  --export-kits --json`
  },
  {
    id: 'remote',
    label: 'Remote HTTP',
    hint: 'Bearer auth + tenant quotas',
    code: `export QUIK_CLIP_API_KEYS_JSON='{"qc_live_key":{"user_id":"creator1","tier":"pro"}}'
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
  { name: 'get_config', access: 'Read', summary: 'Active 10-section config JSON with API keys redacted' },
  { name: 'list_styles', access: 'Read', summary: 'All 5 vertical layout modes and 6 DMCA-safe audio presets' },
  { name: 'list_recordings', access: 'Read', summary: 'Scan local OBS capture folder newest-first (stdio only)' },
  { name: 'detect_highlights', access: 'Read', summary: 'Rank [start, end] clip windows without rendering MP4s' },
  { name: 'submit_clip_job', access: 'Write', summary: 'Enqueue async SQLite WAL render job with tier quota gate' },
  { name: 'get_job_status', access: 'Read', summary: 'Poll stage, progress, ETA, poll_after_sec, and Publish Kits' },
  { name: 'cancel_job', access: 'Write', summary: 'Terminate active FFmpeg/yt-dlp procs and keep finished clips' },
  { name: 'list_jobs', access: 'Read', summary: 'Recent tenant-scoped jobs and remaining monthly quota' },
  { name: 'render_segment', access: 'Write', summary: 'Synchronously render one [start, end] clip + optional kit' }
];
