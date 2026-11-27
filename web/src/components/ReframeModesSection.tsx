import { useState } from 'react';
import { Crosshair, Columns2, Layers, Maximize2, RotateCw, Sparkles } from 'lucide-react';
import BlurText from '@/components/BlurText';
import MagicBento, { type MagicBentoItem } from '@/components/MagicBento';
import TiltedCard from '@/components/TiltedCard';
import { ModeWireframeMini, StudioPreviewBack, StudioPreviewFrame } from '@/components/StudioPreviewFrame';
import { REFRAME_MODES, type ReframeModeId } from '@/data/quikClipData';

const MODE_ICONS: Record<ReframeModeId, typeof Sparkles> = {
  greenscreen: Sparkles,
  track: Crosshair,
  split: Layers,
  blur: Maximize2,
  dual: Columns2
};

export function ReframeModesSection() {
  const [selectedId, setSelectedId] = useState<ReframeModeId>('greenscreen');
  const [flipped, setFlipped] = useState(false);

  const activeMode = REFRAME_MODES.find(m => m.id === selectedId) ?? REFRAME_MODES[0];

  const bentoItems: MagicBentoItem[] = REFRAME_MODES.map(mode => {
    const Icon = MODE_ICONS[mode.id];
    const isActive = mode.id === selectedId;
    return {
      id: mode.id,
      label: mode.badge,
      title: mode.displayName,
      description: mode.tagline,
      icon: (
        <Icon
          className="h-4 w-4"
          style={{ color: isActive ? '#FF0033' : '#9146FF' }}
        />
      ),
      colSpan: mode.id === 'greenscreen' ? 2 : 1,
      visual: <ModeWireframeMini modeId={mode.id} active={isActive} />,
      onClick: () => {
        setSelectedId(mode.id);
        setFlipped(false);
      }
    };
  });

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
            Pick any style below to preview how your clip looks on a phone. Click the preview card to flip for tips on when to use it.
          </p>
        </div>

        <div className="mt-10 grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_310px]">
          {/* MagicBento 5-Style Selector Grid */}
          <div>
            <MagicBento
              items={bentoItems}
              columns={3}
              rowHeight={238}
              gap={14}
              radius={18}
              theme="dark"
              glowColor="#9146FF"
              enableBorderGlow={true}
              enableSpotlight={true}
              spotlightRadius={280}
              enableStars={true}
              particleCount={6}
              enableTilt={true}
              enableMagnetism={false}
              clickEffect={true}
              intro={false}
              textAutoHide={false}
            />
          </div>

          {/* TiltedCard Interactive 9:16 Preview */}
          <div className="flex flex-col items-center lg:sticky lg:top-24">
            <TiltedCard
              containerWidth="276px"
              containerHeight="490px"
              imageWidth="276px"
              imageHeight="490px"
              radius={22}
              rotateAmplitude={11}
              scaleOnHover={1.03}
              showTooltip={true}
              captionText={`${activeMode.displayName} — click to flip`}
              glare={0.45}
              glareColor={activeMode.accent}
              shadow={0.65}
              flipOnClick={true}
              flipped={flipped}
              onFlip={setFlipped}
              intro={false}
              backContent={<StudioPreviewBack mode={activeMode} />}
            >
              <StudioPreviewFrame mode={activeMode} />
            </TiltedCard>

            <div className="mt-4 flex w-full max-w-[276px] items-center justify-between rounded-xl border border-[#1E1E24] bg-[#121216] px-3.5 py-2.5">
              <div className="min-w-0">
                <div className="text-[10px] font-medium uppercase tracking-wider text-[#A1A1AA]">
                  Selected Style
                </div>
                <div className="truncate font-display text-sm font-semibold text-[#F4F4F5]">
                  {activeMode.displayName}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setFlipped(prev => !prev)}
                className="inline-flex shrink-0 cursor-pointer items-center gap-1.5 rounded-lg border border-[#1E1E24] bg-[#0B0B0D] px-2.5 py-1.5 text-xs font-medium text-[#C4A1FF] transition-colors hover:border-[#9146FF]"
              >
                <RotateCw className="h-3 w-3" />
                {flipped ? 'Preview' : 'Details'}
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
