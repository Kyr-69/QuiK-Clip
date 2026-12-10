import { CountUp } from '@/components/reactbits';
import { SPEC_METRICS } from '@/data/quikClipData';

const STACK_ITEMS = [
  'FFmpeg',
  'YOLOv11',
  'faster-whisper',
  'Silero VAD',
  'PySceneDetect',
  'TwitchDownloaderCLI',
  'yt-dlp',
  'FastMCP'
] as const;

const METRIC_ACCENTS = [
  { rule: 'bg-accent', label: 'text-accent-text' },
  { rule: 'bg-verified', label: 'text-verified-text' },
  { rule: 'bg-gold', label: 'text-gold' },
  { rule: 'bg-stream', label: 'text-stream-text' }
] as const;

function formatSpecNote(note: string): string {
  return note.replace(/\s*·\s*/g, ', ');
}

function renderAnimatedMetric(value: string, index: number) {
  const dimensionMatch = value.match(/^(\d+)\s*[x×]\s*(\d+)(.*)$/i);
  if (dimensionMatch) {
    const [, first, second, trailing] = dimensionMatch;
    return (
      <span className="inline-flex items-baseline">
        <CountUp to={Number(first)} duration={1.1} delay={index * 0.06} easing="expo" />
        <span className="mx-0.5 text-text-muted" aria-hidden="true">
          ×
        </span>
        <span className="sr-only"> by </span>
        <CountUp to={Number(second)} duration={1.25} delay={index * 0.06 + 0.08} easing="expo" />
        {trailing ? <span>{trailing}</span> : null}
      </span>
    );
  }

  const numericMatch = value.match(/^([^-\d]*)(-?\d+(?:\.\d+)?)(.*)$/);
  if (numericMatch) {
    const [, prefix, rawNum, suffix] = numericMatch;
    return (
      <CountUp
        to={Number(rawNum)}
        prefix={prefix}
        suffix={suffix}
        duration={1.05}
        delay={index * 0.06}
        easing="expo"
      />
    );
  }

  return <span>{value}</span>;
}

export function MetricsAndStack() {
  return (
    <section
      aria-label="Technical telemetry and local runtime stack"
      className="border-b border-border-hairline bg-bg-base py-12 lg:py-16"
    >
      <div className="mx-auto max-w-6xl px-6">
        {/* Borderless PlayHorizon typographic telemetry strip */}
        <dl className="grid grid-cols-1 gap-y-8 sm:grid-cols-2 sm:gap-x-8 lg:grid-cols-4 lg:gap-0 lg:divide-x lg:divide-border-hairline">
          {SPEC_METRICS.map((item, idx) => {
            const accent = METRIC_ACCENTS[idx % METRIC_ACCENTS.length];
            return (
              <div
                key={item.label}
                className="flex min-w-0 flex-col justify-between lg:px-7 lg:first:pl-0 lg:last:pr-0"
              >
                <dt className="flex items-center gap-2 text-xs font-medium">
                  <span
                    className={`h-3 w-0.5 shrink-0 rounded-full ${accent.rule}`}
                    aria-hidden="true"
                  />
                  <span className={accent.label}>{item.label}</span>
                </dt>
                <dd className="mt-2.5 min-w-0">
                  <p className="font-display tabular text-[1.75rem] font-semibold leading-none tracking-[-0.025em] text-text-primary sm:text-[2rem]">
                    {renderAnimatedMetric(item.value, idx)}
                  </p>
                  <p className="mt-2.5 font-mono text-xs leading-relaxed text-text-secondary">
                    {formatSpecNote(item.note)}
                  </p>
                </dd>
              </div>
            );
          })}
        </dl>

        {/* Living GPU-composited runtime stack marquee */}
        <div className="mt-10 flex min-w-0 flex-col gap-3 border-t border-border-hairline pt-6 sm:flex-row sm:items-center sm:gap-5">
          <span className="shrink-0 text-xs font-medium text-text-muted">Runtime stack</span>
          <div className="marquee-viewport w-full min-w-0 sm:flex-1" role="region" aria-label="Local runtime stack">
            <div className="marquee-track">
              <ul className="marquee-group">
                {STACK_ITEMS.map(dep => (
                  <li
                    key={dep}
                    translate="no"
                    className="shrink-0 rounded-md border border-border-hairline bg-bg-surface px-3 py-1.5 font-mono text-xs text-text-secondary transition-colors duration-150 hover:border-border-hover hover:text-text-primary"
                  >
                    {dep}
                  </li>
                ))}
              </ul>
              <ul className="marquee-group motion-reduce:hidden" aria-hidden="true">
                {STACK_ITEMS.map(dep => (
                  <li
                    key={`dup-${dep}`}
                    translate="no"
                    className="shrink-0 rounded-md border border-border-hairline bg-bg-surface px-3 py-1.5 font-mono text-xs text-text-secondary transition-colors duration-150 hover:border-border-hover hover:text-text-primary"
                  >
                    {dep}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
