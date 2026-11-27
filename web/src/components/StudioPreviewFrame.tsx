import { useEffect, useRef, useState, type MouseEvent } from 'react';
import { Volume2, VolumeX } from 'lucide-react';
import type { ReframeModeId, ReframeModeSpec } from '@/data/quikClipData';

interface StudioPreviewFrameProps {
  mode: ReframeModeSpec;
  compact?: boolean;
}

export function ModeWireframeMini({ modeId, active }: { modeId: ReframeModeId; active?: boolean }) {
  const strokeMain = active ? '#FF0033' : '#9146FF';
  const fillSoft = active ? 'rgba(255, 0, 51, 0.16)' : 'rgba(145, 70, 255, 0.14)';

  return (
    <div className="flex h-full w-full items-center justify-center py-1">
      <svg
        viewBox="0 0 90 160"
        className="h-[118px] w-[66px] shrink-0 drop-shadow-[0_10px_24px_rgba(0,0,0,0.65)]"
        fill="none"
        aria-hidden="true"
      >
        <rect x="2" y="2" width="86" height="156" rx="12" fill="#0B0B0D" stroke="#2A2A35" strokeWidth="2" />
        {modeId === 'greenscreen' && (
          <>
            <rect x="8" y="8" width="74" height="144" rx="8" fill="#15151C" />
            <path d="M12 42 L78 42 M12 72 L78 72 M45 14 L45 100" stroke="#272732" strokeWidth="1" strokeDasharray="3 3" />
            <rect x="26" y="26" width="38" height="30" rx="4" stroke="#9146FF" strokeWidth="1.5" strokeDasharray="4 2" />
            <rect x="20" y="76" width="50" height="12" rx="3" fill="#FF0033" fillOpacity="0.85" />
            <rect x="15" y="106" width="40" height="40" rx="8" fill="#000000" fillOpacity="0.55" />
            <rect
              x="13"
              y="103"
              width="40"
              height="40"
              rx="8"
              fill={fillSoft}
              stroke={strokeMain}
              strokeWidth="2"
            />
            <circle cx="33" cy="118" r="6.5" stroke="#F4F4F5" strokeWidth="1.5" />
            <path d="M22 138 C24 129, 42 129, 44 138" stroke="#F4F4F5" strokeWidth="1.5" strokeLinecap="round" />
          </>
        )}
        {modeId === 'track' && (
          <>
            <rect x="8" y="8" width="74" height="144" rx="8" fill="#15151C" />
            <rect x="20" y="34" width="50" height="66" rx="6" fill={fillSoft} stroke={strokeMain} strokeWidth="2" />
            <path d="M12 67 L20 67 M70 67 L78 67" stroke={strokeMain} strokeWidth="1.5" />
            <circle cx="45" cy="67" r="3" fill="#FF0033" />
            <rect x="20" y="116" width="50" height="10" rx="3" fill="#F4F4F5" fillOpacity="0.85" />
          </>
        )}
        {modeId === 'split' && (
          <>
            <rect x="8" y="8" width="74" height="52" rx="6" fill={fillSoft} stroke={strokeMain} strokeWidth="1.8" />
            <circle cx="45" cy="28" r="9" stroke="#F4F4F5" strokeWidth="1.5" />
            <path d="M29 54 C31 44, 59 44, 61 54" stroke="#F4F4F5" strokeWidth="1.5" />
            <rect x="8" y="66" width="74" height="86" rx="6" fill="#16161F" stroke="#2D2D3A" strokeWidth="1.5" />
            <rect x="20" y="96" width="50" height="11" rx="3" fill="#FF0033" fillOpacity="0.85" />
          </>
        )}
        {modeId === 'blur' && (
          <>
            <rect x="8" y="8" width="74" height="144" rx="8" fill="#13131A" />
            <rect x="12" y="14" width="66" height="30" rx="4" fill="#1E1E28" opacity="0.6" />
            <rect x="12" y="116" width="66" height="30" rx="4" fill="#1E1E28" opacity="0.6" />
            <rect x="8" y="54" width="74" height="52" rx="4" fill={fillSoft} stroke={strokeMain} strokeWidth="2" />
            <rect x="22" y="124" width="46" height="9" rx="3" fill="#F4F4F5" fillOpacity="0.85" />
          </>
        )}
        {modeId === 'dual' && (
          <>
            <rect x="8" y="8" width="74" height="69" rx="6" fill={fillSoft} stroke={strokeMain} strokeWidth="1.8" />
            <circle cx="45" cy="35" r="11" stroke="#F4F4F5" strokeWidth="1.5" />
            <rect x="8" y="83" width="74" height="69" rx="6" fill="rgba(255,0,51,0.12)" stroke="#FF0033" strokeWidth="1.8" />
            <circle cx="45" cy="110" r="11" stroke="#F4F4F5" strokeWidth="1.5" />
            <rect x="20" y="74" width="50" height="11" rx="3" fill="#0B0B0D" stroke="#2D2D3A" />
          </>
        )}
      </svg>
    </div>
  );
}

export function StudioPreviewFrame({ mode, compact = false }: StudioPreviewFrameProps) {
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
    <div className="relative flex h-full w-full flex-col justify-between overflow-hidden rounded-[22px] border border-[#24242E] bg-[#0B0B0D] text-[#F4F4F5] select-none">
      <video
        key={mode.id}
        ref={videoRef}
        src={mode.videoSrc}
        autoPlay
        muted={isMuted}
        loop
        playsInline
        preload="metadata"
        aria-label={`${mode.displayName} 9:16 preview clip`}
        className="absolute inset-0 h-full w-full object-cover"
      />

      {/* Subtle top scrim for overlay legibility without obscuring clip captions */}
      <div
        className="pointer-events-none absolute inset-x-0 top-0 z-10 h-20 bg-gradient-to-b from-[#0B0B0D]/80 via-[#0B0B0D]/30 to-transparent"
        aria-hidden="true"
      />

      {/* Top overlay badge + mute/unmute toggle */}
      <div className="relative z-20 flex items-start justify-between gap-2 p-3">
        <div className="pointer-events-none flex min-w-0 flex-col items-start gap-1">
          <span className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-white/15 bg-[#0B0B0D]/75 px-2.5 py-1 text-[10px] font-semibold tracking-wide text-[#F4F4F5] backdrop-blur-md">
            <span
              className="h-1.5 w-1.5 shrink-0 rounded-full animate-pulse"
              style={{ backgroundColor: mode.accent }}
            />
            <span className="truncate">{mode.displayName}</span>
          </span>
          {!compact && (
            <span className="rounded-full border border-white/10 bg-[#0B0B0D]/65 px-2 py-0.5 font-mono text-[9px] font-medium tracking-[0.12em] text-[#D4D4D8] backdrop-blur-md">
              {mode.badge}
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={handleToggleMute}
          onPointerDown={event => event.stopPropagation()}
          aria-label={isMuted ? 'Unmute clip preview' : 'Mute clip preview'}
          aria-pressed={!isMuted}
          title={isMuted ? 'Unmute clip audio' : 'Mute clip audio'}
          className="inline-flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded-full border border-white/15 bg-[#0B0B0D]/75 text-[#F4F4F5] backdrop-blur-md transition-colors hover:border-[#9146FF] hover:bg-[#121216]/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#9146FF]"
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

export function StudioPreviewBack({ mode }: { mode: ReframeModeSpec }) {
  return (
    <div className="flex h-full w-full flex-col justify-between rounded-[22px] border border-[#9146FF]/40 bg-[#121216] p-5 text-left text-[#F4F4F5]">
      <div>
        <div className="flex items-center justify-between">
          <span className="rounded-full border border-[#9146FF]/40 bg-[#9146FF]/15 px-2.5 py-0.5 font-mono text-[10px] font-semibold text-[#C4A1FF]">
            STYLE DETAILS
          </span>
          <span className="text-[11px] font-medium text-[#A1A1AA]">1080×1920 HD</span>
        </div>
        <h4 className="mt-3 font-display text-xl font-bold text-white">{mode.displayName}</h4>
        <p className="mt-1.5 text-xs leading-relaxed text-[#A1A1AA]">
          {mode.description}
        </p>
      </div>

      <div className="space-y-2.5">
        <div className="rounded-xl border border-[#1E1E24] bg-[#0B0B0D] p-3">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA]">Best for</div>
          <div className="mt-0.5 text-xs leading-relaxed text-[#F4F4F5]">{mode.bestFor}</div>
        </div>
        <div className="rounded-xl border border-[#1E1E24] bg-[#0B0B0D] p-3">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA]">How it looks</div>
          <div className="mt-0.5 text-[11px] leading-relaxed text-[#D4D4D8]">{mode.howItLooks}</div>
        </div>
      </div>

      <div className="flex items-center justify-between rounded-lg border border-[#1E1E24] bg-[#0B0B0D] px-3 py-2 font-mono text-[11px]">
        <span className="text-[#A1A1AA]">CLI flag</span>
        <span className="text-[#FF4D6D]">{mode.cliFlag}</span>
      </div>
    </div>
  );
}
