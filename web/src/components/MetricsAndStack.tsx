import { useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { Check, Clock, Cpu, Film, GripVertical, Mic, ScanFace, Scissors, Server, Sparkles, Volume2, X } from 'lucide-react';
import CountUp from '@/components/CountUp';
import LogoLoop, { type LogoItem } from '@/components/LogoLoop';
import { TECH_STACK } from '@/data/quikClipData';

const STACK_ICONS = [ScanFace, Mic, Sparkles, Film, Cpu, Server, Scissors, Volume2];

const MIN_CLIPS = 1;
const MAX_CLIPS = 12;
const MANUAL_MIN_PER_CLIP = 18;
const QUIK_BASE_MIN = 1;
const QUIK_MIN_PER_CLIP = 0.5;
const CLIP_PRESETS = [1, 3, 5, 10];

function formatMinutes(totalMinutes: number): string {
  const rounded = Math.max(1, Math.round(totalMinutes));
  if (rounded < 60) return `${rounded} min`;
  const hrs = Math.floor(rounded / 60);
  const mins = rounded % 60;
  return mins === 0 ? `${hrs} hr` : `${hrs}h ${mins}m`;
}

export function MetricsAndStack() {
  const [clipCount, setClipCount] = useState(5);
  const trackRef = useRef<HTMLDivElement | null>(null);
  const draggingRef = useRef(false);

  const manualMinutes = clipCount * MANUAL_MIN_PER_CLIP;
  const quikMinutes = Math.max(1, Math.round(QUIK_BASE_MIN + clipCount * QUIK_MIN_PER_CLIP));
  const savedMinutes = Math.max(1, manualMinutes - quikMinutes);
  const speedup = Math.max(2, Math.round(manualMinutes / quikMinutes));

  const maxMinutes = MAX_CLIPS * MANUAL_MIN_PER_CLIP;
  const manualPercent = Math.min(100, Math.max(10, (manualMinutes / maxMinutes) * 100));
  const quikPercent = Math.min(100, Math.max(4.5, (quikMinutes / maxMinutes) * 100));

  const updateFromClientX = (clientX: number) => {
    const track = trackRef.current;
    if (!track) return;
    const rect = track.getBoundingClientRect();
    if (rect.width <= 0) return;
    const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
    const nextCount = Math.min(MAX_CLIPS, Math.max(MIN_CLIPS, Math.round(MIN_CLIPS + ratio * (MAX_CLIPS - MIN_CLIPS))));
    setClipCount(nextCount);
  };

  const handleTrackPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    draggingRef.current = true;
    e.currentTarget.setPointerCapture(e.pointerId);
    updateFromClientX(e.clientX);
  };

  const handleTrackPointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (!draggingRef.current) return;
    updateFromClientX(e.clientX);
  };

  const handleTrackPointerUp = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (!draggingRef.current) return;
    draggingRef.current = false;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
  };

  const logoItems: LogoItem[] = TECH_STACK.map((item, idx) => {
    const Icon = STACK_ICONS[idx % STACK_ICONS.length];
    return {
      title: item.name,
      ariaLabel: `${item.name} — ${item.role}`,
      hoverColor: item.accent,
      node: (
        <div className="inline-flex items-center gap-2.5 rounded-full border border-[#1E1E24] bg-[#121216] px-4 py-2 transition-colors">
          <Icon className="h-4 w-4" style={{ color: item.accent }} />
          <span className="font-mono text-xs font-semibold tracking-tight text-[#F4F4F5]">
            {item.name}
          </span>
          <span className="hidden text-[11px] text-[#A1A1AA] sm:inline">
            {item.role}
          </span>
        </div>
      )
    };
  });

  return (
    <section aria-label="Creator benefits, time comparison, and tools under the hood" className="border-b border-[#1E1E24] bg-[#0B0B0D]">
      {/* Plain-English Metrics Strip with CountUp */}
      <div className="mx-auto max-w-6xl px-5 pt-10 pb-6 sm:px-8">
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <div className="rounded-2xl border border-[#1E1E24] bg-[#121216] p-5">
            <div className="text-xs font-medium text-[#A1A1AA]">
              Vertical HD
            </div>
            <div className="mt-2 flex items-baseline font-display text-2xl font-bold tracking-tight text-[#F4F4F5] sm:text-3xl">
              <CountUp to={1080} duration={1.4} trigger="load" easing="expo" />
              <span className="mx-1 text-[#FF0033]">×</span>
              <CountUp to={1920} duration={1.6} trigger="load" easing="expo" />
            </div>
            <div className="mt-1 text-xs text-[#A1A1AA]">Sharp 9:16 for Shorts, TikTok &amp; Reels</div>
          </div>

          <div className="rounded-2xl border border-[#1E1E24] bg-[#121216] p-5">
            <div className="text-xs font-medium text-[#A1A1AA]">
              Ready-to-Post Layouts
            </div>
            <div className="mt-2 flex items-baseline gap-1.5 font-display text-2xl font-bold tracking-tight text-[#F4F4F5] sm:text-3xl">
              <CountUp to={5} duration={1.1} trigger="load" easing="spring" />
              <span className="text-sm font-medium text-[#9146FF]">clip styles</span>
            </div>
            <div className="mt-1 text-xs text-[#A1A1AA]">Facecam PiP, Auto-Follow, Stack, Blur &amp; Split</div>
          </div>

          <div className="rounded-2xl border border-[#1E1E24] bg-[#121216] p-5">
            <div className="text-xs font-medium text-[#A1A1AA]">
              Copyright-Safe Music
            </div>
            <div className="mt-2 flex items-baseline gap-1.5 font-display text-2xl font-bold tracking-tight text-[#F4F4F5] sm:text-3xl">
              <CountUp to={6} duration={1.2} trigger="load" easing="spring" />
              <span className="text-sm font-medium text-[#FF0033]">music vibes</span>
            </div>
            <div className="mt-1 text-xs text-[#A1A1AA]">Auto-lowers volume when you speak</div>
          </div>

          <div className="rounded-2xl border border-[#1E1E24] bg-[#121216] p-5">
            <div className="text-xs font-medium text-[#A1A1AA]">
              AI Agent Ready
            </div>
            <div className="mt-2 flex items-baseline gap-1.5 font-display text-2xl font-bold tracking-tight text-[#F4F4F5] sm:text-3xl">
              <CountUp to={1} suffix="-Click" duration={1.1} trigger="load" easing="expo" />
              <span className="text-sm font-medium text-[#9146FF]">automation</span>
            </div>
            <div className="mt-1 text-xs text-[#A1A1AA]">Run yourself or hand off to an AI agent</div>
          </div>
        </div>

        {/* Horizon-Inspired Interactive Comparison: Manual Editing vs. QuiK-Clip */}
        <div className="mt-8 rounded-2xl border border-[#1E1E24] bg-[#121216] p-6 sm:p-8">
          <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
            <div>
              <span className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.14em] text-[#FF0033]">
                <Clock className="h-3.5 w-3.5" />
                Manual Editing vs. QuiK-Clip
              </span>
              <h2 className="mt-2 font-display text-2xl font-bold tracking-tight text-[#F4F4F5] sm:text-3xl">
                {speedup}× faster to post. Save <span className="text-[#FF0033]">{formatMinutes(savedMinutes)}</span> per stream.
              </h2>
              <p className="mt-1.5 max-w-xl text-sm text-[#A1A1AA]">
                Drag the manual editing bar or pick how many Shorts you want from a stream to compare your hands-on editing time.
              </p>
            </div>

            {/* Quick clip count presets */}
            <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Quick clip count presets">
              {CLIP_PRESETS.map(preset => {
                const active = clipCount === preset;
                return (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => setClipCount(preset)}
                    className={`cursor-pointer rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                      active
                        ? 'border-[#FF0033] bg-[#FF0033]/15 text-white'
                        : 'border-[#1E1E24] bg-[#0B0B0D] text-[#A1A1AA] hover:border-[#9146FF]/60 hover:text-[#F4F4F5]'
                    }`}
                  >
                    {preset} {preset === 1 ? 'Short' : 'Shorts'}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Interactive Comparison Bars (Horizon style) */}
          <div className="mt-6 space-y-4">
            {/* QuiK-Clip Bar */}
            <div>
              <div className="mb-1.5 flex items-baseline justify-between gap-2 text-sm">
                <span className="font-display font-semibold text-[#F4F4F5]">
                  QuiK-Clip <span className="font-sans text-xs font-normal text-[#A1A1AA]">({clipCount} {clipCount === 1 ? 'Short' : 'Shorts'})</span>
                </span>
                <span className="font-mono text-sm font-semibold text-[#FF4D6D]">
                  ~{formatMinutes(quikMinutes)}
                </span>
              </div>
              <div className="h-10 w-full overflow-hidden rounded-xl border border-[#1E1E24] bg-[#0B0B0D] p-1">
                <div
                  className="flex h-full items-center justify-end rounded-lg bg-gradient-to-r from-[#FF0033] to-[#9146FF] px-3 transition-[width] duration-200 ease-out"
                  style={{ width: `${quikPercent}%`, minWidth: '52px' }}
                >
                  <span className="whitespace-nowrap font-mono text-[11px] font-semibold text-white">
                    {quikMinutes}m
                  </span>
                </div>
              </div>
            </div>

            {/* Draggable Manual Editing Bar */}
            <div>
              <div className="mb-1.5 flex items-baseline justify-between gap-2 text-sm">
                <span className="font-display font-medium text-[#D4D4D8]">
                  Manual editing <span className="font-sans text-xs text-[#A1A1AA]">(drag bar to adjust clips)</span>
                </span>
                <span className="font-mono text-sm font-semibold text-[#A1A1AA]">
                  ~{formatMinutes(manualMinutes)}
                </span>
              </div>
              <div
                ref={trackRef}
                onPointerDown={handleTrackPointerDown}
                onPointerMove={handleTrackPointerMove}
                onPointerUp={handleTrackPointerUp}
                onPointerCancel={handleTrackPointerUp}
                className="relative h-10 w-full cursor-ew-resize touch-none select-none overflow-hidden rounded-xl border border-[#2A2A36] bg-[#0B0B0D] p-1"
              >
                <div
                  className="flex h-full items-center justify-end rounded-lg bg-[#272732] pr-2 transition-[width] duration-100 ease-out"
                  style={{ width: `${manualPercent}%`, minWidth: '64px' }}
                >
                  <span className="inline-flex items-center gap-1 rounded-md border border-[#3F3F50] bg-[#16161D] px-1.5 py-0.5 font-mono text-[11px] text-[#E4E4E7]">
                    <GripVertical className="h-3 w-3 text-[#9146FF]" />
                    {manualMinutes}m
                  </span>
                </div>
              </div>

              {/* Accessible synchronized range slider */}
              <div className="mt-3 flex items-center gap-3">
                <label htmlFor="clip-count-slider" className="shrink-0 text-xs text-[#A1A1AA]">
                  Clips per stream: <strong className="font-semibold text-[#F4F4F5]">{clipCount}</strong>
                </label>
                <input
                  id="clip-count-slider"
                  type="range"
                  min={MIN_CLIPS}
                  max={MAX_CLIPS}
                  step={1}
                  value={clipCount}
                  onChange={e => setClipCount(Number(e.target.value))}
                  aria-label="Number of Shorts per stream"
                  className="h-1.5 flex-1 cursor-pointer appearance-none rounded-full bg-[#1E1E24] accent-[#FF0033]"
                />
              </div>
            </div>
          </div>

          {/* Plain-English Side-by-Side Checklist */}
          <div className="mt-6 grid gap-3 border-t border-[#1E1E24] pt-5 sm:grid-cols-2">
            <div className="rounded-xl border border-[#1E1E24] bg-[#0B0B0D]/80 p-4">
              <div className="text-xs font-semibold uppercase tracking-wider text-[#A1A1AA]">
                Editing by hand
              </div>
              <ul className="mt-2.5 space-y-1.5 text-xs text-[#A1A1AA]">
                <li className="flex items-center gap-2">
                  <X className="h-3.5 w-3.5 shrink-0 text-[#52525B]" />
                  Scrub through hours of VOD to hunt for highlights
                </li>
                <li className="flex items-center gap-2">
                  <X className="h-3.5 w-3.5 shrink-0 text-[#52525B]" />
                  Crop and keyframe every shot for vertical 9:16
                </li>
                <li className="flex items-center gap-2">
                  <X className="h-3.5 w-3.5 shrink-0 text-[#52525B]" />
                  Type captions, fix timing, and hunt for safe music
                </li>
              </ul>
            </div>

            <div className="rounded-xl border border-[#9146FF]/35 bg-[#0B0B0D]/80 p-4">
              <div className="text-xs font-semibold uppercase tracking-wider text-[#C4A1FF]">
                With QuiK-Clip
              </div>
              <ul className="mt-2.5 space-y-1.5 text-xs text-[#E4E4E7]">
                <li className="flex items-center gap-2">
                  <Check className="h-3.5 w-3.5 shrink-0 text-[#FF0033]" />
                  Paste a link or file—best moments are picked for you
                </li>
                <li className="flex items-center gap-2">
                  <Check className="h-3.5 w-3.5 shrink-0 text-[#FF0033]" />
                  Automatic 9:16 framing across 5 creator layouts
                </li>
                <li className="flex items-center gap-2">
                  <Check className="h-3.5 w-3.5 shrink-0 text-[#FF0033]" />
                  Word-by-word captions &amp; safe music mixed automatically
                </li>
              </ul>
            </div>
          </div>

          <p className="mt-4 text-[11px] text-[#71717A]">
            Estimate compares ~18 minutes of manual editing per Short against ~1 minute of hands-on setup and review with QuiK-Clip. Render times vary by PC.
          </p>
        </div>
      </div>

      {/* Tech Stack Marquee via LogoLoop */}
      <div className="mt-6 border-t border-[#1E1E24] bg-[#0B0B0D] py-6">
        <div className="mx-auto max-w-6xl px-5 sm:px-8">
          <div className="mb-3 flex items-center justify-between">
            <span className="text-xs font-medium text-[#A1A1AA]">
              Powered by open tools under the hood
            </span>
            <span className="hidden text-xs text-[#71717A] sm:inline">
              100% local &amp; free—no monthly cloud rendering bills
            </span>
          </div>
          <LogoLoop
            logos={logoItems}
            speed={48}
            direction="left"
            logoHeight={38}
            gap={20}
            pauseOnHover={true}
            fadeOut={true}
            fadeOutColor="#0B0B0D"
            scaleOnHover={true}
            labels="none"
            ariaLabel="Open tools powering QuiK-Clip under the hood"
          />
        </div>
      </div>
    </section>
  );
}
