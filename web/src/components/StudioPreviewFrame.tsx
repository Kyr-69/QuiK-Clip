import { useEffect, useRef, useState, type MouseEvent } from 'react';
import { Volume2, VolumeX } from 'lucide-react';
import DecryptedText from '@/components/DecryptedText';
import type { ReframeModeSpec } from '@/data/quikClipData';

interface StudioPreviewFrameProps {
  mode: ReframeModeSpec;
}

export function StudioPreviewFrame({ mode }: StudioPreviewFrameProps) {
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

  return (
    <div className="relative flex aspect-[9/16] w-full flex-col justify-between overflow-hidden rounded-xl border border-white/[0.08] bg-[#0B0B0D] text-[#F4F4F5] select-none">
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

      <div
        className="pointer-events-none absolute inset-x-0 top-0 z-10 h-20 bg-gradient-to-b from-[#0B0B0D]/80 to-transparent"
        aria-hidden="true"
      />

      <div className="relative z-20 flex items-center justify-between gap-2 p-3">
        <div className="pointer-events-none flex min-w-0 items-center gap-2 rounded-lg border border-white/[0.1] bg-[#0B0B0D]/80 px-2.5 py-1.5 backdrop-blur-sm">
          <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#FF0033]" aria-hidden="true" />
          <span className="truncate text-xs font-medium text-[#F4F4F5]">{mode.shortLabel}</span>
          <span className="hidden font-mono text-[11px] tabular-nums text-[#A1A1AA] sm:inline">
            <DecryptedText
              key={mode.timecode}
              text={mode.timecode}
              animateOn="view"
              sequential
              speed={28}
              scrambleColor="#FF0033"
            />
          </span>
        </div>

        <button
          type="button"
          onClick={handleToggleMute}
          aria-label={isMuted ? 'Unmute clip preview' : 'Mute clip preview'}
          aria-pressed={!isMuted}
          className="inline-flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-lg border border-white/[0.1] bg-[#0B0B0D]/80 text-[#F4F4F5] backdrop-blur-sm transition-colors duration-150 hover:bg-[#17171C] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F4F4F5]/40"
        >
          {isMuted ? (
            <VolumeX className="h-4 w-4 text-[#A1A1AA]" strokeWidth={1.5} aria-hidden="true" />
          ) : (
            <Volume2 className="h-4 w-4 text-[#F4F4F5]" strokeWidth={1.5} aria-hidden="true" />
          )}
        </button>
      </div>
    </div>
  );
}
