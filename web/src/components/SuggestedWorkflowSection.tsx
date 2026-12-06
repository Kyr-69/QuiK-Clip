import { useEffect, useRef, useState } from 'react';
import { Check, Copy, Radio, Terminal, Tv } from 'lucide-react';
import BlurText from '@/components/BlurText';
import BorderGlow from '@/components/BorderGlow';
import GlareHover from '@/components/GlareHover';
import DecryptedText from '@/components/DecryptedText';
import { WORKFLOW_PLATFORMS, type WorkflowPlatformId } from '@/data/quikClipData';

export function SuggestedWorkflowSection() {
  const [platformId, setPlatformId] = useState<WorkflowPlatformId>('twitch');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const timeoutRef = useRef<number | null>(null);

  const activePlatform =
    WORKFLOW_PLATFORMS.find(p => p.id === platformId) ?? WORKFLOW_PLATFORMS[0];
  const isTwitch = activePlatform.id === 'twitch';

  useEffect(() => {
    return () => {
      if (timeoutRef.current !== null) {
        window.clearTimeout(timeoutRef.current);
      }
    };
  }, []);

  const copySnippet = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const textarea = document.createElement('textarea');
      textarea.value = text;
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
    }
    setCopiedKey(key);
    if (timeoutRef.current !== null) {
      window.clearTimeout(timeoutRef.current);
    }
    timeoutRef.current = window.setTimeout(() => {
      setCopiedKey(current => (current === key ? null : current));
      timeoutRef.current = null;
    }, 1800);
  };

  return (
    <section
      id="workflow"
      aria-labelledby="workflow-section-heading"
      className="relative border-b border-border-hairline bg-bg-base py-20"
    >
      <div className="mx-auto max-w-6xl px-6">
        <div className="flex flex-col justify-between gap-6 lg:flex-row lg:items-end">
          <div className="min-w-0 max-w-2xl">
            <BlurText
              as="h2"
              id="workflow-section-heading"
              text="Send a VOD link, let the agent clip it"
              animateBy="words"
              direction="bottom"
              delay={45}
              stepDuration={0.28}
              blur={6}
              distance={18}
              className="font-display min-w-0 break-words text-[clamp(1.85rem,3.4vw,2.85rem)] font-semibold leading-[1.08] tracking-[-0.03em] text-text-primary"
            />
            <p className="mt-3 max-w-xl text-sm leading-relaxed text-text-secondary sm:text-base">
              Paste a Twitch or YouTube VOD URL in your MCP client or terminal. QuiK-Clip picks the
              fastest analysis path automatically and downloads only the winning slices.
            </p>
          </div>

          {/* Interactive Source Selector */}
          <div
            className="surface-glass inline-flex w-fit shrink-0 items-center gap-1.5 rounded-xl p-1.5"
            role="tablist"
            aria-label="VOD source workflow"
          >
            {WORKFLOW_PLATFORMS.map(platform => {
              const selected = platform.id === activePlatform.id;
              const twitchTab = platform.id === 'twitch';
              return (
                <button
                  key={platform.id}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  onClick={() => setPlatformId(platform.id)}
                  className={`inline-flex cursor-pointer items-center gap-2 rounded-lg border px-3.5 py-2 text-sm font-medium transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary ${
                    selected
                      ? twitchTab
                        ? 'border-stream-border bg-stream-soft text-text-primary'
                        : 'border-accent-border bg-accent-soft text-text-primary'
                      : 'border-transparent text-text-secondary hover:bg-bg-hover hover:text-text-primary'
                  }`}
                >
                  {twitchTab ? (
                    <Tv className="h-4 w-4 text-stream" strokeWidth={1.5} aria-hidden="true" />
                  ) : (
                    <Radio className="h-4 w-4 text-accent" strokeWidth={1.5} aria-hidden="true" />
                  )}
                  <span>{platform.label}</span>
                  <span
                    className={`rounded-md px-2 py-0.5 text-xs font-normal ${
                      twitchTab
                        ? 'bg-stream-soft text-text-primary'
                        : 'bg-bg-raised text-text-secondary'
                    }`}
                  >
                    {platform.badge}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Main Workflow Console (BorderGlow wrapper, hairline-divided interior - zero nested cards) */}
        <div className="mt-10">
          <BorderGlow
            borderRadius={16}
            glowRadius={30}
            glowIntensity={0.62}
            fillOpacity={0.2}
            className="w-full"
          >
            <div className="divide-y divide-border-hairline">
              {/* Row 1: Platform summary & signal telemetry */}
              <div className="grid gap-8 p-6 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,0.85fr)] lg:p-8">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span
                      className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium ${
                        isTwitch
                          ? 'border-stream-border bg-stream-soft text-text-primary'
                          : 'border-border-strong bg-bg-raised text-text-primary'
                      }`}
                    >
                      {activePlatform.label}
                    </span>
                    <span className="text-xs text-text-muted">{activePlatform.badge}</span>
                  </div>

                  <h3 className="font-display mt-3 text-xl font-semibold tracking-[-0.02em] text-text-primary sm:text-2xl">
                    {activePlatform.headline}
                  </h3>

                  <p className="mt-2.5 text-sm leading-relaxed text-text-secondary">
                    {activePlatform.summary}
                  </p>

                  {activePlatform.tradeoffNote && (
                    <p className="mt-3 border-l-2 border-accent-ember pl-3 text-xs leading-relaxed text-text-secondary">
                      {activePlatform.tradeoffNote}
                    </p>
                  )}
                </div>

                {/* Telemetry signal strip (transform: scaleX only - never animating width) */}
                <div className="min-w-0 lg:border-l lg:border-border-hairline lg:pl-8">
                  <div className="flex items-baseline justify-between gap-2">
                    <p className="text-xs font-medium text-text-primary">
                      Active detection signals
                    </p>
                    <span className="font-mono text-xs tabular-nums text-text-muted">
                      {activePlatform.signals.length} inputs
                    </span>
                  </div>

                  <div className="mt-4 space-y-3.5">
                    {activePlatform.signals.map(signal => (
                      <div key={signal.label} className="min-w-0">
                        <div className="flex items-baseline justify-between gap-3 text-xs">
                          <span className="truncate font-medium text-text-primary">
                            {signal.label}
                          </span>
                          <span className="shrink-0 font-mono text-[11px] text-text-muted">
                            {signal.note}
                          </span>
                        </div>
                        <div
                          className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-bg-raised"
                          aria-hidden="true"
                        >
                          <div
                            className={`h-full w-full origin-left rounded-full transition-transform duration-300 ease-out ${
                              signal.emphasis === 'primary'
                                ? isTwitch
                                  ? 'bg-stream'
                                  : 'bg-accent'
                                : signal.emphasis === 'secondary'
                                  ? 'bg-accent-ember'
                                  : 'bg-text-muted'
                            }`}
                            style={{ transform: `scaleX(${signal.weight})` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              {/* Row 2: Copyable Agent Prompt & CLI One-Liner (hairline split, no nested cards) */}
              <div className="grid divide-y divide-border-hairline lg:grid-cols-2 lg:divide-x lg:divide-y-0">
                <div className="flex flex-col justify-between gap-3 bg-bg-base/45 p-6">
                  <div className="flex items-center justify-between gap-3">
                    <span className="text-xs font-medium text-text-secondary">
                      Example agent prompt
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        copySnippet(`${activePlatform.id}-prompt`, activePlatform.agentPrompt)
                      }
                      aria-label={
                        copiedKey === `${activePlatform.id}-prompt`
                          ? 'Agent prompt copied'
                          : 'Copy example agent prompt'
                      }
                      className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-border-strong bg-bg-raised px-2.5 text-xs font-medium text-text-primary transition-colors duration-150 hover:bg-bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
                    >
                      {copiedKey === `${activePlatform.id}-prompt` ? (
                        <>
                          <Check className="h-4 w-4 text-text-primary" strokeWidth={1.5} aria-hidden="true" />
                          <span>Copied</span>
                        </>
                      ) : (
                        <>
                          <Copy className="h-4 w-4 text-text-secondary" strokeWidth={1.5} aria-hidden="true" />
                          <span>Copy prompt</span>
                        </>
                      )}
                    </button>
                  </div>
                  <p className="font-mono text-xs leading-relaxed text-text-primary">
                    {activePlatform.agentPrompt}
                  </p>
                </div>

                <div className="flex flex-col justify-between gap-3 bg-bg-base/45 p-6">
                  <div className="flex items-center justify-between gap-3">
                    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-text-secondary">
                      <Terminal className="h-4 w-4 text-text-muted" strokeWidth={1.5} aria-hidden="true" />
                      <span>CLI equivalent</span>
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        copySnippet(`${activePlatform.id}-cli`, activePlatform.cliCommand)
                      }
                      aria-label={
                        copiedKey === `${activePlatform.id}-cli`
                          ? 'CLI command copied'
                          : 'Copy CLI command'
                      }
                      className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-border-strong bg-bg-raised px-2.5 text-xs font-medium text-text-primary transition-colors duration-150 hover:bg-bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
                    >
                      {copiedKey === `${activePlatform.id}-cli` ? (
                        <>
                          <Check className="h-4 w-4 text-text-primary" strokeWidth={1.5} aria-hidden="true" />
                          <span>Copied</span>
                        </>
                      ) : (
                        <>
                          <Copy className="h-4 w-4 text-text-secondary" strokeWidth={1.5} aria-hidden="true" />
                          <span>Copy CLI</span>
                        </>
                      )}
                    </button>
                  </div>
                  <pre className="overflow-x-auto font-mono text-xs leading-relaxed text-text-primary">
                    <code>{activePlatform.cliCommand}</code>
                  </pre>
                </div>
              </div>
            </div>
          </BorderGlow>
        </div>

        {/* 3-Step Pipeline Visualization with GlareHover */}
        <div className="mt-6 grid gap-4 md:grid-cols-3">
          {activePlatform.steps.map(item => (
            <GlareHover
              key={`${activePlatform.id}-${item.step}`}
              width="100%"
              height="100%"
              background="var(--color-bg-surface)"
              borderColor="var(--color-border-hairline)"
              borderRadius="14px"
              glareColor={isTwitch ? 'var(--color-stream)' : 'var(--color-accent-ember)'}
              glareOpacity={0.18}
              glareAngle={-38}
              glareSize={42}
              variant="sheen"
              rimGlint={true}
              className="h-full"
            >
              <div className="flex h-full flex-col justify-between p-5">
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs tabular-nums text-text-muted">
                      <DecryptedText
                        key={`${activePlatform.id}-${item.step}`}
                        text={item.step}
                        animateOn="inViewHover"
                        sequential
                        speed={35}
                        scrambleColor={isTwitch ? 'var(--color-stream)' : 'var(--color-accent)'}
                      />
                    </span>
                    <code className="truncate font-mono text-[11px] text-text-secondary">
                      {item.toolCall}
                    </code>
                  </div>

                  <h4 className="font-display mt-3 text-base font-semibold tracking-[-0.01em] text-text-primary">
                    {item.title}
                  </h4>

                  <p className="mt-2 text-sm leading-relaxed text-text-secondary">{item.detail}</p>
                </div>

                <div className="mt-5 flex flex-wrap gap-1.5 border-t border-border-hairline pt-3">
                  {item.artifacts.map(artifact => (
                    <code
                      key={artifact}
                      className="rounded-md bg-bg-raised px-2 py-0.5 font-mono text-[11px] text-text-muted"
                    >
                      {artifact}
                    </code>
                  ))}
                </div>
              </div>
            </GlareHover>
          ))}
        </div>
      </div>
    </section>
  );
}
