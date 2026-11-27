import { useEffect, useRef, useState, type MouseEvent } from 'react';
import { Volume2, VolumeX } from 'lucide-react';
import type { ReframeModeSpec } from '@/data/quikClipData';

interface StudioPreviewFrameProps {
  mode: ReframeModeSpec;
  compact?: boolean;
  borderless?: boolean;
}

export function StudioPreviewFrame({
  mode,
  compact = false,
  borderless = false
}: StudioPreviewFrameProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [isMuted, setIsMuted] = useState(true);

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

  const frameClass = borderless
    ? 'relative flex h-full w-full flex-col justify-between overflow-hidden bg-[#0B0B0D] text-[#F4F4F5] select-none'
    : 'relative flex h-full w-full flex-col justify-between overflow-hidden rounded-[22px] border border-[#27272F] bg-[#0B0B0D] text-[#F4F4F5] select-none';

  return (
    <div className={frameClass}>
      <video
        key={mode.id}
        ref={videoRef}
        src={mode.videoSrc}
        autoPlay
        muted={isMuted}
        loop
        playsInline
        preload="auto"
        aria-label={`${mode.displayName} 9:16 preview clip`}
        className="absolute inset-0 h-full w-full object-cover"
      />

      {/* Subtle top scrim for overlay legibility without obscuring clip captions */}
      <div
        className="pointer-events-none absolute inset-x-0 top-0 z-10 h-20 bg-gradient-to-b from-[#0B0B0D]/80 via-[#0B0B0D]/30 to-transparent"
        aria-hidden="true"
      />

      {/* Minimal top-left style label + top-right mute/unmute toggle */}
      <div className="relative z-20 flex items-start justify-between gap-2 p-3">
        <div className="pointer-events-none flex min-w-0 flex-col items-start gap-1">
          <span className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-white/15 bg-[#0B0B0D]/80 px-2.5 py-1 text-[10px] font-semibold tracking-wide text-[#F4F4F5] backdrop-blur-md">
            <span
              className="h-1.5 w-1.5 shrink-0 rounded-full"
              style={{ backgroundColor: mode.accent }}
              aria-hidden="true"
            />
            <span className="truncate">{mode.displayName}</span>
          </span>
          {!compact && (
            <span className="rounded-full border border-white/10 bg-[#0B0B0D]/70 px-2 py-0.5 font-mono text-[9px] font-medium tracking-[0.12em] text-[#D4D4D8] backdrop-blur-md">
              {mode.badge}
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={handleToggleMute}
          aria-label={isMuted ? 'Unmute clip preview' : 'Mute clip preview'}
          aria-pressed={!isMuted}
          title={isMuted ? 'Unmute clip audio' : 'Mute clip audio'}
          className="inline-flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-full border border-white/15 bg-[#0B0B0D]/80 text-[#F4F4F5] backdrop-blur-md transition-colors hover:border-[#3F3F4E] hover:bg-[#121216]/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#9146FF]"
        >
          {isMuted ? (
            <VolumeX className="h-3.5 w-3.5 text-[#D4D4D8]" aria-hidden="true" />
          ) : (
            <Volume2 className="h-3.5 w-3.5 text-[#FF0033]" aria-hidden="true" />
          )}
        </button>
      </div>
    </div>
  );
}
