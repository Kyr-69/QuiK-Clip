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
              spotlightColor={idx % 2 === 0 ? 'var(--color-accent)' : 'var(--color-accent-ember)'}
              intensity={0.32}
              spotlightSize={250}
              borderGlow={0.45}
              ambient={false}
              flare={false}
              grain={0}
            >
              <p className="text-xs text-text-muted">{item.label}</p>
              <p className="font-display mt-2 text-2xl font-semibold tabular-nums tracking-[-0.02em] text-text-primary sm:text-[1.7rem]">
                {item.value}
              </p>
              <p className="mt-1.5 font-mono text-xs leading-relaxed text-text-secondary">
                {item.note}
              </p>
            </SpotlightCard>
          ))}
        </div>

        <div className="mt-6 flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-border-hairline pt-5 text-xs text-text-muted">
          <span className="font-medium text-text-primary">Runtime stack</span>
          {RUNTIME_STACK.map(dep => (
            <span key={dep} className="font-mono text-text-secondary">
              {dep}
            </span>
          ))}
        </div>
      </div>
    </section>
  );
}
