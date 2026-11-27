import { useState } from 'react';
import { ArrowRight, CheckCircle2, Github } from 'lucide-react';
import DarkVeil from '@/components/DarkVeil';
import SplitText from '@/components/SplitText';
import BlurText from '@/components/BlurText';
import ShinyText from '@/components/ShinyText';
import SpecularButton from '@/components/SpecularButton';
import { StudioPreviewFrame } from '@/components/StudioPreviewFrame';
import { REFRAME_MODES, type ReframeModeId } from '@/data/quikClipData';

export function HeroSection() {
  const [heroModeId, setHeroModeId] = useState<ReframeModeId>('greenscreen');
  const activeMode = REFRAME_MODES.find(m => m.id === heroModeId) ?? REFRAME_MODES[0];

  const scrollToQuickstart = () => {
    document.getElementById('mcp')?.scrollIntoView({ behavior: 'smooth' });
  };

  const openGithub = () => {
    window.open('https://github.com/Kyr-69/QuiK-Clip', '_blank', 'noopener,noreferrer');
  };

  return (
    <section
      id="overview"
      className="relative isolate overflow-hidden border-b border-[#1E1E24] bg-[#0B0B0D] pt-28 pb-20 sm:pt-32 sm:pb-24"
    >
      {/* WebGL DarkVeil Background tuned to matte black + subtle #9146FF / #FF0033 studio bleed */}
      <div className="pointer-events-none absolute inset-0 -z-20">
        <DarkVeil
          color="#9146FF"
          speed={0.45}
          scale={1.15}
          flow={0.85}
          warp={0.25}
          brightness={0.62}
          sheen={0.55}
          glow={0.65}
          grain={0.035}
          opacity={0.78}
          mouseInteraction={true}
          mouseStrength={0.35}
          className="h-full w-full"
        />
      </div>
      {/* Subtle matte black vignette + YouTube Red & Twitch Purple edge glows */}
      <div
        className="pointer-events-none absolute inset-0 -z-10"
        style={{
          background:
            'radial-gradient(60% 55% at 18% 20%, rgba(255, 0, 51, 0.14) 0%, transparent 65%), radial-gradient(50% 50% at 82% 28%, rgba(145, 70, 255, 0.16) 0%, transparent 68%), linear-gradient(180deg, rgba(11,11,13,0.42) 0%, rgba(11,11,13,0.72) 65%, #0B0B0D 100%)'
        }}
      />

      <div className="mx-auto grid max-w-6xl items-center gap-12 px-5 sm:px-8 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,0.8fr)] lg:gap-10">
        {/* Left Creator Copy */}
        <div className="flex flex-col items-start text-left">
          {/* Top Status Badges */}
          <div className="mb-6 flex flex-wrap items-center gap-2">
            <div className="inline-flex items-center gap-2.5 rounded-full border border-[#1E1E24] bg-[#121216]/90 px-3.5 py-1.5 backdrop-blur-md">
              <span className="relative flex h-2 w-2">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#FF0033] opacity-75" />
                <span className="relative inline-flex h-2 w-2 rounded-full bg-[#FF0033]" />
              </span>
              <ShinyText
                text="FREE & OPEN-SOURCE · RUNS ON YOUR OWN PC"
                color="#A1A1AA"
                shineColor="#F4F4F5"
                speed={2.8}
                shineWidth={38}
                className="font-mono text-[11px] font-medium tracking-[0.14em]"
              />
            </div>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/30 bg-amber-500/10 px-3 py-1.5 font-mono text-[11px] font-medium tracking-[0.12em] text-amber-300 backdrop-blur-md">
              <span className="h-1.5 w-1.5 rounded-full bg-amber-400" aria-hidden="true" />
              ACTIVE DEVELOPMENT · EARLY PREVIEW
            </span>
          </div>

          {/* SplitText Primary Headline */}
          <SplitText
            text="Turn long streams into viral Shorts. Automatically."
            tag="h1"
            splitType="words"
            effect="rise"
            trigger="load"
            delay={55}
            duration={0.85}
            textAlign="left"
            color="#F4F4F5"
            className="font-display text-4xl font-bold leading-[1.05] tracking-[-0.03em] sm:text-5xl lg:text-[3.55rem]"
          />

          {/* BlurText Subheadline */}
          <BlurText
            text="Paste a YouTube or Twitch link or drop a video—QuiK-Clip finds the best moments, crops to vertical 9:16, adds word-by-word captions, and mixes copyright-safe background music."
            animateBy="words"
            effect="blur"
            trigger="load"
            delay={26}
            stepDuration={0.28}
            direction="bottom"
            className="mt-5 max-w-xl text-base leading-relaxed text-[#A1A1AA] sm:text-lg"
          />

          {/* SpecularButton CTAs */}
          <div className="mt-8 flex flex-wrap items-center gap-4">
            <SpecularButton
              size="md"
              radius={14}
              tint="#FF0033"
              tintOpacity={0.92}
              textColor="#FFFFFF"
              lineColor="#FF7A93"
              baseColor="#FF0033"
              intensity={1.1}
              idleIntensity={0.45}
              glow={1.15}
              onClick={scrollToQuickstart}
              className="font-semibold"
            >
              <span>Start Clipping</span>
              <ArrowRight className="h-4 w-4" />
            </SpecularButton>

            <SpecularButton
              size="md"
              radius={14}
              tint="#121216"
              tintOpacity={0.92}
              textColor="#F4F4F5"
              lineColor="#9146FF"
              baseColor="#2C2C38"
              intensity={1.0}
              idleIntensity={0.4}
              glow={0.95}
              onClick={openGithub}
              className="font-medium"
            >
              <Github className="h-4 w-4 text-[#C4A1FF]" />
              <span>View on GitHub</span>
            </SpecularButton>
          </div>

          {/* Plain-English Creator Reassurance Strip */}
          <div className="mt-8 flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-[#1E1E24] pt-5 text-xs text-[#A1A1AA]">
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="h-3.5 w-3.5 text-[#FF0033]" />
              Zero watermarks or monthly fees
            </span>
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="h-3.5 w-3.5 text-[#9146FF]" />
              Ready for Shorts, TikTok &amp; Reels
            </span>
            <button
              type="button"
              onClick={openGithub}
              className="inline-flex cursor-pointer items-center gap-1.5 text-[#D4D4D8] transition-colors hover:text-white"
            >
              <Github className="h-3.5 w-3.5 text-[#9146FF]" />
              Open source on GitHub
            </button>
          </div>
        </div>

        {/* Right 9:16 Vertical Preview Monitor */}
        <div className="flex flex-col items-center lg:items-end">
          <div className="relative w-full max-w-[272px]">
            {/* Dual-accent ambient backplate */}
            <div
              className="pointer-events-none absolute -inset-4 -z-10 rounded-[32px] opacity-60 blur-2xl"
              style={{
                background:
                  'radial-gradient(circle at 25% 20%, rgba(255,0,51,0.28), transparent 55%), radial-gradient(circle at 80% 80%, rgba(145,70,255,0.32), transparent 60%)'
              }}
            />
            <div className="aspect-[9/16] w-full">
              <StudioPreviewFrame mode={activeMode} />
            </div>

            {/* Interactive quick style preview pills under frame */}
            <div
              className="mt-3 flex flex-wrap justify-center gap-1.5"
              role="tablist"
              aria-label="Hero vertical clip style preview"
            >
              {REFRAME_MODES.map(m => {
                const isSelected = m.id === activeMode.id;
                return (
                  <button
                    key={m.id}
                    type="button"
                    role="tab"
                    aria-selected={isSelected}
                    onClick={() => setHeroModeId(m.id)}
                    className={`cursor-pointer rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                      isSelected
                        ? 'border-[#FF0033] bg-[#FF0033]/15 text-white'
                        : 'border-[#1E1E24] bg-[#121216] text-[#A1A1AA] hover:border-[#9146FF]/60 hover:text-[#F4F4F5]'
                    }`}
                  >
                    {m.shortLabel}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
