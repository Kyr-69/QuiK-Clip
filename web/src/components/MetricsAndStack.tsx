import SpotlightCard from '@/components/SpotlightCard';
import { RUNTIME_STACK, SPEC_METRICS } from '@/data/quikClipData';

export function MetricsAndStack() {
  return (
    <section className="border-b border-border-hairline bg-bg-base py-12">
      <div className="mx-auto max-w-6xl px-6">
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          {SPEC_METRICS.map((item, idx) => (
            <SpotlightCard
              key={item.label}
              theme="dark"
              spotlightColor={idx % 2 === 0 ? 'var(--color-accent)' : 'var(--color-stream)'}
              intensity={0.45}
              spotlightSize={260}
              borderGlow={0.45}
              ambient={false}
              flare={false}
              grain={0}
            >
              <p className="text-xs text-text-muted">{item.label}</p>
              <p className="mt-2 font-mono text-2xl font-medium tabular-nums text-text-primary">
                {item.value}
              </p>
              <p className="mt-1 text-xs text-text-secondary">{item.note}</p>
            </SpotlightCard>
          ))}
        </div>

        <div className="mt-6 flex flex-wrap items-center gap-x-6 gap-y-2 text-xs text-text-muted">
          <span className="font-medium text-text-secondary">Runtime stack</span>
          {RUNTIME_STACK.map(dep => (
            <span key={dep} className="text-text-secondary">
              {dep}
            </span>
          ))}
        </div>
      </div>
    </section>
  );
}
