import { useRef, useState, type KeyboardEvent } from 'react';
import {
  ArrowDown,
  ArrowRight,
  Crosshair,
  Eye,
  Layers,
  Maximize2,
  PictureInPicture2,
  Play
} from 'lucide-react';
import { motion } from 'motion/react';
import { GlareHover, SpotlightCard } from '@/components/reactbits';
import {
  REFRAME_MODES,
  type FramingRegionSpec,
  type ReframeModeId
} from '@/data/quikClipData';

const MODE_ICONS: Record<ReframeModeId, typeof PictureInPicture2> = {
  greenscreen: PictureInPicture2,
  track: Crosshair,
  split: Layers,
  blur: Maximize2
};

const REGION_STYLES: Record<
  FramingRegionSpec['role'],
  { box: string; badge: string }
> = {
  facecam: {
    box: 'border-accent-border bg-accent-soft',
    badge: 'bg-bg-base/95 text-accent-text border-accent-border'
  },
  gameplay: {
    box: 'border-stream-border bg-stream-soft',
    badge: 'bg-bg-base/95 text-stream-text border-stream-border'
  },
  subject: {
    box: 'border-verified-border bg-verified-soft',
    badge: 'bg-bg-base/95 text-verified-text border-verified-border'
  },
  backdrop: {
    box: 'border-border-hover bg-bg-raised/70 border-dashed',
    badge: 'bg-bg-base/95 text-text-muted border-border-hairline'
  },
  caption: {
    box: 'border-gold-border bg-gold-soft border-dashed',
    badge: 'bg-bg-base/95 text-gold border-gold-border'
  }
};

interface ReframeModesSectionProps {
  onPreviewInMonitor?: (modeId: ReframeModeId) => void;
}

export function ReframeModesSection({
  onPreviewInMonitor
}: ReframeModesSectionProps) {
  const [selectedId, setSelectedId] = useState<ReframeModeId>('split');
  const [showPosterRef, setShowPosterRef] = useState(false);
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const activeMode =
    REFRAME_MODES.find(m => m.id === selectedId) ?? REFRAME_MODES[0];

  const sourceRegions = activeMode.framing.regions.filter(
    (
      r
    ): r is FramingRegionSpec & {
      sourceRect: NonNullable<FramingRegionSpec['sourceRect']>;
    } => Boolean(r.sourceRect)
  );

  const handleTabKeyDown = (
    event: KeyboardEvent<HTMLButtonElement>,
    index: number
  ) => {
    let nextIndex: number | null = null;
    if (event.key === 'ArrowDown' || event.key === 'ArrowRight') {
      nextIndex = (index + 1) % REFRAME_MODES.length;
    } else if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') {
      nextIndex = (index - 1 + REFRAME_MODES.length) % REFRAME_MODES.length;
    } else if (event.key === 'Home') {
      nextIndex = 0;
    } else if (event.key === 'End') {
      nextIndex = REFRAME_MODES.length - 1;
    }

    if (nextIndex !== null) {
      event.preventDefault();
      const nextMode = REFRAME_MODES[nextIndex];
      setSelectedId(nextMode.id);
      tabRefs.current[nextIndex]?.focus();
    }
  };

  return (
    <section
      id="modes"
      aria-labelledby="modes-section-heading"
      className="bg-bg-base py-20 lg:py-24"
    >
      <div className="mx-auto max-w-6xl px-6">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div className="min-w-0 max-w-2xl">
            <h2
              id="modes-section-heading"
              className="font-display min-w-0 text-[clamp(1.75rem,3.1vw,2.5rem)] font-semibold leading-[1.1] tracking-[-0.025em] text-text-primary"
            >
              Four vertical layouts built for streams and VODs
            </h2>
          </div>
          <p className="max-w-sm text-sm leading-relaxed text-text-secondary">
            Inspect how each 16:9 source region maps onto a safe-zone-clamped 1080×1920 vertical
            canvas. Stationary facecams stay locked instead of panning across talking heads.
          </p>
        </div>

        <div className="mt-10 grid items-start gap-8 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
          {/* Left column: Accessible mode selector cards with tactile .card-lift */}
          <div
            className="flex flex-col gap-2.5"
            role="tablist"
            aria-label="Vertical layout modes"
          >
            {REFRAME_MODES.map((mode, idx) => {
              const Icon = MODE_ICONS[mode.id];
              const selected = mode.id === selectedId;
              return (
                <button
                  key={mode.id}
                  id={`mode-tab-${mode.id}`}
                  ref={el => {
                    tabRefs.current[idx] = el;
                  }}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  aria-controls={`mode-panel-${mode.id}`}
                  onClick={() => setSelectedId(mode.id)}
                  onKeyDown={e => handleTabKeyDown(e, idx)}
                  className={`card-lift relative flex min-h-[44px] w-full cursor-pointer items-start gap-3.5 overflow-hidden rounded-xl border px-4 py-4 text-left transition-[background-color,border-color,transform] duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary ${
                    selected
                      ? 'border-accent-border bg-bg-raised shadow-[inset_0_1px_0_var(--color-border-specular)]'
                      : 'border-border-hairline bg-bg-surface hover:border-border-hover hover:bg-bg-raised/70'
                  }`}
                >
                  {selected && (
                    <span
                      className="absolute inset-y-0 left-0 w-0.5 bg-accent"
                      aria-hidden="true"
                    />
                  )}
                  <div className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center">
                    <Icon
                      className={`h-4 w-4 ${selected ? 'text-accent-text' : 'text-text-secondary'}`}
                      strokeWidth={1.75}
                      aria-hidden="true"
                    />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-display text-base font-semibold text-text-primary">
                          {mode.displayName}
                        </span>
                        <span
                          className={`rounded-md border px-2 py-0.5 text-xs font-medium ${
                            mode.isCliDefault
                              ? 'border-verified-border bg-verified-soft text-verified-text'
                              : 'border-border-hairline bg-bg-base text-text-muted'
                          }`}
                        >
                          {mode.tag}
                        </span>
                      </div>
                      <span className="font-mono text-xs text-text-muted">
                        {mode.cliFlag}
                      </span>
                    </div>
                    <p className="mt-1.5 text-sm leading-relaxed text-text-secondary">
                      {mode.summary}
                    </p>
                  </div>
                </button>
              );
            })}
          </div>

          {/* Right column: Dawn-style unified SpotlightCard + GlareHover Interactive Framing Stage */}
          <SpotlightCard
            id={`mode-panel-${activeMode.id}`}
            role="tabpanel"
            aria-labelledby={`mode-tab-${activeMode.id}`}
            spotlightColor="rgba(255, 0, 51, 0.14)"
            borderGlow={0.5}
            intensity={0.14}
            className="min-w-0 rounded-2xl p-5 sm:p-6"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border-hairline pb-4">
              <div>
                <h3 className="font-display text-lg font-semibold text-text-primary">
                  {activeMode.displayName}
                </h3>
                <p className="mt-0.5 font-mono text-xs text-text-muted">
                  {activeMode.framing.layoutRatioLabel}
                </p>
              </div>
              <span className="rounded-md bg-bg-raised px-2.5 py-1 font-mono text-xs tabular text-text-secondary">
                {activeMode.framing.sourceAspect} → {activeMode.framing.outputAspect} (
                {activeMode.framing.outputResolution})
              </span>
            </div>

            {/* Interactive Geometry Schematic inside subtle GlareHover glass sweep */}
            <GlareHover
              glareOpacity={0.14}
              transitionDuration={650}
              borderRadius="14px"
              borderColor="transparent"
              background="var(--color-bg-base)"
              className="mt-5 p-4 sm:p-5"
            >
              <motion.div
                key={activeMode.id}
                initial={{ opacity: 0.72, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.2, ease: [0.25, 1, 0.5, 1] }}
                className="grid items-center gap-6 sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,188px)]"
              >
                {/* 16:9 Source Frame */}
                <div className="min-w-0">
                  <div className="relative aspect-video w-full overflow-hidden rounded-xl border border-border-hover bg-bg-surface">
                    {/* Subtle rule-of-thirds studio guide */}
                    <div
                      className="pointer-events-none absolute inset-0 grid grid-cols-3 grid-rows-3 opacity-35"
                      aria-hidden="true"
                    >
                      <div className="border-r border-b border-border-hairline" />
                      <div className="border-r border-b border-border-hairline" />
                      <div className="border-b border-border-hairline" />
                      <div className="border-r border-b border-border-hairline" />
                      <div className="border-r border-b border-border-hairline" />
                      <div className="border-b border-border-hairline" />
                      <div className="border-r border-border-hairline" />
                      <div className="border-r border-border-hairline" />
                      <div />
                    </div>

                    {sourceRegions.map(region => {
                      const style = REGION_STYLES[region.role];
                      const { x, y, w, h } = region.sourceRect;
                      const compactLabel =
                        region.role === 'facecam' ? 'Facecam' : region.label;
                      const alignClass =
                        region.role === 'backdrop'
                          ? 'items-end justify-end'
                          : 'items-start justify-start';
                      return (
                        <div
                          key={`src-${region.id}`}
                          className={`absolute flex rounded-md border p-1 ${alignClass} ${style.box}`}
                          style={{
                            left: `${x}%`,
                            top: `${y}%`,
                            width: `${w}%`,
                            height: `${h}%`
                          }}
                        >
                          <span
                            className={`max-w-full whitespace-nowrap rounded border px-1 py-0.5 font-mono text-[10px] font-medium leading-none ${style.badge}`}
                          >
                            {compactLabel}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                  <div className="mt-2 flex items-center justify-between font-mono text-xs text-text-muted">
                    <span>Source {activeMode.framing.sourceAspect}</span>
                    <span className="tabular">1920×1080</span>
                  </div>
                </div>

                {/* Mapping connector */}
                <div className="flex flex-row items-center justify-center gap-1.5 text-text-muted sm:flex-col">
                  <ArrowRight
                    className="hidden h-4 w-4 text-text-secondary sm:block"
                    strokeWidth={1.75}
                    aria-hidden="true"
                  />
                  <ArrowDown
                    className="h-4 w-4 text-text-secondary sm:hidden"
                    strokeWidth={1.75}
                    aria-hidden="true"
                  />
                  <span className="font-mono text-[11px] tabular text-text-muted">
                    60 Hz
                  </span>
                </div>

                {/* 9:16 Output Frame */}
                <div className="mx-auto w-full max-w-[188px]">
                  <div className="relative aspect-[9/16] w-full overflow-hidden rounded-xl border border-border-hover bg-bg-surface">
                    {showPosterRef && (
                      <img
                        src={activeMode.posterSrc}
                        alt=""
                        aria-hidden="true"
                        loading="lazy"
                        width={1080}
                        height={1920}
                        className="pointer-events-none absolute inset-0 h-full w-full object-cover opacity-40"
                      />
                    )}

                    {activeMode.framing.regions.map(region => {
                      const style = REGION_STYLES[region.role];
                      const { x, y, w, h } = region.outputRect;
                      const isCaption = region.role === 'caption';
                      const isFullCanvas = w === 100 && h === 100;
                      const outputAlign =
                        region.role === 'backdrop'
                          ? 'justify-end pb-2.5'
                          : isFullCanvas && activeMode.id === 'greenscreen'
                            ? 'justify-start pt-3'
                            : activeMode.id === 'split' && region.role === 'facecam'
                              ? 'justify-center pb-3'
                              : activeMode.id === 'split' && region.role === 'gameplay'
                                ? 'justify-center pt-4'
                                : 'justify-center';
                      return (
                        <div
                          key={`out-${region.id}`}
                          className={`absolute flex flex-col items-center border p-1 text-center ${outputAlign} ${style.box} ${
                            isCaption
                              ? 'z-20 rounded-md'
                              : region.role === 'facecam' && activeMode.id === 'greenscreen'
                                ? 'z-10 rounded-lg'
                                : ''
                          }`}
                          style={{
                            left: `${x}%`,
                            top: `${y}%`,
                            width: `${w}%`,
                            height: `${h}%`
                          }}
                        >
                          <span
                            className={`max-w-full truncate rounded border px-1.5 py-0.5 font-mono text-[10px] font-medium leading-tight ${style.badge}`}
                          >
                            {region.label}
                          </span>
                          {!isCaption && (
                            <span className="mt-1 rounded bg-bg-base/85 px-1 font-mono text-[10px] tabular text-text-secondary">
                              {region.ratio}
                            </span>
                          )}
                        </div>
                      );
                    })}
                  </div>
                  <div className="mt-2 flex items-center justify-between font-mono text-xs text-text-muted">
                    <span>Output {activeMode.framing.outputAspect}</span>
                    <span className="tabular">{activeMode.framing.outputResolution}</span>
                  </div>
                </div>
              </motion.div>
            </GlareHover>

            {/* Technical framing & fallback specs */}
            <dl className="mt-6 grid gap-x-6 gap-y-4 border-t border-border-hairline pt-5 sm:grid-cols-2">
              <div className="min-w-0">
                <dt className="text-xs text-text-muted">Camera motion</dt>
                <dd className="mt-1 text-sm text-text-primary">
                  {activeMode.framing.cameraMotion}
                </dd>
              </div>
              <div className="min-w-0">
                <dt className="text-xs text-text-muted">Fallback rule</dt>
                <dd className="mt-1 text-sm text-text-primary">
                  {activeMode.framing.fallbackBehavior}
                </dd>
              </div>
              <div className="min-w-0">
                <dt className="text-xs text-text-muted">Caption anchor &amp; safe zone</dt>
                <dd className="mt-1 text-sm text-text-secondary">
                  {activeMode.framing.captionZone} — {activeMode.framing.safeZoneClearance}
                </dd>
              </div>
              <div className="min-w-0">
                <dt className="text-xs text-text-muted">Best for</dt>
                <dd className="mt-1 text-sm text-text-secondary">
                  {activeMode.bestFor}
                </dd>
              </div>
            </dl>

            {/* Footer command + interactive controls */}
            <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-border-hairline pt-4">
              <code className="rounded-lg bg-bg-base px-3 py-2 font-mono text-xs text-text-primary">
                quik-clip run vod.mp4 {activeMode.cliFlag}
              </code>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowPosterRef(prev => !prev)}
                  aria-pressed={showPosterRef}
                  className="btn-secondary inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-lg px-3.5 text-xs font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
                >
                  <Eye className="h-3.5 w-3.5 shrink-0 text-text-secondary" strokeWidth={1.75} aria-hidden="true" />
                  <span>{showPosterRef ? 'Hide still preview' : 'Overlay still frame'}</span>
                </button>

                {onPreviewInMonitor && (
                  <button
                    type="button"
                    onClick={() => onPreviewInMonitor(activeMode.id)}
                    className="btn-secondary inline-flex min-h-[44px] cursor-pointer items-center gap-2 rounded-lg px-3.5 text-xs font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
                  >
                    <Play className="h-3.5 w-3.5 shrink-0 text-accent-text" strokeWidth={1.75} aria-hidden="true" />
                    <span>Load in live monitor</span>
                  </button>
                )}
              </div>
            </div>
          </SpotlightCard>
        </div>
      </div>
    </section>
  );
}
