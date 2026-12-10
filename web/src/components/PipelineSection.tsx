import { ArrowRight } from 'lucide-react';
import { SpotlightCard } from '@/components/reactbits';
import { PIPELINE_STAGES } from '@/data/quikClipData';

const STAGE_THEMES = [
  { spotlight: 'rgba(145, 70, 255, 0.14)', labelClass: 'text-stream-text' },
  { spotlight: 'rgba(245, 158, 11, 0.14)', labelClass: 'text-gold' },
  { spotlight: 'rgba(255, 0, 51, 0.14)', labelClass: 'text-accent-text' },
  { spotlight: 'rgba(16, 185, 129, 0.14)', labelClass: 'text-verified-text' }
] as const;

export function PipelineSection() {
  return (
    <section
      id="pipeline"
      aria-labelledby="pipeline-section-heading"
      className="border-b border-border-hairline bg-bg-base py-20 lg:py-28"
    >
      <div className="mx-auto max-w-6xl px-6">
        <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
          <div className="min-w-0 max-w-2xl">
            <h2
              id="pipeline-section-heading"
              className="font-display text-[clamp(1.75rem,3vw,2.5rem)] font-semibold leading-[1.12] tracking-[-0.025em] text-text-primary"
            >
              Four deterministic stages from source to Publish Kit
            </h2>
          </div>
          <p className="max-w-sm text-sm leading-[1.55] text-text-secondary">
            Stage stamps cache audio and ASR work on disk, so re-rendering a new crop mode or audio
            preset skips upstream analysis.
          </p>
        </div>

        <ol className="mt-10 grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
          {PIPELINE_STAGES.map((stage, idx) => {
            const isLast = idx === PIPELINE_STAGES.length - 1;
            const theme = STAGE_THEMES[idx % STAGE_THEMES.length];

            return (
              <li key={stage.step} className="min-w-0">
                <SpotlightCard
                  spotlightColor={theme.spotlight}
                  intensity={1}
                  borderGlow={0.85}
                  spotlightSize={250}
                  className="card-lift flex h-full min-w-0 flex-col justify-between rounded-xl p-5"
                >
                  <div className="min-w-0">
                    <div className="flex items-center justify-between gap-2">
                      <span className={`font-mono tabular text-xs font-medium ${theme.labelClass}`}>
                        Stage {stage.step}
                      </span>
                      {!isLast && (
                        <ArrowRight
                          className="hidden h-3.5 w-3.5 shrink-0 text-text-muted lg:block"
                          strokeWidth={1.6}
                          aria-hidden="true"
                        />
                      )}
                    </div>

                    <h3 className="font-display mt-3 text-base font-semibold leading-[1.25] tracking-[-0.015em] text-text-primary">
                      {stage.title}
                    </h3>

                    <p className="mt-2 text-sm leading-relaxed text-text-secondary">
                      {stage.detail}
                    </p>
                  </div>

                  <div className="mt-5 flex flex-wrap gap-1.5 border-t border-border-hairline pt-3.5">
                    {stage.artifacts.map(artifact => (
                      <code
                        key={artifact}
                        translate="no"
                        className="rounded-md bg-bg-raised px-2 py-0.5 font-mono text-xs text-text-secondary"
                      >
                        {artifact}
                      </code>
                    ))}
                  </div>
                </SpotlightCard>
              </li>
            );
          })}
        </ol>
      </div>
    </section>
  );
}
