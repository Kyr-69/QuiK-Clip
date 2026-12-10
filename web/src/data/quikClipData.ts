export type ReframeModeId = 'greenscreen' | 'track' | 'split' | 'blur';

export interface StreamerCredit {
  platform: 'youtube' | 'twitch' | 'kick';
  channelName: string;
  channelUrl: string;
}

export interface NormalizedRect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface FramingRegionSpec {
  id: string;
  label: string;
  ratio: string;
  role: 'facecam' | 'gameplay' | 'subject' | 'backdrop' | 'caption';
  sourceRect?: NormalizedRect;
  outputRect: NormalizedRect;
}

export interface ReframeGeometrySpec {
  sourceAspect: '16:9';
  outputAspect: '9:16';
  outputResolution: '1080x1920';
  layoutRatioLabel: string;
  captionZone: string;
  safeZoneClearance: string;
  fallbackBehavior: string;
  cameraMotion: string;
  regions: FramingRegionSpec[];
}

export interface ReframeModeSpec {
  id: ReframeModeId;
  displayName: string;
  shortLabel: string;
  tag: string;
  isCliDefault?: boolean;
  summary: string;
  bestFor: string;
  cliFlag: string;
  timecode: string;
  localVideoSrc: string;
  videoSrc: string;
  posterSrc: string;
  credit?: StreamerCredit;
  framing: ReframeGeometrySpec;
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

export type StudioSurfaceId = 'studio-ui' | 'obs-watch';

export interface StudioCapabilitySpec {
  label: string;
  detail: string;
}

export interface StudioSurfaceSpec {
  id: StudioSurfaceId;
  title: string;
  badge: string;
  command: string;
  target: string;
  headline: string;
  summary: string;
  highlights: string[];
  capabilities: StudioCapabilitySpec[];
}

export interface MasteringUpgradeSpec {
  id: string;
  label: string;
  badge: string;
  flagOrEnv: string;
  spec: string;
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
export const HERO_DEFAULT_MODE: ReframeModeId = 'track';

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
    tag: 'CLI default',
    isCliDefault: true,
    summary:
      'Stacks a confident stationary corner facecam (35%) above 60 Hz tracked vertical gameplay (65%), automatically falling back to Cinema blur when no corner cam is detected (use --mode dual for explicit 50/50 dual-cam).',
    bestFor: 'Gaming streams, Twitch VODs, horror games, reactions, commentary',
    cliFlag: '--mode split',
    timecode: '08:25:46 -> 08:26:16',
    localVideoSrc: './clips/split.mp4',
    videoSrc: `${SHOWCASE_CDN}/split.mp4`,
    posterSrc: './clips/split.jpg',
    credit: SHOWCASE_CREDIT,
    framing: {
      sourceAspect: '16:9',
      outputAspect: '9:16',
      outputResolution: '1080x1920',
      layoutRatioLabel: '35% facecam / 65% gameplay',
      captionZone: 'Split seam · 35% Y',
      safeZoneClearance: 'Universal 9:16 safe-zone clamped',
      fallbackBehavior: 'Auto-falls back to Cinema blur if no stationary corner cam passes gating',
      cameraMotion: '60 Hz YOLOv11-ByteTrack PCHIP on lower pane + 1.14x punch-zoom',
      regions: [
        {
          id: 'facecam',
          label: 'Corner Facecam',
          ratio: '35% height',
          role: 'facecam',
          sourceRect: { x: 2, y: 58, w: 24, h: 36 },
          outputRect: { x: 0, y: 0, w: 100, h: 35 }
        },
        {
          id: 'gameplay',
          label: 'Tracked Gameplay',
          ratio: '65% height',
          role: 'gameplay',
          sourceRect: { x: 28, y: 0, w: 46, h: 100 },
          outputRect: { x: 0, y: 35, w: 100, h: 65 }
        },
        {
          id: 'caption',
          label: 'ASS Captions',
          ratio: 'Seam anchor',
          role: 'caption',
          outputRect: { x: 10, y: 31, w: 80, h: 10 }
        }
      ]
    }
  },
  {
    id: 'blur',
    displayName: 'Cinema blur',
    shortLabel: 'Cinema blur',
    tag: 'Primary fallback',
    summary:
      'Centers the complete 16:9 frame sharp over a darkened blurred vertical backdrop with zero crop — the automatic primary fallback for split, pip, and dynamic when no confident corner facecam is found.',
    bestFor: 'HUD-heavy esports, non-facecam clips, slides, cinematic plays',
    cliFlag: '--mode blur',
    timecode: '08:40:17 -> 08:40:35',
    localVideoSrc: './clips/blur.mp4',
    videoSrc: `${SHOWCASE_CDN}/blur.mp4`,
    posterSrc: './clips/blur.jpg',
    credit: SHOWCASE_CREDIT,
    framing: {
      sourceAspect: '16:9',
      outputAspect: '9:16',
      outputResolution: '1080x1920',
      layoutRatioLabel: '100% 16:9 sharp / blurred 9:16 fill',
      captionZone: 'Upper backdrop · 20% Y',
      safeZoneClearance: 'Zero HUD crop · top/bottom UI bars clear',
      fallbackBehavior: 'Zero-crop baseline; never loses minimaps, kill feeds, or wide HUDs',
      cameraMotion: 'Locked full-frame with optional 1.0x -> 1.14x audio-peak punch-zoom',
      regions: [
        {
          id: 'backdrop',
          label: 'Darkened Blur Fill',
          ratio: '9:16 canvas',
          role: 'backdrop',
          sourceRect: { x: 0, y: 0, w: 100, h: 100 },
          outputRect: { x: 0, y: 0, w: 100, h: 100 }
        },
        {
          id: 'gameplay',
          label: 'Full 16:9 Frame',
          ratio: 'Zero crop',
          role: 'gameplay',
          sourceRect: { x: 0, y: 0, w: 100, h: 100 },
          outputRect: { x: 0, y: 34, w: 100, h: 32 }
        },
        {
          id: 'caption',
          label: 'ASS Captions',
          ratio: 'Top safe band',
          role: 'caption',
          outputRect: { x: 10, y: 18, w: 80, h: 10 }
        }
      ]
    }
  },
  {
    id: 'greenscreen',
    displayName: 'Facecam over gameplay',
    shortLabel: 'Facecam PiP',
    tag: 'Optional PiP',
    summary:
      'Frames a detected stationary corner webcam in a rounded dual-bezel PiP bottom-left over 60 Hz tracked gameplay, automatically falling back to Cinema blur if no confident corner cam is present.',
    bestFor: 'Corner-facecam gameplay streams when you prefer a floating PiP overlay',
    cliFlag: '--mode pip',
    timecode: '02:00:50 -> 02:01:24',
    localVideoSrc: './clips/greenscreen.mp4',
    videoSrc: `${SHOWCASE_CDN}/greenscreen.mp4`,
    posterSrc: './clips/greenscreen.jpg',
    credit: SHOWCASE_CREDIT,
    framing: {
      sourceAspect: '16:9',
      outputAspect: '9:16',
      outputResolution: '1080x1920',
      layoutRatioLabel: '100% gameplay + floating corner PiP',
      captionZone: 'Mid-lower safe band · 60% Y',
      safeZoneClearance: 'PiP clamped above TikTok/Reels/Shorts bottom bar',
      fallbackBehavior: 'Auto-falls back to Cinema blur if no stationary corner cam passes gating',
      cameraMotion: '60 Hz ByteTrack gameplay crop + static rounded dual-bezel PiP',
      regions: [
        {
          id: 'gameplay',
          label: 'Full-Bleed Gameplay',
          ratio: '100% canvas',
          role: 'gameplay',
          sourceRect: { x: 30, y: 0, w: 40, h: 100 },
          outputRect: { x: 0, y: 0, w: 100, h: 100 }
        },
        {
          id: 'facecam',
          label: 'Dual-Bezel PiP',
          ratio: '34% width',
          role: 'facecam',
          sourceRect: { x: 2, y: 58, w: 24, h: 36 },
          outputRect: { x: 5, y: 69, w: 36, h: 18 }
        },
        {
          id: 'caption',
          label: 'ASS Captions',
          ratio: 'Above PiP',
          role: 'caption',
          outputRect: { x: 10, y: 56, w: 80, h: 10 }
        }
      ]
    }
  },
  {
    id: 'track',
    displayName: 'Auto-follow camera',
    shortLabel: 'Auto-follow',
    tag: '60 Hz PCHIP',
    summary:
      'Spring-damped virtual camera tracks the active subject across 16:9 footage with deadzone filtering, challenger hysteresis, and instant hard-cut snaps.',
    bestFor: 'IRL streams, vlogs, tutorials, solo commentary',
    cliFlag: '--mode track',
    timecode: '00:34:38 -> 00:35:08',
    localVideoSrc: './clips/track.mp4',
    videoSrc: `${SHOWCASE_CDN}/track.mp4`,
    posterSrc: './clips/track.jpg',
    credit: SHOWCASE_CREDIT,
    framing: {
      sourceAspect: '16:9',
      outputAspect: '9:16',
      outputResolution: '1080x1920',
      layoutRatioLabel: '100% 9:16 dynamic subject crop',
      captionZone: 'Upper safe band · 18% Y',
      safeZoneClearance: 'Universal 9:16 safe-zone clamped (clear of right action rail)',
      fallbackBehavior: 'Smooth center hold when no primary subject is detected',
      cameraMotion: '60 Hz YOLOv11n + ByteTrack PCHIP curve + hard-cut snap',
      regions: [
        {
          id: 'subject',
          label: 'Tracked 9:16 Window',
          ratio: '100% canvas',
          role: 'subject',
          sourceRect: { x: 34, y: 0, w: 32, h: 100 },
          outputRect: { x: 0, y: 0, w: 100, h: 100 }
        },
        {
          id: 'caption',
          label: 'ASS Captions',
          ratio: 'Upper safe band',
          role: 'caption',
          outputRect: { x: 10, y: 15, w: 80, h: 10 }
        }
      ]
    }
  }
];

export const SPEC_METRICS: SpecMetric[] = [
  {
    label: 'Output master',
    value: '1080x1920',
    note: 'NVENC / VideoToolbox / AMF / QSV / VAAPI · -14 LUFS'
  },
  {
    label: 'License',
    value: '100% Free OSS',
    note: 'MIT licensed · zero limits · optional local Ollama/LLM'
  },
  {
    label: 'Layout modes',
    value: '4 styles',
    note: '5 kinetic caption presets + 6 ducked BG presets'
  },
  {
    label: 'Agent interface',
    value: '12 MCP tools',
    note: 'stdio, Streamable HTTP, SSE · Studio UI + OBS Watch'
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

export const STUDIO_SURFACES: StudioSurfaceSpec[] = [
  {
    id: 'studio-ui',
    title: 'Local Studio Web UI',
    badge: 'Offline NLE',
    command: 'quik-clip ui',
    target: 'http://127.0.0.1:8765',
    headline: 'Dark offline NLE workbench on localhost with live visual framing control',
    summary:
      'Launch an offline browser studio at 127.0.0.1:8765 with URL or local file ingest, interactive facecam box selection, safe-zone overlays, gold Top-5 Virality cards, and per-clip re-renders without touching the CLI.',
    highlights: [
      'Drag-to-select facecam box',
      'Safe-Zone overlay toggle',
      'Gold Top-5 Virality cards',
      'Per-clip Tweak & Re-Render',
      'Inline Audio QA'
    ],
    capabilities: [
      {
        label: 'Drag-to-select facecam box',
        detail: 'Draw exact --cam-box coordinates over a live 16:9 frame preview before rendering.'
      },
      {
        label: 'Safe-Zone dead-zone overlay',
        detail: 'Toggle TikTok, Shorts, Reels, or Universal UI dead zones directly on the 9:16 preview.'
      },
      {
        label: 'Gold Top-5 Virality cards',
        detail: 'Inspect 0–100 Virality Score breakdowns (energy, hook, chat, voice bookmark) with Top-5 ranking.'
      },
      {
        label: 'Tweak & Re-Render + Audio QA',
        detail: 'Iterate captions, layout, or trim per clip via /api/rerender and verify LUFS/VAD via /api/inspect-audio.'
      }
    ]
  },
  {
    id: 'obs-watch',
    title: 'OBS Replay Buffer Auto-Clipper',
    badge: 'Background Watcher',
    command: 'quik-clip watch ~/Videos/Replays --mode split --export-kits',
    target: '~/Videos/Replays',
    headline: 'Save a replay hotkey in OBS — get a 9:16 Publish Kit seconds later',
    summary:
      'Runs a lightweight folder watcher against your OBS Replay Buffer directory and automatically renders every saved replay into a captioned 9:16 vertical clip and full Publish Kit in the background.',
    highlights: [
      'Zero-touch OBS hotkey flow',
      'Auto 9:16 + Publish Kit',
      'Persistent watcher state',
      'Local GPU auto-encode'
    ],
    capabilities: [
      {
        label: 'Instant replay trigger',
        detail: 'Detects newly flushed OBS Replay Buffer files once writes settle and queues them automatically.'
      },
      {
        label: 'Ready-to-post Publish Kits',
        detail: 'Outputs .mp4, .cover.jpg, .post.txt, .srt, .fcpxml, .edl, and .kit.zip without manual prompts.'
      },
      {
        label: 'Safe cache maintenance',
        detail: 'Tracks processed replays persistently; quik-clip clean prunes stale scratch while preserving watcher state.'
      },
      {
        label: '100% local hardware encode',
        detail: 'Auto-probes NVENC, VideoToolbox, AMF, QSV, or VAAPI so background renders stay off your game thread.'
      }
    ]
  }
];

export const MASTERING_UPGRADES: MasteringUpgradeSpec[] = [
  {
    id: 'punch-zoom',
    label: 'Audio-peak punch-in zooms',
    badge: 'Single-pass sendcmd',
    flagOrEnv: '--punch-zoom',
    spec: '1.0x -> 1.14x cosine pulse',
    summary:
      'Smooth single-pass cosine zoom pulses fire automatically on reaction and audio-energy spikes with zero extra encode passes.'
  },
  {
    id: 'hdr-tonemap',
    label: 'HDR10 / HLG to SDR BT.709',
    badge: 'Auto color master',
    flagOrEnv: 'auto tonemap',
    spec: 'BT.2020 -> BT.709 SDR',
    summary:
      'Detects HDR10 and HLG gameplay captures automatically and tonemaps to crisp SDR BT.709 so colors never look washed out on mobile feeds.'
  },
  {
    id: 'safe-zones',
    label: '9:16 platform safe zones',
    badge: 'UI dead-zone clamp',
    flagOrEnv: '--safe-zone universal|tiktok|shorts|reels',
    spec: 'Hooks, captions & PiP clamped',
    summary:
      'Keeps top hooks, kinetic captions, and facecam PiP clear of TikTok, YouTube Shorts, and Instagram Reels buttons and caption bars.'
  },
  {
    id: 'streamer-credits',
    label: 'Platform-badged streamer credits',
    badge: 'Auto attribution',
    flagOrEnv: '--credit-platform auto|youtube|twitch|kick',
    spec: 'In-clip vector badge + .post.txt',
    summary:
      'Auto-detects the source channel and platform from VOD or chat metadata, stamping a clean in-clip badge and matching credit line.'
  },
  {
    id: 'post-copy',
    label: 'Configurable .post.txt copy',
    badge: 'Template placeholders',
    flagOrEnv: 'render.post_description / post_extra_lines',
    spec: '{hook} · {credit} · {platform} · {handle}',
    summary:
      'Renders ordered delivery copy: hook, description, extensible CTA/sponsor lines, streamer & music credits, and capped hashtags.'
  },
  {
    id: 'parallel-workers',
    label: 'Parallel clip rendering',
    badge: 'Batch throughput',
    flagOrEnv: '--workers 1..4',
    spec: 'Thread-safe multi-clip encode',
    summary:
      'Encodes multiple winning VOD clips concurrently alongside optional --trim-silence jump-cuts and procedural DMCA-safe --sfx stingers.'
  },
  {
    id: 'llm-assist',
    label: 'Optional LLM story arcs & proofread',
    badge: 'Local Ollama or API',
    flagOrEnv: 'QUIK_CLIP_LLM_BASE_URL',
    spec: 'Story arcs + --proofread-captions',
    summary:
      'Connect local Ollama, OpenAI, DeepSeek, or Gemini to select complete funny/clutch arcs, craft hooks, and proofread low-confidence Whisper words.'
  }
];

export const PIPELINE_STAGES: PipelineStageSpec[] = [
  {
    step: '01',
    title: 'Ingest & signal fusion',
    detail:
      'Probes local OBS captures or stream URLs, extracts 16 kHz audio, live chat, YouTube heatmaps, and PySceneDetect cuts, and writes pipeline_stamp.json so reruns skip completed stages.',
    artifacts: ['16 kHz WAV', 'chat / heatmap', 'pipeline_stamp.json']
  },
  {
    step: '02',
    title: 'Virality scoring & arc selection',
    detail:
      'Scores sliding windows (0.65 mean + 0.35 peak) across RMS dBFS, Silero VAD, emote-weighted chat spikes, Whisper ASR, "Clip It!" voice bookmarks, and optional LLM story arcs — ranking unlimited viral clips (0–100) with Top 5 highlighted.',
    artifacts: ['0–100 Virality Score', 'Top-5 highlights', 'sentence snap']
  },
  {
    step: '03',
    title: 'Vertical reframing & camera',
    detail:
      'Applies stationary corner-cam gating for Smart Split (35/65) with automatic Cinema blur fallback, plus optional dual-bezel PiP, 60 Hz YOLOv11-ByteTrack PCHIP tracking, platform safe-zone clamping, and 1.0x -> 1.14x punch-in zooms.',
    artifacts: ['split (default)', 'blur (fallback)', 'pip', 'track', 'dynamic (exp)']
  },
  {
    step: '04',
    title: 'Single-pass master & Publish Kit',
    detail:
      'Burns kinetic word-synced ASS captions (5 presets), tonemaps HDR10/HLG to SDR BT.709, masters audio to -14 LUFS with sidechain-ducked BG presets, renders across --workers 1..4, and bundles the full NLE Publish Kit.',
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

# Or install CLI, Studio UI, OBS watcher, and MCP globally
uv tool install quik-clip-mcp
quik-clip --version
quik-clip check --json`
  },
  {
    id: 'studio',
    label: 'Studio & Watch',
    hint: 'Local Web UI + OBS Replay Buffer',
    code: `# Launch the offline dark NLE Studio at http://127.0.0.1:8765
quik-clip ui

# Watch OBS Replay Buffer saves and auto-render 9:16 Publish Kits
quik-clip watch ~/Videos/Replays --mode split --export-kits`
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

# Render 9:16 clips with safe-zones, punch-zoom, parallel workers, and Publish Kits
quik-clip run /abs/path/stream.mp4 \\
  --mode split \\
  --caption-style hormozi \\
  --safe-zone universal \\
  --workers 2 \\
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
  { name: 'check_health', access: 'Read', summary: 'GPU/HW encoders, FFmpeg, yt-dlp, Whisper, and YOLO model cache check' },
  { name: 'get_config', access: 'Read', summary: '9-section config JSON with API keys redacted' },
  { name: 'list_styles', access: 'Read', summary: 'All 4 vertical layout modes, 5 caption presets, and 6 DMCA-safe audio presets' },
  { name: 'list_recordings', access: 'Read', summary: 'Scan local OBS capture folder newest-first (stdio only)' },
  { name: 'detect_highlights', access: 'Read', summary: 'Rank [start, end] clip windows with 0–100 Virality Score without rendering' },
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
    headline: 'Emote-weighted chat replay with zero upfront full-VOD downloads',
    summary:
      'Give your AI agent or CLI a Twitch VOD URL. QuiK-Clip fetches the complete .chat.json replay via TwitchDownloaderCLI, scores emote spikes (2.5–3x) with bot filtering, and downloads only the winning 1080p60 slices.',
    agentPrompt:
      'Scan https://www.twitch.tv/videos/2345678901 for Top 5 viral highlights, then render in Smart Split with hormozi captions and Publish Kits.',
    cliCommand:
      'quik-clip run "https://www.twitch.tv/videos/2345678901" --mode split --caption-style hormozi --export-kits',
    steps: [
      {
        step: '01',
        title: 'Send Twitch VOD URL',
        toolCall: 'check_health() -> detect_highlights(source)',
        detail:
          'Checks local HW encoders, pulls lightweight 16 kHz audio, and invokes TwitchDownloaderCLI for the full timestamped .chat.json replay.',
        artifacts: ['16 kHz WAV', '.chat.json', 'no full video DL']
      },
      {
        step: '02',
        title: 'Review Top-5 Virality picks',
        toolCall: 'detect_highlights -> 0–100 Virality',
        detail:
          'Returns ranked [start, end] timestamps scored from emote spikes, Silero VAD peaks, Whisper transcripts, and "Clip It!" voice cues before encoding.',
        artifacts: ['Top-5 ranked', 'Virality breakdown', 'hook preview']
      },
      {
        step: '03',
        title: 'Render winners & verify QA',
        toolCall: 'submit_clip_job() -> get_job_status() -> inspect_audio()',
        detail:
          'Slices only winning windows via yt-dlp --download-sections, renders Smart Split 9:16 Publish Kits, and runs optional inline Audio QA.',
        artifacts: ['--download-sections', '9:16 Publish Kits', 'Audio QA']
      }
    ],
    signals: [
      {
        label: 'Chat spike velocity',
        note: 'TwitchDownloaderCLI · emotes 2.5–3x',
        weight: 0.96,
        emphasis: 'primary'
      },
      {
        label: 'Whisper ASR & voice cues',
        note: 'Sentence snap + "Clip It!" bookmarks',
        weight: 0.88,
        emphasis: 'secondary'
      },
      {
        label: 'Audio RMS & Silero VAD',
        note: 'Speech bursts & reaction peaks',
        weight: 0.84,
        emphasis: 'secondary'
      },
      {
        label: 'Scene cut boundaries',
        note: 'PySceneDetect instant camera snaps',
        weight: 0.72,
        emphasis: 'muted'
      }
    ]
  },
  {
    id: 'youtube',
    label: 'YouTube VOD',
    badge: 'Supported',
    headline: 'Zero-OOM Most-Replayed heatmap fast-path for multi-hour streams',
    summary:
      'Pass any YouTube VOD link. probe_url_metadata() activates the zero-OOM Most-Replayed heatmap fast-path on long VODs (>1h without live chat, or >2h with heatmap) so multi-GB downloads are skipped completely.',
    tradeoffNote:
      'YouTube VODs often lack downloadable live chat replay, so Twitch VODs deliver higher chat-spike precision.',
    agentPrompt:
      'Find the Top 5 moments from https://www.youtube.com/watch?v=qSyo5d-dVzA and render Smart Split clips with Publish Kits.',
    cliCommand:
      'quik-clip run "https://www.youtube.com/watch?v=qSyo5d-dVzA" --mode split --caption-style wordpop --export-kits',
    steps: [
      {
        step: '01',
        title: 'Probe heatmap fast-path',
        toolCall: 'probe_url_metadata(source)',
        detail:
          'Reads Most-Replayed peaks directly from VOD metadata on long streams (>1h without chat or >2h with heatmap), skipping multi-GB source fetches.',
        artifacts: ['heatmap JSON', 'zero-OOM fast-path', 'auto-subs']
      },
      {
        step: '02',
        title: 'Confirm Top-5 windows',
        toolCall: 'detect_highlights(source)',
        detail:
          'Blends Most-Replayed spikes with audio-only RMS, Silero VAD speech maps, and Whisper word alignment to surface Top-5 clip candidates.',
        artifacts: ['Top-5 Virality', '16 kHz WAV', 'Whisper JSON']
      },
      {
        step: '03',
        title: 'Slice & export Publish Kits',
        toolCall: 'submit_clip_job() / render_segment()',
        detail:
          'Pulls only winning timestamp ranges via yt-dlp --download-sections, reframes to 9:16 with safe zones, and delivers full Publish Kits.',
        artifacts: ['--download-sections', '9:16 .mp4', '.kit.zip']
      }
    ],
    signals: [
      {
        label: 'Most-Replayed heatmap',
        note: 'Zero-OOM fast-path on long VODs',
        weight: 0.92,
        emphasis: 'primary'
      },
      {
        label: 'Audio RMS & Silero VAD',
        note: 'Lightweight audio-only hype score',
        weight: 0.86,
        emphasis: 'secondary'
      },
      {
        label: 'Whisper ASR & voice cues',
        note: 'Word-level sentence alignment',
        weight: 0.84,
        emphasis: 'secondary'
      },
      {
        label: 'Live chat / auto-subs',
        note: 'Used automatically when available',
        weight: 0.44,
        emphasis: 'muted'
      }
    ]
  }
];
