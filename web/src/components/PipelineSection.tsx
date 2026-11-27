import { useState } from 'react';
import { ArrowRight, Clapperboard, Crop, Download, Flame, Music2, Sparkles } from 'lucide-react';
import AnimatedContent from '@/components/AnimatedContent';
import AnimatedList, { type AnimatedListEntry } from '@/components/AnimatedList';
import BlurText from '@/components/BlurText';
import { BG_PRESETS, PIPELINE_STAGES } from '@/data/quikClipData';

const STAGE_ICONS = [Download, Flame, Sparkles, Crop, Clapperboard];

export function PipelineSection() {
  const [activeIndex, setActiveIndex] = useState(0);
  const activeStage = PIPELINE_STAGES[activeIndex] ?? PIPELINE_STAGES[0];

  const listItems: AnimatedListEntry[] = PIPELINE_STAGES.map((stage, idx) => {
    const Icon = STAGE_ICONS[idx % STAGE_ICONS.length];
    return {
      id: stage.id,
      icon: <Icon className="h-4 w-4 text-[#C4A1FF]" />,
      title: `${stage.step}. ${stage.title}`,
      description: stage.subtitle
    };
  });

  return (
    <section id="pipeline" className="border-b border-[#1E1E24] bg-[#0B0B0D] py-20 sm:py-24">
      <div className="mx-auto max-w-6xl px-5 sm:px-8">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div>
            <span className="inline-flex items-center gap-2 font-mono text-xs uppercase tracking-[0.16em] text-[#9146FF]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#9146FF]" />
              How It Works
            </span>
            <BlurText
              text="Five simple steps from long stream to ready-to-post Short."
              animateBy="words"
              effect="blur"
              trigger="view"
              delay={35}
              className="mt-2 font-display text-3xl font-bold tracking-tight text-[#F4F4F5] sm:text-4xl"
            />
          </div>
          <p className="max-w-sm text-sm leading-relaxed text-[#A1A1AA]">
            No timeline scrubbing, no manual keyframing, and no editing software required. Click any step to see what happens.
          </p>
        </div>

        {/* Compact 5-Step Horizontal Story Strip */}
        <div className="mt-8 flex flex-wrap items-center gap-2 rounded-2xl border border-[#1E1E24] bg-[#121216] p-3">
          {PIPELINE_STAGES.map((stage, idx) => {
            const selected = idx === activeIndex;
            return (
              <div key={stage.id} className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setActiveIndex(idx)}
                  className={`cursor-pointer rounded-xl border px-3 py-1.5 text-xs font-medium transition-colors ${
                    selected
                      ? 'border-[#FF0033] bg-[#FF0033]/15 font-semibold text-white'
                      : 'border-[#1E1E24] bg-[#0B0B0D] text-[#A1A1AA] hover:border-[#9146FF]/60 hover:text-[#F4F4F5]'
                  }`}
                >
                  <span className="mr-1.5 font-mono opacity-60">{stage.step}</span>
                  {stage.title}
                </button>
                {idx < PIPELINE_STAGES.length - 1 && (
                  <ArrowRight className="hidden h-3.5 w-3.5 text-[#3F3F4E] sm:block" />
                )}
              </div>
            );
          })}
        </div>

        {/* AnimatedList (Left) + AnimatedContent Step Story (Right) */}
        <div className="mt-8 grid items-start gap-6 lg:grid-cols-[360px_minmax(0,1fr)]">
          <div className="w-full">
            <AnimatedList
              items={listItems}
              initialSelectedIndex={0}
              onItemSelect={(_item, idx) => setActiveIndex(idx)}
              selectOnHover={false}
              enableArrowNavigation={true}
              animation="slide"
              animateOnce={true}
              showGradients={false}
              displayScrollbar={false}
              frame={true}
              theme="dark"
              accentColor="#9146FF"
              radius={14}
              gap={8}
              width="100%"
              maxHeight={420}
              style={{ background: '#121216' }}
            />
          </div>

          <AnimatedContent
            key={activeStage.id}
            distance={18}
            direction="vertical"
            duration={0.45}
            ease="power3.out"
            trigger="mount"
            className="rounded-2xl border border-[#1E1E24] bg-[#121216] p-6 sm:p-7"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="inline-flex items-center gap-2.5">
                <span className="rounded-lg bg-[#FF0033]/15 px-2.5 py-1 font-mono text-xs font-semibold text-[#FF4D6D]">
                  STEP {activeStage.step}
                </span>
                <h3 className="font-display text-2xl font-bold text-[#F4F4F5]">
                  {activeStage.title}
                </h3>
              </div>
              <span className="rounded-full border border-[#1E1E24] bg-[#0B0B0D] px-3 py-1 text-xs font-medium text-[#C4A1FF]">
                {activeStage.subtitle}
              </span>
            </div>

            <p className="mt-4 text-sm leading-relaxed text-[#D4D4D8] sm:text-base">
              {activeStage.summary}
            </p>

            <ul className="mt-5 space-y-2.5">
              {activeStage.details.map((line, i) => (
                <li
                  key={i}
                  className="flex items-start gap-2.5 rounded-xl border border-[#1E1E24] bg-[#0B0B0D]/80 px-3.5 py-2.5 text-xs leading-relaxed text-[#A1A1AA] sm:text-sm"
                >
                  <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-[#9146FF]" />
                  <span>{line}</span>
                </li>
              ))}
            </ul>

            <div className="mt-5 flex flex-wrap items-center gap-2">
              {activeStage.highlights.map(item => (
                <span
                  key={item}
                  className="rounded-lg border border-[#1E1E24] bg-[#18181F] px-2.5 py-1 text-xs font-medium text-[#F4F4F5]"
                >
                  {item}
                </span>
              ))}
            </div>

            <div className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-[#1E1E24] pt-4 text-xs">
              <span className="font-medium text-[#A1A1AA]">What you get</span>
              <span className="font-medium text-[#F4F4F5]">{activeStage.resultLabel}</span>
            </div>
          </AnimatedContent>
        </div>

        {/* 6 Copyright-Safe Background Music Vibes */}
        <AnimatedContent
          distance={24}
          duration={0.6}
          trigger="scroll"
          threshold={0.1}
          className="mt-8 rounded-2xl border border-[#1E1E24] bg-[#121216] p-5 sm:p-6"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <Music2 className="h-4 w-4 text-[#FF0033]" />
              <h4 className="font-display text-base font-semibold text-[#F4F4F5]">
                6 Copyright-Safe Background Music Vibes
              </h4>
            </div>
            <span className="text-xs text-[#A1A1AA]">
              Music automatically softens while you speak—zero copyright strikes
            </span>
          </div>

          <div className="mt-4 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
            {BG_PRESETS.map(preset => (
              <div
                key={preset.id}
                className="flex items-center justify-between rounded-xl border border-[#1E1E24] bg-[#0B0B0D] px-3.5 py-2.5"
              >
                <div className="min-w-0">
                  <div className="text-xs font-semibold text-[#F4F4F5]">
                    {preset.label}
                  </div>
                  <div className="truncate text-[11px] text-[#A1A1AA]">{preset.vibe}</div>
                </div>
                <span className="ml-3 shrink-0 rounded-full border border-[#1E1E24] bg-[#14141B] px-2 py-0.5 text-[10px] font-medium text-[#C4A1FF]">
                  {preset.tag}
                </span>
              </div>
            ))}
          </div>
        </AnimatedContent>
      </div>
    </section>
  );
}
