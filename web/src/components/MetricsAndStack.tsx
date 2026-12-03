import { RUNTIME_STACK, SPEC_METRICS } from '@/data/quikClipData';

export function MetricsAndStack() {
  return (
    <section className="border-b border-white/[0.08] bg-[#0B0B0D] py-12">
      <div className="mx-auto max-w-6xl px-6">
        <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-white/[0.08] bg-white/[0.08] lg:grid-cols-4">
          {SPEC_METRICS.map(item => (
            <div key={item.label} className="bg-[#111114] p-5">
              <p className="text-xs text-[#71717A]">{item.label}</p>
              <p className="mt-2 font-mono text-2xl font-medium tabular-nums text-[#F4F4F5]">
                {item.value}
              </p>
              <p className="mt-1 text-xs text-[#A1A1AA]">{item.note}</p>
            </div>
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
