import { useEffect, useRef, useState, type MouseEvent } from 'react';
import { Volume2, VolumeX } from 'lucide-react';
import DecryptedText from '@/components/DecryptedText';
import type { ReframeModeSpec, StreamerCredit } from '@/data/quikClipData';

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
      <path d="M4.5 3.5H7V6.8L9.8 3.5H12.5L9.3 7.3L12.7 12.5H9.9L7.6 8.8L7 9.5V12.5H4.5V3.5Z" fill="#09080C" />
    </svg>
  );
}

interface StudioPreviewFrameProps {
  mode: ReframeModeSpec;
}

export function StudioPreviewFrame({ mode }: StudioPreviewFrameProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [isMuted, setIsMuted] = useState(true);
  const isLocalPreview =
    import.meta.env.DEV ||
    (typeof window !== 'undefined' &&
      (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1'));

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    video.muted = isMuted;
    const playPromise = video.play();
    if (playPromise !== undefined) {
      playPromise.catch(() => {
        if (!video.muted) {
          video.muted = true;
          setIsMuted(true);
          video.play().catch(() => {});
        }
      });
    }
  }, [mode.id]);

  const handleToggleMute = (event: MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    const video = videoRef.current;
    const nextMuted = video ? !video.muted : !isMuted;
    setIsMuted(nextMuted);
    if (video) {
      video.muted = nextMuted;
      if (video.paused) {
        video.play().catch(() => {});
      }
    }
  };

  return (
    <div className="relative flex aspect-[9/16] w-full flex-col justify-between overflow-hidden rounded-xl border border-border-hairline bg-bg-base text-text-primary select-none">
      <video
        key={mode.id}
        ref={videoRef}
        poster={mode.posterSrc}
        autoPlay
        muted={isMuted}
        loop
        playsInline
        preload="auto"
        aria-label={`${mode.displayName} 9:16 preview clip`}
        className="absolute inset-0 h-full w-full object-cover"
      >
        {isLocalPreview && <source src={mode.localVideoSrc} type="video/mp4" />}
        <source src={mode.videoSrc} type="video/mp4" />
      </video>

      <div
        className="pointer-events-none absolute inset-x-0 top-0 z-10 h-20 bg-gradient-to-b from-bg-base/80 to-transparent"
        aria-hidden="true"
      />

      <div className="relative z-20 flex items-center justify-between gap-2 p-3">
        <div className="pointer-events-none flex min-w-0 items-center gap-2 rounded-lg border border-border-strong bg-bg-base/80 px-2.5 py-1.5 backdrop-blur-sm">
          <span className="truncate text-xs font-medium text-text-primary">{mode.shortLabel}</span>
          <span className="hidden font-mono text-[11px] tabular-nums text-text-secondary sm:inline">
            <DecryptedText
              key={mode.timecode}
              text={mode.timecode}
              animateOn="view"
              sequential
              speed={28}
              scrambleColor="var(--color-accent)"
            />
          </span>
        </div>

        <button
          type="button"
          onClick={handleToggleMute}
          aria-label={isMuted ? 'Unmute clip preview' : 'Mute clip preview'}
          aria-pressed={!isMuted}
          className="inline-flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-lg border border-border-strong bg-bg-base/80 text-text-primary backdrop-blur-sm transition-colors duration-150 hover:bg-bg-hover active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40"
        >
          {isMuted ? (
            <VolumeX className="h-4 w-4 text-text-secondary" strokeWidth={1.5} aria-hidden="true" />
          ) : (
            <Volume2 className="h-4 w-4 text-text-primary" strokeWidth={1.5} aria-hidden="true" />
          )}
        </button>
      </div>

      {mode.credit && (
        <>
          <div
            className="pointer-events-none absolute inset-x-0 bottom-0 z-10 h-20 bg-gradient-to-t from-bg-base/80 to-transparent"
            aria-hidden="true"
          />
          <div className="relative z-20 flex items-end justify-start p-3">
            <a
              href={mode.credit.channelUrl}
              target="_blank"
              rel="noopener noreferrer"
              onClick={(event) => event.stopPropagation()}
              aria-label={`Clip source: ${mode.credit.channelName} on ${PLATFORM_LABELS[mode.credit.platform]}`}
              className="inline-flex max-w-full items-center gap-1.5 rounded-lg border border-border-strong bg-bg-base/80 px-2.5 py-1.5 text-xs font-medium text-text-primary backdrop-blur-sm transition-colors duration-150 hover:bg-bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40"
            >
              <PlatformIcon platform={mode.credit.platform} />
              <span className="truncate">{mode.credit.channelName}</span>
            </a>
          </div>
        </>
      )}
    </div>
  );
}
