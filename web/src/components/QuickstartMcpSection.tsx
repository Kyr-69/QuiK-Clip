import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { Check, Copy } from 'lucide-react';
import { Magnet, SpotlightCard } from '@/components/reactbits';
import { MCP_TOOLS, QUICKSTART_TABS } from '@/data/quikClipData';

export function QuickstartMcpSection() {
  const [activeTabId, setActiveTabId] = useState<string>(QUICKSTART_TABS[0].id);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [liveAnnouncement, setLiveAnnouncement] = useState('');
  const timeoutRef = useRef<number | null>(null);
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const activeTab = QUICKSTART_TABS.find(t => t.id === activeTabId) ?? QUICKSTART_TABS[0];

  useEffect(() => {
    return () => {
      if (timeoutRef.current !== null) {
        window.clearTimeout(timeoutRef.current);
      }
    };
  }, []);

  const copyCode = async (id: string, label: string, text: string) => {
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
    setCopiedId(id);
    setLiveAnnouncement(`${label} snippet copied to clipboard.`);
    if (timeoutRef.current !== null) {
      window.clearTimeout(timeoutRef.current);
    }
    timeoutRef.current = window.setTimeout(() => {
      setCopiedId(current => (current === id ? null : current));
      timeoutRef.current = null;
    }, 1800);
  };

  const handleTabKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const total = QUICKSTART_TABS.length;
    let nextIndex: number | null = null;

    if (event.key === 'ArrowRight') nextIndex = (index + 1) % total;
    else if (event.key === 'ArrowLeft') nextIndex = (index - 1 + total) % total;
    else if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = total - 1;

    if (nextIndex !== null) {
      event.preventDefault();
      const target = QUICKSTART_TABS[nextIndex];
      setActiveTabId(target.id);
      tabRefs.current[nextIndex]?.focus();
    }
  };

  return (
    <section
      id="mcp"
      aria-labelledby="mcp-section-heading"
      className="bg-bg-base py-20 lg:py-28"
    >
      <div className="mx-auto max-w-6xl px-6">
        <span className="sr-only" aria-live="polite">
          {liveAnnouncement}
        </span>

        <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
          <div className="min-w-0 max-w-2xl">
            <h2
              id="mcp-section-heading"
              className="font-display text-[clamp(1.75rem,3vw,2.5rem)] font-semibold leading-[1.12] tracking-[-0.025em] text-text-primary"
            >
              Run from terminal or attach to any MCP agent
            </h2>
          </div>
          <p className="max-w-sm text-sm leading-[1.55] text-text-secondary">
            Ships as one relocatable wheel with bundled fonts and catalog, supporting stdio,
            Streamable HTTP, and SSE transports.
          </p>
        </div>

        {/* Quickstart Command Console with SpotlightCard & Magnetic Copy CTA */}
        <SpotlightCard
          spotlightColor="rgba(255, 0, 51, 0.12)"
          intensity={1}
          borderGlow={0.8}
          spotlightSize={340}
          className="mt-10 min-w-0 rounded-2xl"
        >
          <div className="flex flex-col gap-3 border-b border-border-hairline p-3 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between sm:px-4">
            <div
              className="flex flex-wrap items-center gap-1.5"
              role="tablist"
              aria-label="Quickstart commands"
            >
              {QUICKSTART_TABS.map((tab, idx) => {
                const selected = tab.id === activeTab.id;
                return (
                  <button
                    key={tab.id}
                    ref={el => {
                      tabRefs.current[idx] = el;
                    }}
                    id={`quickstart-tab-${tab.id}`}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    aria-controls={`quickstart-panel-${tab.id}`}
                    tabIndex={selected ? 0 : -1}
                    onClick={() => setActiveTabId(tab.id)}
                    onKeyDown={e => handleTabKeyDown(e, idx)}
                    className={`inline-flex min-h-[44px] cursor-pointer touch-manipulation items-center rounded-lg border px-3 text-xs font-medium whitespace-nowrap transition-[color,background-color,border-color,transform] duration-150 ${
                      selected
                        ? 'border-border-strong bg-bg-raised text-text-primary'
                        : 'border-transparent text-text-secondary hover:bg-bg-hover hover:text-text-primary'
                    }`}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>

            <div className="flex min-w-0 items-center justify-between gap-3 sm:justify-end">
              <span className="min-w-0 text-xs text-text-muted">{activeTab.hint}</span>
              <Magnet
                padding={36}
                magnetStrength={6}
                maxOffset={4}
                wrapperClassName="shrink-0"
              >
                <button
                  type="button"
                  onClick={() => copyCode(activeTab.id, activeTab.label, activeTab.code)}
                  className="inline-flex min-h-[44px] shrink-0 cursor-pointer touch-manipulation items-center gap-2 rounded-lg border border-border-hover bg-bg-raised px-3.5 text-xs font-medium text-text-primary transition-[color,background-color,border-color,transform] duration-150 hover:border-border-strong hover:bg-bg-elevated"
                >
                  {copiedId === activeTab.id ? (
                    <>
                      <Check className="h-4 w-4 shrink-0 text-verified-text" strokeWidth={1.75} aria-hidden="true" />
                      <span>Copied</span>
                    </>
                  ) : (
                    <>
                      <Copy className="h-4 w-4 shrink-0 text-text-secondary" strokeWidth={1.6} aria-hidden="true" />
                      <span>Copy</span>
                    </>
                  )}
                </button>
              </Magnet>
            </div>
          </div>

          <div
            id={`quickstart-panel-${activeTab.id}`}
            role="tabpanel"
            aria-labelledby={`quickstart-tab-${activeTab.id}`}
            className="min-w-0 bg-bg-base/75"
          >
            <pre
              translate="no"
              className="max-w-full min-w-0 overflow-x-auto p-5 font-mono text-[13px] leading-relaxed text-text-primary"
            >
              <code>{activeTab.code}</code>
            </pre>
          </div>
        </SpotlightCard>

        {/* Exposed 12-tool FastMCP Reference */}
        <div className="mt-12">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="font-display text-lg font-semibold tracking-[-0.015em] text-text-primary sm:text-xl">
              Exposed FastMCP surface
            </h3>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono tabular text-xs text-text-muted">
              <span>{MCP_TOOLS.length} tools</span>
              <span>4 resources</span>
              <span>3 prompts</span>
            </div>
          </div>

          {/* Desktop semantic table */}
          <div className="surface-card mt-4 hidden overflow-hidden rounded-2xl md:block">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-border-hairline bg-bg-base/55 text-xs font-medium text-text-muted">
                  <th scope="col" className="w-[220px] px-5 py-3.5 font-medium">
                    Tool
                  </th>
                  <th scope="col" className="w-[100px] px-4 py-3.5 font-medium">
                    Access
                  </th>
                  <th scope="col" className="px-5 py-3.5 font-medium">
                    Purpose
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-hairline">
                {MCP_TOOLS.map(tool => {
                  const isWrite = tool.access === 'Write';
                  return (
                    <tr
                      key={tool.name}
                      className="transition-colors duration-150 hover:bg-bg-hover/70"
                    >
                      <td className="px-5 py-3.5 align-middle">
                        <code
                          translate="no"
                          className="font-mono text-xs font-medium text-text-primary"
                        >
                          {tool.name}
                        </code>
                      </td>
                      <td className="px-4 py-3.5 align-middle">
                        <span
                          className={`inline-flex rounded-md border px-2 py-0.5 font-mono text-xs font-medium ${
                            isWrite
                              ? 'border-accent-border bg-accent-soft text-accent-text'
                              : 'border-border-hairline bg-bg-raised text-text-secondary'
                          }`}
                        >
                          {tool.access}
                        </span>
                      </td>
                      <td className="px-5 py-3.5 align-middle text-xs leading-relaxed text-text-secondary">
                        {tool.summary}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Mobile stacked cards — zero horizontal overflow at 390px */}
          <ul
            aria-label="FastMCP tool reference"
            className="surface-card mt-4 divide-y divide-border-hairline overflow-hidden rounded-2xl md:hidden"
          >
            {MCP_TOOLS.map(tool => {
              const isWrite = tool.access === 'Write';
              return (
                <li
                  key={tool.name}
                  className="min-w-0 px-4 py-3.5 transition-colors duration-150 hover:bg-bg-hover/65"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <code
                      translate="no"
                      className="break-all font-mono text-xs font-medium text-text-primary"
                    >
                      {tool.name}
                    </code>
                    <span
                      className={`inline-flex shrink-0 rounded-md border px-2 py-0.5 font-mono text-xs font-medium ${
                        isWrite
                          ? 'border-accent-border bg-accent-soft text-accent-text'
                          : 'border-border-hairline bg-bg-raised text-text-secondary'
                      }`}
                    >
                      {tool.access}
                    </span>
                  </div>
                  <p className="mt-1.5 text-xs leading-relaxed text-text-secondary">
                    {tool.summary}
                  </p>
                </li>
              );
            })}
          </ul>
        </div>
      </div>
    </section>
  );
}
