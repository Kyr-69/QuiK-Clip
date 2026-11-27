export type ReframeModeId = 'greenscreen' | 'track' | 'split' | 'blur' | 'dual';

export interface ReframeModeSpec {
  id: ReframeModeId;
  name: string;
  displayName: string;
  shortLabel: string;
  badge: string;
  tagline: string;
  description: string;
  bestFor: string;
  howItLooks: string;
  cliFlag: string;
  accent: '#FF0033' | '#9146FF';
  videoSrc: string;
  sampleHook: string;
  sampleCaption: [string, string, string];
}

export const REFRAME_MODES: ReframeModeSpec[] = [
  {
    id: 'greenscreen',
    name: 'greenscreen',
    displayName: 'Facecam Over Gameplay',
    shortLabel: 'Facecam PiP',
    badge: 'DEFAULT STYLE',
    tagline: 'Clean rounded facecam box floating over full-screen vertical gameplay.',
    description:
      'Detects your webcam corner automatically and frames it inside a clean rounded picture-in-picture box with a crisp border and soft shadow over tracked vertical gameplay.',
    bestFor: 'Gaming streams, live reactions, and commentary',
    howItLooks:
      'Full vertical gameplay fills the screen, your rounded facecam PiP box floats bottom-left with a subtle border and drop shadow, and bold captions sit right where viewers look.',
    cliFlag: '--mode greenscreen',
    accent: '#FF0033',
    videoSrc: './clips/greenscreen.mp4',
    sampleHook: 'NO WAY HE HIT THAT',
    sampleCaption: ['CLIP', 'THAT', 'NOW!']
  },
  {
    id: 'track',
    name: 'track',
    displayName: 'Auto-Follow',
    shortLabel: 'Auto-Follow',
    badge: 'SMART CAMERA',
    tagline: 'Smoothly follows the speaker or action so nothing gets cut off.',
    description:
      'Automatically glides across your widescreen video to keep whoever is talking or moving right in the center of the vertical frame.',
    bestFor: 'IRL streams, vlogs, tutorials, and solo commentary',
    howItLooks:
      'Steady, natural camera movement that tracks the action and resets cleanly whenever the scene cuts.',
    cliFlag: '--mode track',
    accent: '#9146FF',
    videoSrc: './clips/track.mp4',
    sampleHook: '1V4 FINAL CIRCLE',
    sampleCaption: ['HOLD', 'THE', 'ANGLE']
  },
  {
    id: 'split',
    name: 'split',
    displayName: 'Cam + Game Stack',
    shortLabel: 'Cam + Game',
    badge: 'CLASSIC STACK',
    tagline: 'Your facecam on top, full gameplay underneath.',
    description:
      'Spots your webcam corner automatically and stacks your full reaction above the gameplay—the classic Short layout in one click.',
    bestFor: 'Twitch VODs, horror games, and big reaction moments',
    howItLooks:
      'Your facecam fills the top deck so viewers catch every reaction, with the main action framed clearly below.',
    cliFlag: '--mode split',
    accent: '#9146FF',
    videoSrc: './clips/split.mp4',
    sampleHook: 'CHAT LOST IT',
    sampleCaption: ['WAIT', 'FOR', 'IT...']
  },
  {
    id: 'blur',
    name: 'blur',
    displayName: 'Cinema Blur',
    shortLabel: 'Cinema Blur',
    badge: 'FULL WIDESCREEN',
    tagline: 'Keeps the full wide shot centered over a soft blurred backdrop.',
    description:
      'Shows your entire widescreen frame without cropping out minimaps, scoreboards, or slides, framed over a matching blurred background.',
    bestFor: 'HUD-heavy games, esports plays, slides, and cinematic clips',
    howItLooks:
      'Zero edges cut off—the full horizontal shot stays sharp in the middle with clean room above and below for titles and captions.',
    cliFlag: '--mode blur',
    accent: '#9146FF',
    videoSrc: './clips/blur.mp4',
    sampleHook: 'FULL HUD CLUTCH',
    sampleCaption: ['LOOK', 'AT', 'MINIMAP']
  },
  {
    id: 'dual',
    name: 'dual',
    displayName: 'Two-Person Split',
    shortLabel: 'Two-Person',
    badge: 'PODCAST & CO-OP',
    tagline: 'Side-by-side guests stacked cleanly for debates and podcasts.',
    description:
      'Finds both hosts or guests automatically and arranges them into a clean top-and-bottom vertical split so nobody gets cropped out.',
    bestFor: 'Podcasts, interviews, co-op streams, and hot-take debates',
    howItLooks:
      'Balanced 50/50 vertical stack with word-by-word captions sitting cleanly across the center line.',
    cliFlag: '--mode dual',
    accent: '#9146FF',
    videoSrc: './clips/dual.mp4',
    sampleHook: 'HOT TAKE DEBATE',
    sampleCaption: ['WAIT', 'WHAT', 'BRO?!']
  }
];

export interface PipelineStage {
  id: string;
  step: string;
  title: string;
  subtitle: string;
  summary: string;
  details: string[];
  highlights: string[];
  resultLabel: string;
}

export const PIPELINE_STAGES: PipelineStage[] = [
  {
    id: 'source',
    step: '01',
    title: 'Drop a video or link',
    subtitle: 'YouTube, Twitch, or local file',
    summary:
      'Start with a video saved on your PC or paste a YouTube or Twitch link—even for multi-hour streams, you never have to download the whole broadcast first.',
    details: [
      'Works with standard MP4 and MKV recordings as well as direct YouTube and Twitch links.',
      'Grabs only the exact moments you need from long streams instead of waiting on huge multi-gigabyte downloads.',
      'Optional silence trimming clears out dead air and AFK pauses before clipping starts.'
    ],
    highlights: ['YouTube & Twitch Links', 'MP4 & MKV Files', 'Skip Full Downloads', 'Optional Dead-Air Trim'],
    resultLabel: 'Your stream or video queued up in seconds'
  },
  {
    id: 'signals',
    step: '02',
    title: 'Find the hype moments',
    subtitle: 'Voice, chat & replay peaks',
    summary:
      'QuiK-Clip listens for laughs, clutch callouts, chat bursts, and YouTube replay spikes so you never have to scrub through hours of footage by hand.',
    details: [
      'Spots sudden jumps in voice energy and game audio where the excitement peaks.',
      'Transcribes every spoken word automatically so it catches jokes, punchlines, and big reactions.',
      'Reads YouTube most-replayed heatmaps and live chat spikes to find what viewers loved most.'
    ],
    highlights: ['Voice & Hype Detection', 'Word-Level Transcript', 'Replay Heatmaps', 'Live Chat Bursts'],
    resultLabel: 'A map of your highest-energy stream moments'
  },
  {
    id: 'selection',
    step: '03',
    title: 'Pick the best clips',
    subtitle: 'Clean cuts & auto hooks',
    summary:
      'Ranks your strongest moments automatically, trims each clip cleanly on natural pauses and scene changes, and writes a punchy hook headline for the top.',
    details: [
      'Selects the top non-overlapping highlights so every exported Short feels fresh and distinct.',
      'Snaps the start and end of each clip to natural sentence pauses and scene cuts—no awkward mid-word trims.',
      'Auto-writes a short, scroll-stopping hook headline when you do not pass a custom one.'
    ],
    highlights: ['Top Ranked Moments', 'Natural Pause Cuts', 'No Mid-Word Trims', 'Auto Hook Headline'],
    resultLabel: 'Your best highlights timed and titled'
  },
  {
    id: 'reframe',
    step: '04',
    title: 'Frame for vertical',
    subtitle: '5 ready-to-post 9:16 styles',
    summary:
      'Turns widescreen 16:9 footage into sharp 1080×1920 vertical video using any of 5 creator layouts—with zero manual keyframing.',
    details: [
      'Choose from Facecam Over Gameplay, Auto-Follow, Cam + Game Stack, Cinema Blur, or Two-Person Split.',
      'Smooth smart tracking follows your face or the action without shaky or distracting jumps.',
      'Exports true 1080×1920 vertical HD with crisp proportions and zero squished video.'
    ],
    highlights: ['Facecam Over Gameplay', 'Smooth Auto-Follow', '5 Creator Layouts', 'True 1080×1920 HD'],
    resultLabel: 'Vertical 9:16 clips framed for mobile feeds'
  },
  {
    id: 'render',
    step: '05',
    title: 'Add captions, music & export',
    subtitle: 'Post-ready Shorts & Reels',
    summary:
      'Burns in highlighted word-by-word captions, blends copyright-safe background music that dips when you speak, balances audio volume, and exports fast on your GPU.',
    details: [
      'Word-by-word karaoke captions stay tightly synced to your speech and pop on every beat.',
      '6 copyright-safe background music vibes automatically lower their volume while you talk so your voice stays clear.',
      'Balanced platform-ready volume and fast GPU export give you ready-to-upload MP4 files plus attribution credits.'
    ],
    highlights: ['Word-by-Word Captions', '6 Safe Music Vibes', 'Auto Voice Ducking', 'Fast GPU Export'],
    resultLabel: 'Ready-to-post MP4 Shorts + music credits'
  }
];

export interface BgPreset {
  id: string;
  label: string;
  vibe: string;
  tag: string;
}

export const BG_PRESETS: BgPreset[] = [
  { id: 'chill_ukulele', label: 'Chill Ukulele', vibe: 'Warm acoustic feel for everyday clips', tag: 'Default' },
  { id: 'cozy_lofi', label: 'Cozy Lo-Fi', vibe: 'Relaxed study & chill stream beats', tag: 'Lo-Fi' },
  { id: 'ambient_brown', label: 'Soft Brown Noise', vibe: 'Gentle low backdrop, zero distraction', tag: 'Subtle' },
  { id: 'ambient_rain', label: 'Soft Rain', vibe: 'Cozy rain & soft vinyl texture', tag: 'Calm' },
  { id: 'comedy_gaming', label: 'Playful Gaming', vibe: 'Upbeat energy for funny moments', tag: 'Upbeat' },
  { id: 'dreamy_ambient', label: 'Dreamy Ambient', vibe: 'Soft guitar & atmospheric pads', tag: 'Cinematic' }
];

export interface McpToolSpec {
  name: string;
  access: 'READ' | 'WRITE';
  signature: string;
  description: string;
  returns: string;
}

export const MCP_TOOLS: McpToolSpec[] = [
  {
    name: 'check_health',
    access: 'READ',
    signature: 'check_health()',
    description: 'Verifies CUDA GPU availability, PyTorch, FFmpeg, yt-dlp, faster-whisper, and pipeline binary readiness.',
    returns: '{ ok, torch, cuda, gpu, tools }'
  },
  {
    name: 'get_config',
    access: 'READ',
    signature: 'get_config()',
    description: 'Returns the live 10-section resolved config.json with server.api_keys automatically redacted.',
    returns: '{ ok, config }'
  },
  {
    name: 'detect_highlights',
    access: 'READ',
    signature: 'detect_highlights(source, overrides?)',
    description: 'Scores audio, transcript hooks, scenes, and heatmaps to preview ranked [start, end] candidates without rendering.',
    returns: '{ ok, source, duration, candidates }'
  },
  {
    name: 'submit_clip_job',
    access: 'WRITE',
    signature: 'submit_clip_job(source, mode?, max_clips?, overrides?)',
    description: 'Enqueues an async multi-clip render job in the SQLite WAL queue with bounded workers and monthly tier quotas.',
    returns: '{ ok, job_id, status, user_id, tier }'
  },
  {
    name: 'get_job_status',
    access: 'READ',
    signature: 'get_job_status(job_id)',
    description: 'Polls live job progress, rendered MP4 paths, music credits, and authenticated download_url links.',
    returns: '{ ok, job_id, status, progress, result }'
  },
  {
    name: 'list_jobs',
    access: 'READ',
    signature: 'list_jobs(user_id?, limit?, tier?)',
    description: 'Lists recent tenant-scoped clipping jobs alongside remaining monthly tier quota accounting.',
    returns: '{ ok, jobs, quota }'
  },
  {
    name: 'render_segment',
    access: 'WRITE',
    signature: 'render_segment(source, start, end, mode?, hook?, bg_music?, overrides?)',
    description: 'Synchronously renders one exact [start, end] 9:16 vertical clip with per-call deep config overrides.',
    returns: '{ ok, clip, meta, music_credit, hook, mode }'
  }
];

export interface CodeTab {
  id: string;
  label: string;
  badge: string;
  filename: string;
  language: string;
  description: string;
  code: string;
}

export const QUICKSTART_TABS: CodeTab[] = [
  {
    id: 'cli',
    label: 'CLI',
    badge: 'LOCAL',
    filename: 'terminal — clip.py run',
    language: 'bash',
    description: 'Render 1080x1920 vertical shorts from any MP4 or URL with Facecam Over Gameplay and Cozy Lo-Fi background music.',
    code: `# 1. Verify CUDA, FFmpeg, YOLOv11, and faster-whisper readiness
uv run python clip.py check

# 2. Run automated highlight detection + 9:16 vertical render
uv run python clip.py run input.mp4 \
  --mode greenscreen \
  --bg-preset cozy_lofi

# 3. Full studio options (custom hook banner + handle)
uv run python clip.py run input.mp4 \
  --mode greenscreen \
  --bg-preset cozy_lofi \
  --whisper small \
  --overlay hyperframes \
  --handle '@dropzoneclips' \
  --len 30 --top 3`
  },
  {
    id: 'mcp',
    label: 'Hermes MCP',
    badge: '7 TOOLS',
    filename: '~/.hermes/config.yaml — quik-clip server',
    language: 'yaml',
    description: 'Expose QuiK-Clip directly to Hermes Agent (or Claude Desktop / Cursor) over stdio with 7 self-documenting tools and 2 resources.',
    code: `mcp_servers:
  quik-clip:
    command: uv
    args:
      - "--directory"
      - "/mnt/storage/QuiK clip/CLIPPING"
      - "run"
      - "dropzone-clipper-mcp"

# Exposed MCP Tools (7):
#   check_health       get_config         detect_highlights
#   submit_clip_job    get_job_status     list_jobs
#   render_segment
# Resources: dropzone://guide · dropzone://config`
  },
  {
    id: 'http',
    label: 'Remote HTTP',
    badge: 'STREAMABLE',
    filename: 'streamable-http — Bearer Auth',
    language: 'bash',
    description: 'Run the same FastMCP server remotely over Streamable HTTP with Bearer token tenant isolation and /downloads/{filename}.',
    code: `export DROPZONE_API_KEYS_JSON='{"dz_live_secret": {"user_id": "creator1", "tier": "pro"}}'
export DROPZONE_PUBLIC_BASE_URL="https://clip.example.com"

uv --directory "/mnt/storage/QuiK clip/CLIPPING" run dropzone-clipper-mcp \
  --transport streamable-http \
  --host 0.0.0.0 \
  --port 8000 \
  --stateless`
  },
  {
    id: 'vod',
    label: '2h+ VOD',
    badge: 'ZERO-WAIT',
    filename: 'livestream — section-first workflow',
    language: 'bash',
    description: 'Skip downloading multi-gigabyte VODs: pull audio/subs to spot peaks, then slice only candidate 35s windows via yt-dlp.',
    code: `# 1. Grab lightweight audio + auto-subs for fast energy scanning
yt-dlp -x --audio-format m4a --write-auto-sub --sub-lang en \
  --sub-format json3 -o 'work/vod.%(ext)s' "https://youtube.com/watch?v=..."

# 2. Slice only the target 35s highlight window at 1080p60
uv run python clip.py run "https://youtube.com/watch?v=..." \
  --section '*815-850' \
  --mode greenscreen \
  --bg-preset chill_ukulele \
  --top 1`
  }
];

export const TECH_STACK = [
  { name: 'YOLOv11', role: 'Subject & facecam vision', accent: '#9146FF' },
  { name: 'faster-whisper', role: 'Word-level captions', accent: '#FF0033' },
  { name: 'ByteTrack', role: 'Smooth camera follow', accent: '#9146FF' },
  { name: 'FFmpeg', role: 'Video & audio engine', accent: '#F4F4F5' },
  { name: 'NVENC', role: 'Fast GPU export', accent: '#FF0033' },
  { name: 'FastMCP', role: 'AI agent connection', accent: '#9146FF' },
  { name: 'PySceneDetect', role: 'Smart scene cuts', accent: '#F4F4F5' },
  { name: 'yt-dlp', role: 'Stream link import', accent: '#FF0033' }
];
