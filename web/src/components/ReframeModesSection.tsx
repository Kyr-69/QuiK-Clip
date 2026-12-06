import { useRef, useState, type KeyboardEvent } from 'react';
import { Crosshair, Layers, Maximize2, PictureInPicture2 } from 'lucide-react';
import BlurText from '@/components/BlurText';
import BorderGlow from '@/components/BorderGlow';
import { StudioPreviewFrame } from '@/components/StudioPreviewFrame';
import { REFRAME_MODES, type ReframeModeId } from '@/data/quikClipData';

const MODE_ICONS: Record<ReframeModeId, typeof PictureInPicture2> = {
  greenscreen: PictureInPicture2,
  track: Crosshair,
  split: Layers,
  blur: Maximize2
};

export function ReframeModesSection() {
  const [selectedId, setSelectedId] = useState<ReframeModeId>('greenscreen');
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const activeMode = REFRAME_MODES.find(m => m.id === selectedId) ?? REFRAME_MODES[0];

  const handleTabKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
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
      className="border-b border-border-hairline bg-bg-base py-20"
    >
      <div className="mx-auto max-w-6xl px-6">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div className="min-w-0 max-w-2xl">
            <BlurText
              as="h2"
              id="modes-section-heading"
              text="Four vertical layouts built for streams and VODs"
              animateBy="words"
              direction="bottom"
              delay={45}
              stepDuration={0.28}
              blur={6}
              distance={18}
              className="font-display min-w-0 break-words text-[clamp(1.85rem,3.4vw,2.85rem)] font-semibold leading-[1.08] tracking-[-0.03em] text-text-primary"
            />
          </div>
          <p className="max-w-sm text-sm leading-relaxed text-text-secondary">
            Select a layout to inspect an actual 1080x1920 render. Facecams stay locked rather than
            panning across talking heads.
          </p>
        </div>

        <div className="mt-10 grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,312px)]">
          <div className="min-w-0 space-y-4">
            <div
              className="surface-glass-solid divide-y divide-border-hairline overflow-hidden rounded-2xl"
              role="tablist"
              aria-label="Vertical layout modes"
            >
              {REFRAME_MODES.map((mode, idx) => {
                const Icon = MODE_ICONS[mode.id];
                const selected = mode.id === selectedId;
                return (
                  <button
                    key={mode.id}
                    ref={el => {
                      tabRefs.current[idx] = el;
                    }}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    onClick={() => setSelectedId(mode.id)}
                    onKeyDown={e => handleTabKeyDown(e, idx)}
                    className={`relative flex w-full cursor-pointer items-start gap-4 px-5 py-4 text-left transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-text-primary ${
                      selected ? 'bg-bg-raised' : 'hover:bg-bg-hover'
                    }`}
                  >
                    {selected && (
                      <span
                        className="absolute inset-y-0 left-0 w-0.5 bg-accent"
                        aria-hidden="true"
                      />
                    )}
                    <div className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center text-text-secondary">
                      <Icon
                        className={`h-4 w-4 ${selected ? 'text-accent' : 'text-text-secondary'}`}
                        strokeWidth={1.5}
                        aria-hidden="true"
                      />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="font-display text-base font-medium text-text-primary">
                            {mode.displayName}
                          </span>
                          <span className="rounded-md bg-bg-glass-strong px-2 py-0.5 text-xs text-text-muted">
                            {mode.tag}
                          </span>
                        </div>
                        <span className="font-mono text-xs text-text-muted">{mode.cliFlag}</span>
                      </div>
                      <p className="mt-1 text-sm leading-relaxed text-text-secondary">
                        {mode.summary}
                      </p>
                    </div>
                  </button>
                );
              })}
            </div>

            <div className="surface-glass flex flex-wrap items-center justify-between gap-4 rounded-xl px-5 py-4">
              <div>
                <p className="text-xs text-text-muted">Best for</p>
                <p className="mt-1 text-sm text-text-primary">{activeMode.bestFor}</p>
              </div>
              <div className="text-left sm:text-right">
                <p className="text-xs text-text-muted">Layout flag</p>
                <p className="mt-1 font-mono text-xs text-text-primary">
                  quik-clip run vod.mp4 {activeMode.cliFlag}
                </p>
              </div>
            </div>
          </div>

          <div className="mx-auto w-full max-w-[312px]">
            <BorderGlow
              borderRadius={18}
              glowRadius={28}
              glowIntensity={0.62}
              fillOpacity={0.2}
              className="w-full"
            >
              <div className="p-2">
                <StudioPreviewFrame mode={activeMode} />
              </div>
            </BorderGlow>
          </div>
        </div>
      </div>
    </section>
  );
}
