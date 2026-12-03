import { PIPELINE_STAGES } from '@/data/quikClipData';

export function PipelineSection() {
  return (
    <section id="pipeline" className="border-b border-white/[0.08] bg-[#0B0B0D] py-20">
      <div className="mx-auto max-w-6xl px-6">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div>
            <p className="text-sm font-medium text-[#A1A1AA]">Pipeline</p>
            <h2 className="mt-2 text-3xl font-semibold tracking-[-0.02em] text-[#F4F4F5]">
              Four deterministic stages from VOD to Publish Kit
            </h2>
          </div>
          <p className="max-w-sm text-sm leading-relaxed text-[#A1A1AA]">
            Stage stamps cache audio and ASR work in your data folder, so switching clip modes or
            background presets skips upstream analysis.
          </p>
        </div>

        <div className="mt-10 grid gap-4 md:grid-cols-2 lg:grid-cols-4">
          {PIPELINE_STAGES.map(stage => (
            <div
              key={stage.step}
              className="flex flex-col justify-between rounded-xl border border-white/[0.08] bg-[#111114] p-5"
            >
              <div>
                <span className="font-mono text-xs tabular-nums text-[#71717A]">{stage.step}</span>
                <h3 className="mt-3 text-base font-medium text-[#F4F4F5]">{stage.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-[#A1A1AA]">{stage.detail}</p>
              </div>
              <p className="mt-6 border-t border-white/[0.08] pt-3 font-mono text-[11px] text-[#71717A]">
                {stage.artifacts}
              </p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
