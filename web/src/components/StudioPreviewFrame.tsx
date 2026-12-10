import { useEffect, useRef, useState, type MouseEvent } from 'react';
import { Pause, Play, Volume2, VolumeX } from 'lucide-react';
import {
  HERO_DEFAULT_MODE,
  type ReframeModeSpec,
  type StreamerCredit
} from '@/data/quikClipData';

export type SafeZonePreset = 'off' | 'universal' | 'tiktok' | 'shorts' | 'reels';

interface SafeZoneGeometry {
  label: string;
  topPct: number;
  bottomPct: number;
  rightPct: number;
  railTopPct: number;
  railBottomPct: number;
}

const SAFE_ZONE_SPECS: Record<Exclude<SafeZonePreset, 'off'>, SafeZoneGeometry> = {
  universal: {
    label: 'Universal safe zone',
    topPct: 13,
    bottomPct: 22,
    rightPct: 18,
    railTopPct: 42,
    railBottomPct: 22
  },
  tiktok: {
    label: 'TikTok safe zone',
    topPct: 12,
    bottomPct: 21,
    rightPct: 17,
    railTopPct: 44,
    railBottomPct: 21
  },
  shorts: {
    label: 'Shorts safe zone',
    topPct: 11,
    bottomPct: 20,
    rightPct: 18,
    railTopPct: 46,
    railBottomPct: 20
  },
  reels: {
    label: 'Reels safe zone',
    topPct: 14,
    bottomPct: 23,
    rightPct: 16,
    railTopPct: 48,
    railBottomPct: 23
  }
};

const PLATFORM_LABELS: Record<StreamerCredit['platform'], string> = {
  youtube: 'YouTube',
  twitch: 'Twitch',
  kick: 'Kick'
};

function PlatformIcon({ platform }: { platform: StreamerCredit['platform'] }) {
  if (platform === 'youtube') {
    return (
      <svg
        viewBox="0 0 20 14"
        className="h-3.5 w-5 shrink-0"
        fill="none"
        aria-hidden="true"
      >
        <rect width="20" height="14" rx="3.2" fill="#FF0033" />
        <path d="M8 4.1L13.4 7L8 9.9V4.1Z" fill="#FFFFFF" />
      </svg>
    );
  }
  if (platform === 'twitch') {
    return (
      <svg
        viewBox="0 0 16 16"
        className="h-3.5 w-3.5 shrink-0"
        fill="none"
        aria-hidden="true"
      >
        <path
          d="M2.5 1L1 4v9.5h3.5V15l2-1.5H9l4.5-4.5V1H2.5zm9.5 7.3L10 10.3H7.2l-1.7 1.4v-1.4H3V2.5h9v5.8z"
          fill="#9146FF"
        />
        <path d="M9.5 4.5H10.8V8H9.5V4.5ZM6.5 4.5H7.8V8H6.5V4.5Z" fill="#FFFFFF" />
      </svg>
    );
  }
  return (
    <svg
      viewBox="0 0 16 16"
      className="h-3.5 w-3.5 shrink-0"
      fill="none"
      aria-hidden="true"
    >
      <rect width="16" height="16" rx="3" fill="#53FC18" />
      <path
        d="M4.5 3.5H7V6.8L9.8 3.5H12.5L9.3 7.3L12.7 12.5H9.9L7.6 8.8L7 9.5V12.5H4.5V3.5Z"
        fill="#09080C"
      />
    </svg>
  );
}

function SafeZoneHud({ preset }: { preset: Exclude<SafeZonePreset, 'off'> }) {
  const spec = SAFE_ZONE_SPECS[preset];

  return (
    <div
      className="pointer-events-none absolute inset-0 z-[15]"
      aria-hidden="true"
    >
      {/* Top platform header dead zone */}
      <div
        className="absolute inset-x-0 top-0 border-b border-dashed border-accent-border bg-accent-soft"
        style={{ height: `${spec.topPct}%` }}
      />

      {/* Right action rail dead zone */}
      <div
        className="absolute right-0 border-y border-l border-dashed border-gold-border bg-gold-soft"
        style={{
          width: `${spec.rightPct}%`,
          top: `${spec.railTopPct}%`,
          bottom: `${spec.railBottomPct}%`
        }}
      />

      {/* Bottom caption & nav bar dead zone */}
      <div
        className="absolute inset-x-0 bottom-0 border-t border-dashed border-accent-border bg-accent-soft"
        style={{ height: `${spec.bottomPct}%` }}
      />

      {/* Safe inner frame boundary */}
      <div
        className="absolute left-2.5 rounded-md border border-verified-border"
        style={{
          top: `calc(${spec.topPct}% + 4px)`,
          bottom: `calc(${spec.bottomPct}% + 4px)`,
          right: `calc(${spec.rightPct}% + 4px)`
        }}
      >
        <span className="absolute left-2 top-2 rounded bg-bg-base/90 px-1.5 py-0.5 font-mono text-[10px] font-medium text-verified-text">
          {spec.label}
        </span>
      </div>
    </div>
  );
}

function getPrefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return false;
  }
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

interface StudioPreviewFrameProps {
  mode: ReframeModeSpec;
  safeZone?: SafeZonePreset;
}

export function StudioPreviewFrame({
  mode,
  safeZone = 'off'
}: StudioPreviewFrameProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [prefersReducedMotion, setPrefersReducedMotion] = useState<boolean>(
    getPrefersReducedMotion
  );
  const [isMuted, setIsMuted] = useState(true);
  const [isPlaying, setIsPlaying] = useState<boolean>(() => !getPrefersReducedMotion());
  const [hasVideoFrame, setHasVideoFrame] = useState(false);

  const isLocalPreview =
    import.meta.env.DEV ||
    (typeof window !== 'undefined' &&
      (window.location.hostname === 'localhost' ||
        window.location.hostname === '127.0.0.1'));

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return;
    }
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onChange = (event: MediaQueryListEvent) => {
      setPrefersReducedMotion(event.matches);
      if (event.matches && videoRef.current) {
        videoRef.current.pause();
        setIsPlaying(false);
      }
    };
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  useEffect(() => {
    setHasVideoFrame(false);
    const video = videoRef.current;
    if (!video) return;
    video.muted = isMuted;

    if (prefersReducedMotion) {
      video.pause();
      setIsPlaying(false);
      return;
    }

    const playPromise = video.play();
    if (playPromise !== undefined) {
      playPromise
        .then(() => {
          setIsPlaying(true);
        })
        .catch(() => {
          if (!video.muted) {
            video.muted = true;
            setIsMuted(true);
            video
              .play()
              .then(() => setIsPlaying(true))
              .catch(() => setIsPlaying(false));
          } else {
            setIsPlaying(false);
          }
        });
    }
  }, [mode.id, prefersReducedMotion]);

  const handleTogglePlay = (event: MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    const video = videoRef.current;
    if (!video) return;

    if (video.paused) {
      video
        .play()
        .then(() => setIsPlaying(true))
        .catch(() => setIsPlaying(false));
    } else {
      video.pause();
      setIsPlaying(false);
    }
  };

  const handleToggleMute = (event: MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    const video = videoRef.current;
    const nextMuted = video ? !video.muted : !isMuted;
    setIsMuted(nextMuted);
    if (video) {
      video.muted = nextMuted;
      if (video.paused && !prefersReducedMotion) {
        video
          .play()
          .then(() => setIsPlaying(true))
          .catch(() => {});
      }
    }
  };

  return (
    <div className="relative flex aspect-[9/16] w-full flex-col justify-between overflow-hidden rounded-xl border border-border-hover bg-bg-base text-text-primary shadow-[inset_0_1px_0_rgba(255,255,255,0.16),inset_0_0_0_1px_rgba(255,255,255,0.05)]">
      {/* Immediate LCP-priority poster layer so frame 1 paints at 0ms with zero CLS */}
      <img
        src={mode.posterSrc}
        alt=""
        aria-hidden="true"
        width={1080}
        height={1920}
        fetchPriority={mode.id === HERO_DEFAULT_MODE ? 'high' : 'auto'}
        decoding={mode.id === HERO_DEFAULT_MODE ? 'sync' : 'async'}
        className={`pointer-events-none absolute inset-0 h-full w-full object-cover transition-opacity duration-200 ${
          hasVideoFrame && isPlaying ? 'opacity-0' : 'opacity-100'
        }`}
      />

      {/* Single mounted <video> element on the page */}
      <video
        key={mode.id}
        ref={videoRef}
        width={1080}
        height={1920}
        poster={mode.posterSrc}
        autoPlay={!prefersReducedMotion}
        muted={isMuted}
        loop
        playsInline
        preload="metadata"
        onPlaying={() => {
          setHasVideoFrame(true);
          setIsPlaying(true);
        }}
        onPause={() => setIsPlaying(false)}
        aria-label={`${mode.displayName} 9:16 vertical clip preview`}
        className="absolute inset-0 h-full w-full object-cover"
      >
        {isLocalPreview && <source src={mode.localVideoSrc} type="video/mp4" />}
        <source src={mode.videoSrc} type="video/mp4" />
      </video>

      {/* Subtle calibrated broadcast monitor inner glass specular reflection */}
      <div
        className="pointer-events-none absolute inset-0 z-[5] rounded-[inherit] bg-[linear-gradient(155deg,rgba(255,255,255,0.09)_0%,transparent_28%)] ring-1 ring-inset ring-white/10"
        aria-hidden="true"
      />

      {/* Safe-Zone dead-zone visualization overlay */}
      {safeZone !== 'off' && <SafeZoneHud preset={safeZone} />}

      {/* Neutral top scrim for HUD legibility */}
      <div
        className="pointer-events-none absolute inset-x-0 top-0 z-10 h-20 bg-gradient-to-b from-bg-base/85 to-transparent"
        aria-hidden="true"
      />

      {/* Top monitor HUD bar */}
      <div className="relative z-20 flex items-center justify-between gap-2 p-2.5">
        <div className="pointer-events-none inline-flex items-center gap-1.5 rounded-lg border border-border-hover bg-bg-base/85 px-2 py-1.5 backdrop-blur-sm">
          <span className="rec-dot" aria-hidden="true" />
          <span className="whitespace-nowrap font-mono text-[11px] tracking-[-0.02em] tabular text-text-primary">
            {mode.timecode}
          </span>
        </div>

        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            onClick={handleTogglePlay}
            aria-label={isPlaying ? 'Pause clip preview' : 'Play clip preview'}
            aria-pressed={isPlaying}
            className="inline-flex h-11 w-11 min-h-[44px] min-w-[44px] shrink-0 cursor-pointer items-center justify-center rounded-lg border border-border-hover bg-bg-base/85 text-text-primary backdrop-blur-sm transition-colors duration-150 hover:border-border-strong hover:bg-bg-elevated focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
          >
            {isPlaying ? (
              <Pause className="h-4 w-4 text-text-primary" strokeWidth={1.75} aria-hidden="true" />
            ) : (
              <Play className="h-4 w-4 text-text-primary" strokeWidth={1.75} aria-hidden="true" />
            )}
          </button>

          <button
            type="button"
            onClick={handleToggleMute}
            aria-label={isMuted ? 'Unmute clip preview' : 'Mute clip preview'}
            aria-pressed={!isMuted}
            className="inline-flex h-11 w-11 min-h-[44px] min-w-[44px] shrink-0 cursor-pointer items-center justify-center rounded-lg border border-border-hover bg-bg-base/85 text-text-primary backdrop-blur-sm transition-colors duration-150 hover:border-border-strong hover:bg-bg-elevated focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
          >
            {isMuted ? (
              <VolumeX className="h-4 w-4 text-text-secondary" strokeWidth={1.75} aria-hidden="true" />
            ) : (
              <Volume2 className="h-4 w-4 text-text-primary" strokeWidth={1.75} aria-hidden="true" />
            )}
          </button>
        </div>
      </div>

      {/* Reduced-motion / paused centered play cue */}
      {!isPlaying && (
        <div className="pointer-events-none relative z-20 flex flex-1 items-center justify-center">
          <button
            type="button"
            onClick={handleTogglePlay}
            aria-label="Play clip preview"
            className="pointer-events-auto inline-flex h-12 min-h-[44px] min-w-[44px] cursor-pointer items-center gap-2 rounded-full border border-border-strong bg-bg-base/90 px-4 text-xs font-medium text-text-primary backdrop-blur-md transition-colors duration-150 hover:bg-bg-elevated focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
          >
            <Play className="h-4 w-4 fill-current text-accent" strokeWidth={1.5} aria-hidden="true" />
            <span>Play clip</span>
          </button>
        </div>
      )}

      {/* Bottom scrim + platform-badged streamer credit */}
      <div
        className="media-scrim-bottom pointer-events-none absolute inset-x-0 bottom-0 z-10 h-20"
        aria-hidden="true"
      />

      <div className="relative z-20 flex items-end justify-between gap-2 p-2.5">
        {mode.credit ? (
          <a
            href={mode.credit.channelUrl}
            target="_blank"
            rel="noopener noreferrer"
            onClick={event => event.stopPropagation()}
            className="inline-flex min-h-[44px] max-w-full items-center gap-2 rounded-lg border border-border-hover bg-bg-base/85 px-3 text-xs font-medium text-text-primary backdrop-blur-sm transition-colors duration-150 hover:border-border-strong hover:bg-bg-elevated focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
          >
            <PlatformIcon platform={mode.credit.platform} />
            <span className="truncate">{mode.credit.channelName}</span>
            <span className="sr-only">
              on {PLATFORM_LABELS[mode.credit.platform]} (opens in new tab)
            </span>
          </a>
        ) : (
          <span />
        )}

        <span className="pointer-events-none rounded-md border border-border-hairline bg-bg-base/85 px-2 py-1 font-mono text-[11px] tabular text-text-secondary backdrop-blur-sm">
          {mode.cliFlag}
        </span>
      </div>
    </div>
  );
}
