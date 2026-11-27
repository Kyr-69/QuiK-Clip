import { useRef, useState, type KeyboardEvent } from 'react';
import { Crosshair, Columns2, Layers, Maximize2, PictureInPicture2 } from 'lucide-react';
import BlurText from '@/components/BlurText';
import { StudioPreviewFrame } from '@/components/StudioPreviewFrame';
import { REFRAME_MODES, type ReframeModeId } from '@/data/quikClipData';

const MODE_ICONS: Record<ReframeModeId, typeof PictureInPicture2> = {
  greenscreen: PictureInPicture2,
  track: Crosshair,
  split: Layers,
  blur: Maximize2,
  dual: Columns2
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
    <section id="modes" className="border-b border-[#1E1E24] bg-[#0B0B0D] py-20 sm:py-24">
      <div className="mx-auto max-w-6xl px-5 sm:px-8">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div>
            <span className="inline-flex items-center gap-2 font-mono text-xs uppercase tracking-[0.16em] text-[#FF0033]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#FF0033]" />
              5 Clip Styles
            </span>
            <BlurText
              text="Five vertical layouts, zero manual editing."
              animateBy="words"
              effect="blur"
              trigger="view"
              delay={35}
              className="mt-2 font-display text-3xl font-bold tracking-tight text-[#F4F4F5] sm:text-4xl"
            />
          </div>
          <p className="max-w-sm text-sm leading-relaxed text-[#A1A1AA]">
            Select a layout to inspect the live 9:16 output, framing behavior, and CLI flag.
          </p>
        </div>

        <div className="mt-10 grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_312px] lg:gap-10">
          {/* Left Column: Clean Style Selector List + Active Style Spec */}
          <div className="min-w-0">
            <div
              role="tablist"
              aria-label="Clip styles"
              aria-orientation="vertical"
              className="space-y-2.5"
            >
              {REFRAME_MODES.map((mode, index) => {
                const Icon = MODE_ICONS[mode.id];
                const isActive = mode.id === activeMode.id;

                return (
                  <button
                    key={mode.id}
                    ref={el => {
                      tabRefs.current[index] = el;
                    }}
                    id={`clip-style-tab-${mode.id}`}
                    type="button"
                    role="tab"
                    aria-selected={isActive}
                    aria-controls="clip-style-panel"
                    tabIndex={isActive ? 0 : -1}
                    onClick={() => setSelectedId(mode.id)}
                    onKeyDown={event => handleTabKeyDown(event, index)}
                    className={`group relative flex w-full cursor-pointer items-start gap-3.5 overflow-hidden rounded-xl border px-4 py-3.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#9146FF] ${
                      isActive
                        ? 'border-[#3F3F4E] bg-[#16161C]'
                        : 'border-[#1E1E24] bg-[#121216] hover:border-[#2C2C36] hover:bg-[#15151B]'
                    }`}
                  >
                    {/* Active left accent bar */}
                    <span
                      aria-hidden="true"
                      className="absolute inset-y-0 left-0 w-[3px] transition-opacity"
                      style={{
                        backgroundColor: mode.accent,
                        opacity: isActive ? 1 : 0
                      }}
                    />

                    <div
                      className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border transition-colors ${
                        isActive
                          ? 'border-[#2E2E3A] bg-[#0B0B0D]'
                          : 'border-[#1E1E24] bg-[#0B0B0D]'
                      }`}
                    >
                      <Icon
                        className="h-4 w-4 transition-colors"
                        style={{ color: isActive ? mode.accent : '#A1A1AA' }}
                        aria-hidden="true"
                      />
                    </div>

                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`font-display text-sm font-semibold sm:text-[15px] ${
                              isActive ? 'text-[#F4F4F5]' : 'text-[#E4E4E7]'
                            }`}
                          >
                            {mode.displayName}
                          </span>
                          <span
                            className={`rounded-md border px-1.5 py-0.5 font-mono text-[10px] font-medium tracking-[0.08em] ${
                              isActive
                                ? 'border-[#3F3F4E] bg-[#0B0B0D] text-[#E4E4E7]'
                                : 'border-[#1E1E24] bg-[#0B0B0D] text-[#8E8E99]'
                            }`}
                          >
                            {mode.badge}
                          </span>
                        </div>

                        {isActive && (
                          <code className="hidden rounded-md border border-[#27272F] bg-[#0B0B0D] px-2 py-0.5 font-mono text-[11px] text-[#D4D4D8] sm:inline-block">
                            {mode.cliFlag}
                          </code>
                        )}
                      </div>

                      <p className="mt-1 text-xs leading-relaxed text-[#A1A1AA] sm:text-[13px]">
                        {mode.tagline}
                      </p>
                    </div>
                  </button>
                );
              })}
            </div>

            {/* Active Style Details Panel */}
            <div
              id="clip-style-panel"
              role="tabpanel"
              aria-labelledby={`clip-style-tab-${activeMode.id}`}
              className="mt-4 rounded-xl border border-[#1E1E24] bg-[#121216] p-4 sm:p-5"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1E1E24] pb-3">
                <div className="flex items-center gap-2">
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ backgroundColor: activeMode.accent }}
                    aria-hidden="true"
                  />
                  <h3 className="font-display text-sm font-semibold text-[#F4F4F5]">
                    {activeMode.displayName}
                  </h3>
                </div>
                <code className="rounded-md border border-[#24242E] bg-[#0B0B0D] px-2 py-0.5 font-mono text-[11px] text-[#D4D4D8]">
                  {activeMode.cliFlag}
                </code>
              </div>

              <div className="mt-3.5 grid gap-4 sm:grid-cols-2">
                <div>
                  <div className="font-mono text-[10px] font-medium uppercase tracking-[0.14em] text-[#8E8E99]">
                    Best for
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-[#E4E4E7] sm:text-[13px]">
                    {activeMode.bestFor}
                  </p>
                </div>
                <div>
                  <div className="font-mono text-[10px] font-medium uppercase tracking-[0.14em] text-[#8E8E99]">
                    How it looks
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-[#A1A1AA] sm:text-[13px]">
                    {activeMode.howItLooks}
                  </p>
                </div>
              </div>
            </div>
          </div>

          {/* Right Column: Clean Stationary 9:16 Studio Monitor */}
          <div className="flex flex-col items-center lg:sticky lg:top-24">
            <div className="w-full max-w-[304px] sm:max-w-[312px]">
              <div className="rounded-[22px] border border-[#27272F] bg-[#0B0B0D] p-2 shadow-2xl">
                <div className="aspect-[9/16] w-full overflow-hidden rounded-[15px] border border-[#1E1E24] bg-[#0B0B0D]">
                  <StudioPreviewFrame mode={activeMode} borderless compact />
                </div>
              </div>

              <div className="mt-3 flex items-center justify-between gap-2 rounded-xl border border-[#1E1E24] bg-[#121216] px-3.5 py-2.5 font-mono text-[11px]">
                <span className="text-[#A1A1AA]">1080×1920 · 30fps</span>
                <code className="truncate rounded border border-[#1E1E24] bg-[#0B0B0D] px-2 py-0.5 text-[#E4E4E7]">
                  {activeMode.cliFlag}
                </code>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
