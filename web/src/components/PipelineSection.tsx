import BlurText from '@/components/BlurText';
import SpotlightCard from '@/components/SpotlightCard';
import DecryptedText from '@/components/DecryptedText';
import { PIPELINE_STAGES } from '@/data/quikClipData';

const STAGE_SPAN_CLASSES = [
  'lg:col-span-5',
  'lg:col-span-7',
  'lg:col-span-6',
  'lg:col-span-6'
];

export function PipelineSection() {
  return (
    <section
      id="pipeline"
      aria-labelledby="pipeline-section-heading"
      className="border-b border-border-hairline bg-bg-base py-20"
    >
      <div className="mx-auto max-w-6xl px-6">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div className="min-w-0 max-w-2xl">
            <BlurText
              as="h2"
              id="pipeline-section-heading"
              text="Four deterministic stages from VOD to Publish Kit"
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
            Stage stamps cache audio and ASR work in your data folder, so switching clip modes or
            background presets skips upstream analysis.
          </p>
        </div>

        <div className="mt-10 grid gap-4 md:grid-cols-2 lg:grid-cols-12">
          {PIPELINE_STAGES.map((stage, idx) => (
            <SpotlightCard
              key={stage.step}
              theme="dark"
              spotlightColor={idx % 2 === 0 ? 'var(--color-accent)' : 'var(--color-accent-ember)'}
              intensity={0.32}
              spotlightSize={320}
              borderGlow={0.45}
              ambient={false}
              flare={false}
              grain={0}
              className={`flex flex-col justify-between p-6 ${STAGE_SPAN_CLASSES[idx] ?? 'lg:col-span-6'}`}
            >
              <div>
                <span className="font-mono text-xs tabular-nums text-text-muted">
                  <DecryptedText
                    text={stage.step}
                    animateOn="inViewHover"
                    sequential
                    speed={40}
                    scrambleColor={
                      idx % 2 === 0 ? 'var(--color-accent)' : 'var(--color-accent-ember)'
                    }
                  />
                </span>
                <h3 className="font-display mt-3 text-lg font-semibold tracking-[-0.015em] text-text-primary">
                  {stage.title}
                </h3>
                <p className="mt-2 text-sm leading-relaxed text-text-secondary">{stage.detail}</p>
              </div>
              <div className="mt-6 flex flex-wrap gap-1.5 border-t border-border-hairline pt-3.5">
                {stage.artifacts.map(artifact => (
                  <code
                    key={artifact}
                    className="rounded-md bg-bg-raised px-2 py-0.5 font-mono text-[11px] text-text-muted"
                  >
                    {artifact}
                  </code>
                ))}
              </div>
            </SpotlightCard>
          ))}
        </div>
      </div>
    </section>
  );
}
