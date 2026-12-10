import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { Check, Copy, Radio, Terminal, Tv } from 'lucide-react';
import { GlareHover, SpotlightCard } from '@/components/reactbits';
import { WORKFLOW_PLATFORMS, type WorkflowPlatformId } from '@/data/quikClipData';

function formatSignalNote(note: string): string {
  return note.replace(/\s*·\s*/g, ' — ');
}

export function SuggestedWorkflowSection() {
  const [platformId, setPlatformId] = useState<WorkflowPlatformId>('twitch');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [liveAnnouncement, setLiveAnnouncement] = useState('');
  const timeoutRef = useRef<number | null>(null);
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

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

  const copySnippet = async (key: string, label: string, text: string) => {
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
    setLiveAnnouncement(`${label} copied to clipboard.`);
    if (timeoutRef.current !== null) {
      window.clearTimeout(timeoutRef.current);
    }
    timeoutRef.current = window.setTimeout(() => {
      setCopiedKey(current => (current === key ? null : current));
      timeoutRef.current = null;
    }, 1800);
  };

  const handleTabKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const total = WORKFLOW_PLATFORMS.length;
    let nextIndex: number | null = null;

    if (event.key === 'ArrowRight') nextIndex = (index + 1) % total;
    else if (event.key === 'ArrowLeft') nextIndex = (index - 1 + total) % total;
    else if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = total - 1;

    if (nextIndex !== null) {
      event.preventDefault();
      const target = WORKFLOW_PLATFORMS[nextIndex];
      setPlatformId(target.id);
      tabRefs.current[nextIndex]?.focus();
    }
  };

  const promptKey = `${activePlatform.id}-prompt`;
  const cliKey = `${activePlatform.id}-cli`;

  return (
    <section
      id="workflow"
      aria-labelledby="workflow-section-heading"
      className="border-b border-border-hairline bg-bg-base py-20 lg:py-28"
    >
      <div className="mx-auto max-w-6xl px-6">
        <span className="sr-only" aria-live="polite">
          {liveAnnouncement}
        </span>

        <div className="flex flex-col justify-between gap-6 lg:flex-row lg:items-end">
          <div className="min-w-0 max-w-2xl">
            <h2
              id="workflow-section-heading"
              className="font-display text-[clamp(1.75rem,3vw,2.5rem)] font-semibold leading-[1.12] tracking-[-0.025em] text-text-primary"
            >
              Send a VOD link, let the agent clip it
            </h2>
            <p className="mt-3 max-w-[60ch] text-sm leading-[1.55] text-text-secondary sm:text-base">
              Paste a Twitch or YouTube VOD URL in your MCP client or terminal. QuiK-Clip picks the
              fastest analysis path automatically and downloads only the winning slices.
            </p>
          </div>

          <div
            className="surface-raised grid w-full grid-cols-2 items-center gap-1 rounded-xl p-1 sm:w-fit"
            role="tablist"
            aria-label="VOD source workflow"
          >
            {WORKFLOW_PLATFORMS.map((platform, idx) => {
              const selected = platform.id === activePlatform.id;
              const twitchTab = platform.id === 'twitch';
              return (
                <button
                  key={platform.id}
                  ref={el => {
                    tabRefs.current[idx] = el;
                  }}
                  id={`workflow-tab-${platform.id}`}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  aria-controls={`workflow-panel-${platform.id}`}
                  tabIndex={selected ? 0 : -1}
                  onClick={() => setPlatformId(platform.id)}
                  onKeyDown={e => handleTabKeyDown(e, idx)}
                  className={`inline-flex min-h-[44px] w-full cursor-pointer touch-manipulation items-center justify-center gap-2 rounded-lg border px-3 py-2 text-sm font-medium transition-[color,background-color,border-color,transform] duration-150 sm:w-auto sm:px-3.5 ${
                    selected
                      ? twitchTab
                        ? 'border-stream-border bg-stream-soft text-text-primary'
                        : 'border-accent-border bg-accent-soft text-text-primary'
                      : 'border-transparent text-text-secondary hover:bg-bg-hover hover:text-text-primary'
                  }`}
                >
                  {twitchTab ? (
                    <Tv className="h-4 w-4 shrink-0 text-stream-text" strokeWidth={1.6} aria-hidden="true" />
                  ) : (
                    <Radio className="h-4 w-4 shrink-0 text-accent-text" strokeWidth={1.6} aria-hidden="true" />
                  )}
                  <span className="whitespace-nowrap">{platform.label}</span>
                  <span
                    className={`hidden rounded-md px-2 py-0.5 text-xs font-normal sm:inline-flex ${
                      twitchTab
                        ? 'bg-bg-base/60 text-stream-text'
                        : 'bg-bg-base/60 text-text-secondary'
                    }`}
                  >
                    {platform.badge}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Unified Dawn-style workflow stage with dynamic platform spotlight */}
        <SpotlightCard
          id={`workflow-panel-${activePlatform.id}`}
          role="tabpanel"
          aria-labelledby={`workflow-tab-${activePlatform.id}`}
          spotlightColor={isTwitch ? 'rgba(145, 70, 255, 0.16)' : 'rgba(255, 0, 51, 0.15)'}
          intensity={1}
          borderGlow={0.85}
          spotlightSize={360}
          className="mt-8 min-w-0 rounded-2xl"
        >
          <div className="divide-y divide-border-hairline">
            {/* Row 1: Platform summary & detection signal telemetry */}
            <div className="grid grid-cols-1 gap-8 p-5 sm:p-6 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,0.85fr)] lg:p-8">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2.5">
                  <span
                    className={`inline-flex items-center rounded-md border px-2.5 py-1 text-xs font-medium ${
                      isTwitch
                        ? 'border-stream-border bg-stream-soft text-stream-text'
                        : 'border-accent-border bg-accent-soft text-accent-text'
                    }`}
                  >
                    {activePlatform.label}
                  </span>
                  <span className="text-xs font-medium text-text-muted">
                    {activePlatform.badge}
                  </span>
                </div>

                <h3 className="font-display mt-3 text-xl font-semibold leading-[1.25] tracking-[-0.015em] text-text-primary sm:text-2xl">
                  {activePlatform.headline}
                </h3>

                <p className="mt-2.5 max-w-[65ch] text-sm leading-relaxed text-text-secondary">
                  {activePlatform.summary}
                </p>

                {activePlatform.tradeoffNote && (
                  <p className="mt-4 border-l-2 border-gold pl-3.5 text-xs leading-relaxed text-text-secondary">
                    {activePlatform.tradeoffNote}
                  </p>
                )}
              </div>

              {/* Detection signals — zero truncation, label + weight on line 1, bar below, note cleanly wrapped */}
              <div className="min-w-0 lg:border-l lg:border-border-hairline lg:pl-8">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <p className="text-xs font-medium text-text-primary">
                    Active detection signals
                  </p>
                  <span className="font-mono tabular text-xs text-text-muted">
                    {activePlatform.signals.length} weighted inputs
                  </span>
                </div>

                <ul className="mt-4 space-y-4">
                  {activePlatform.signals.map(signal => (
                    <li key={signal.label} className="min-w-0">
                      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                        <span className="text-xs font-medium leading-snug text-text-primary">
                          {signal.label}
                        </span>
                        <span className="font-mono tabular shrink-0 text-xs text-text-secondary">
                          {Math.round(signal.weight * 100)}%
                        </span>
                      </div>

                      <div
                        className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-bg-raised"
                        aria-hidden="true"
                      >
                        <div
                          className={`h-full w-full origin-left rounded-full transition-transform duration-200 ease-out ${
                            signal.emphasis === 'primary'
                              ? isTwitch
                                ? 'bg-stream'
                                : 'bg-accent'
                              : signal.emphasis === 'secondary'
                                ? 'bg-gold'
                                : 'bg-text-muted'
                          }`}
                          style={{ transform: `scaleX(${signal.weight})` }}
                        />
                      </div>

                      <p className="mt-1.5 text-xs leading-relaxed text-text-muted">
                        {formatSignalNote(signal.note)}
                      </p>
                    </li>
                  ))}
                </ul>
              </div>
            </div>

            {/* Row 2: Copyable Agent Prompt & CLI Equivalent with subtle GlareHover sheen */}
            <div className="grid grid-cols-1 divide-y divide-border-hairline lg:grid-cols-2 lg:divide-x lg:divide-y-0">
              <GlareHover
                width="100%"
                height="100%"
                background="transparent"
                borderColor="transparent"
                borderRadius="0px"
                glareColor={isTwitch ? '#B380FF' : '#FF4D6D'}
                glareOpacity={0.12}
                glareAngle={-38}
                glareSize={36}
                variant="sheen"
                rimGlint={false}
                className="min-w-0 border-0"
              >
                <div className="flex h-full min-w-0 flex-col justify-between gap-3 bg-bg-base/55 p-5 sm:p-6">
                  <div className="flex min-w-0 flex-wrap items-center justify-between gap-3">
                    <span className="text-xs font-medium text-text-secondary">
                      Example agent prompt
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        copySnippet(promptKey, 'Example agent prompt', activePlatform.agentPrompt)
                      }
                      className="inline-flex min-h-[44px] shrink-0 cursor-pointer touch-manipulation items-center gap-2 rounded-lg border border-border-hover bg-bg-raised px-3.5 text-xs font-medium text-text-primary transition-[color,background-color,border-color,transform] duration-150 hover:border-border-strong hover:bg-bg-elevated"
                    >
                      {copiedKey === promptKey ? (
                        <>
                          <Check className="h-4 w-4 shrink-0 text-verified-text" strokeWidth={1.75} aria-hidden="true" />
                          <span>Copied</span>
                        </>
                      ) : (
                        <>
                          <Copy className="h-4 w-4 shrink-0 text-text-secondary" strokeWidth={1.6} aria-hidden="true" />
                          <span>Copy prompt</span>
                        </>
                      )}
                    </button>
                  </div>

                  <p className="min-w-0 break-words rounded-lg bg-bg-surface/80 px-3.5 py-3 font-mono text-xs leading-relaxed text-text-primary [overflow-wrap:anywhere]">
                    {activePlatform.agentPrompt}
                  </p>
                </div>
              </GlareHover>

              <GlareHover
                width="100%"
                height="100%"
                background="transparent"
                borderColor="transparent"
                borderRadius="0px"
                glareColor={isTwitch ? '#B380FF' : '#FF4D6D'}
                glareOpacity={0.12}
                glareAngle={-38}
                glareSize={36}
                variant="sheen"
                rimGlint={false}
                className="min-w-0 border-0"
              >
                <div className="flex h-full min-w-0 flex-col justify-between gap-3 bg-bg-base/55 p-5 sm:p-6">
                  <div className="flex min-w-0 flex-wrap items-center justify-between gap-3">
                    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-text-secondary">
                      <Terminal className="h-4 w-4 shrink-0 text-text-muted" strokeWidth={1.6} aria-hidden="true" />
                      <span>CLI equivalent</span>
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        copySnippet(cliKey, 'CLI command', activePlatform.cliCommand)
                      }
                      className="inline-flex min-h-[44px] shrink-0 cursor-pointer touch-manipulation items-center gap-2 rounded-lg border border-border-hover bg-bg-raised px-3.5 text-xs font-medium text-text-primary transition-[color,background-color,border-color,transform] duration-150 hover:border-border-strong hover:bg-bg-elevated"
                    >
                      {copiedKey === cliKey ? (
                        <>
                          <Check className="h-4 w-4 shrink-0 text-verified-text" strokeWidth={1.75} aria-hidden="true" />
                          <span>Copied</span>
                        </>
                      ) : (
                        <>
                          <Copy className="h-4 w-4 shrink-0 text-text-secondary" strokeWidth={1.6} aria-hidden="true" />
                          <span>Copy CLI</span>
                        </>
                      )}
                    </button>
                  </div>

                  <pre
                    translate="no"
                    className="max-w-full min-w-0 overflow-x-auto rounded-lg bg-bg-surface/80 px-3.5 py-3 font-mono text-xs leading-relaxed text-text-primary"
                  >
                    <code>{activePlatform.cliCommand}</code>
                  </pre>
                </div>
              </GlareHover>
            </div>
          </div>
        </SpotlightCard>

        {/* 3-Step Invocation Breakdown — zero truncation on tool calls */}
        <ol className="mt-6 grid grid-cols-1 gap-4 md:grid-cols-3">
          {activePlatform.steps.map(item => (
            <li
              key={`${activePlatform.id}-${item.step}`}
              className="surface-card card-lift flex min-w-0 flex-col justify-between rounded-xl p-5"
            >
              <div className="min-w-0">
                <div className="flex items-center justify-between gap-2">
                  <span
                    className={`font-mono tabular text-xs font-medium ${
                      isTwitch ? 'text-stream-text' : 'text-accent-text'
                    }`}
                  >
                    Step {item.step}
                  </span>
                </div>

                <h4 className="font-display mt-2.5 text-base font-semibold leading-snug tracking-[-0.015em] text-text-primary">
                  {item.title}
                </h4>

                <code
                  translate="no"
                  className="mt-2 block min-w-0 break-words rounded-lg bg-bg-base px-2.5 py-2 font-mono text-xs leading-relaxed text-text-secondary [overflow-wrap:anywhere]"
                >
                  {item.toolCall}
                </code>

                <p className="mt-3 text-sm leading-relaxed text-text-secondary">{item.detail}</p>
              </div>

              <div className="mt-5 flex flex-wrap gap-1.5 border-t border-border-hairline pt-3.5">
                {item.artifacts.map(artifact => (
                  <code
                    key={artifact}
                    translate="no"
                    className="rounded-md bg-bg-raised px-2 py-0.5 font-mono text-xs text-text-muted"
                  >
                    {artifact}
                  </code>
                ))}
              </div>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
