import SpotlightCard from '@/components/SpotlightCard';
import { RUNTIME_STACK, SPEC_METRICS } from '@/data/quikClipData';

export function MetricsAndStack() {
  return (
    <section className="border-b border-white/[0.08] bg-[#0B0B0D] py-12">
      <div className="mx-auto max-w-6xl px-6">
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          {SPEC_METRICS.map((item, idx) => (
            <SpotlightCard
              key={item.label}
              theme="dark"
              spotlightColor={idx % 2 === 0 ? '#FF0033' : '#9146FF'}
              intensity={0.45}
              spotlightSize={260}
              borderGlow={0.45}
              ambient={false}
              flare={false}
              grain={0}
            >
              <p className="text-xs text-[#71717A]">{item.label}</p>
              <p className="mt-2 font-mono text-2xl font-medium tabular-nums text-[#F4F4F5]">
                {item.value}
              </p>
              <p className="mt-1 text-xs text-[#A1A1AA]">{item.note}</p>
            </SpotlightCard>
          ))}
        </div>

        <div className="mt-6 flex flex-wrap items-center gap-x-6 gap-y-2 text-xs text-[#71717A]">
          <span className="font-medium text-[#A1A1AA]">Runtime stack</span>
          {RUNTIME_STACK.map(dep => (
            <span key={dep} className="font-mono text-[#A1A1AA]">
              {dep}
            </span>
          ))}
        </div>
      </div>
    </section>
  );
}
