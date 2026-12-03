import { useRef, useState, type KeyboardEvent } from 'react';
import { Columns2, Crosshair, Layers, Maximize2, PictureInPicture2 } from 'lucide-react';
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
    <section id="modes" className="border-b border-white/[0.08] bg-[#0B0B0D] py-20">
      <div className="mx-auto max-w-6xl px-6">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div>
            <p className="text-sm font-medium text-[#A1A1AA]">Clip styles</p>
            <h2 className="mt-2 text-3xl font-semibold tracking-[-0.02em] text-[#F4F4F5]">
              Five vertical layouts built for streams and VODs
            </h2>
          </div>
          <p className="max-w-sm text-sm leading-relaxed text-[#A1A1AA]">
            Select a layout to inspect an actual 1080x1920 render. Facecams stay locked rather than
            panning across talking heads.
          </p>
        </div>

        <div className="mt-10 grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_320px]">
          <div className="space-y-4">
            <div
              className="divide-y divide-white/[0.08] overflow-hidden rounded-xl border border-white/[0.08] bg-[#111114]"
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
                    className={`relative flex w-full cursor-pointer items-start gap-4 px-5 py-4 text-left transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#F4F4F5]/40 ${
                      selected ? 'bg-[#17171C]' : 'hover:bg-[#17171C]/50'
                    }`}
                  >
                    {selected && (
                      <span
                        className="absolute inset-y-0 left-0 w-0.5 bg-[#FF0033]"
                        aria-hidden="true"
                      />
                    )}
                    <div className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center text-[#A1A1AA]">
                      <Icon className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-sm font-medium text-[#F4F4F5]">
                          {mode.displayName}
                        </span>
                        <span className="font-mono text-xs text-[#71717A]">{mode.cliFlag}</span>
                      </div>
                      <p className="mt-1 text-sm leading-relaxed text-[#A1A1AA]">{mode.summary}</p>
                    </div>
                  </button>
                );
              })}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-white/[0.08] bg-[#111114] px-5 py-4">
              <div>
                <p className="text-xs text-[#71717A]">Best for</p>
                <p className="mt-1 text-sm text-[#F4F4F5]">{activeMode.bestFor}</p>
              </div>
              <div className="text-left sm:text-right">
                <p className="text-xs text-[#71717A]">Layout flag</p>
                <p className="mt-1 font-mono text-xs text-[#F4F4F5]">
                  quik-clip run vod.mp4 {activeMode.cliFlag}
                </p>
              </div>
            </div>
          </div>

          <div className="mx-auto w-full max-w-[320px] rounded-2xl border border-white/[0.08] bg-[#111114] p-2">
            <StudioPreviewFrame mode={activeMode} />
          </div>
        </div>
      </div>
    </section>
  );
}
