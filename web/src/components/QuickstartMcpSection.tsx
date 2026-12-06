import { useState } from 'react';
import { Check, Copy } from 'lucide-react';
import BlurText from '@/components/BlurText';
import { MCP_TOOLS, QUICKSTART_TABS } from '@/data/quikClipData';

export function QuickstartMcpSection() {
  const [activeTabId, setActiveTabId] = useState<string>(QUICKSTART_TABS[0].id);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const activeTab = QUICKSTART_TABS.find(t => t.id === activeTabId) ?? QUICKSTART_TABS[0];

  const copyCode = async (id: string, text: string) => {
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
    window.setTimeout(() => {
      setCopiedId(current => (current === id ? null : current));
    }, 1800);
  };

  return (
    <section
      id="mcp"
      aria-labelledby="mcp-section-heading"
      className="bg-bg-base py-20"
    >
      <div className="mx-auto max-w-6xl px-6">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div className="min-w-0 max-w-2xl">
            <BlurText
              as="h2"
              id="mcp-section-heading"
              text="Run from terminal or attach to any MCP agent"
              animateBy="words"
              direction="bottom"
              delay={45}
              stepDuration={0.28}
              blur={6}
              distance={18}
              className="font-display min-w-0 break-words text-[clamp(1.85rem,3.4vw,2.85rem)] font-semibold leading-[1.08] tracking-[-0.03em] text-text-primary"
            />
          </div>
          <p className="max-w-sm text-sm leading-relaxed text-text-secondary">
            Ships as one relocatable wheel with bundled fonts and catalog, supporting stdio,
            Streamable HTTP, and SSE transports.
          </p>
        </div>

        <div className="surface-glass-solid mt-10 overflow-hidden rounded-2xl">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border-hairline px-4 py-3">
            <div className="flex flex-wrap items-center gap-1" role="tablist" aria-label="Quickstart commands">
              {QUICKSTART_TABS.map(tab => {
                const selected = tab.id === activeTab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    onClick={() => setActiveTabId(tab.id)}
                    className={`cursor-pointer rounded-lg px-3 py-1.5 text-xs font-medium transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary ${
                      selected
                        ? 'bg-bg-raised text-text-primary ring-1 ring-inset ring-border-strong'
                        : 'text-text-secondary hover:bg-bg-hover hover:text-text-primary'
                    }`}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>

            <div className="flex items-center gap-3">
              <span className="hidden text-xs text-text-muted sm:inline">
                {activeTab.hint}
              </span>
              <button
                type="button"
                onClick={() => copyCode(activeTab.id, activeTab.code)}
                className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-border-strong bg-bg-raised px-3 text-xs font-medium text-text-primary transition-colors duration-150 hover:bg-bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
              >
                {copiedId === activeTab.id ? (
                  <>
                    <Check className="h-4 w-4 text-text-primary" strokeWidth={1.5} aria-hidden="true" />
                    <span>Copied</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-4 w-4 text-text-secondary" strokeWidth={1.5} aria-hidden="true" />
                    <span>Copy</span>
                  </>
                )}
              </button>
            </div>
          </div>

          <pre className="overflow-x-auto bg-bg-base/70 p-5 font-mono text-[13px] leading-relaxed text-text-primary">
            <code>{activeTab.code}</code>
          </pre>
        </div>

        <div className="mt-12">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="font-display text-lg font-semibold tracking-[-0.015em] text-text-primary">
              Exposed MCP surface
            </h3>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-xs tabular-nums text-text-muted">
              <span>12 tools</span>
              <span>4 resources</span>
              <span>3 prompts</span>
            </div>
          </div>

          <div className="surface-glass-solid mt-4 overflow-hidden rounded-2xl">
            <div className="hidden grid-cols-[minmax(160px,220px)_88px_minmax(0,1fr)] border-b border-border-hairline bg-bg-base/55 px-5 py-3 text-xs font-medium text-text-muted sm:grid sm:gap-4">
              <span>Tool</span>
              <span>Access</span>
              <span>Purpose</span>
            </div>
            <div className="divide-y divide-border-hairline">
              {MCP_TOOLS.map(tool => {
                const isWrite = tool.access === 'Write';
                return (
                  <div
                    key={tool.name}
                    className="grid grid-cols-1 gap-1.5 px-5 py-3.5 text-sm transition-colors duration-150 hover:bg-bg-hover/70 sm:grid-cols-[minmax(160px,220px)_88px_minmax(0,1fr)] sm:items-center sm:gap-4"
                  >
                    <span className="font-mono text-xs text-text-primary">{tool.name}</span>
                    <span>
                      <span
                        className={`inline-flex rounded-md px-2 py-0.5 text-xs ${
                          isWrite
                            ? 'bg-accent-soft font-medium text-text-primary'
                            : 'text-text-muted'
                        }`}
                      >
                        {tool.access}
                      </span>
                    </span>
                    <span className="text-xs leading-relaxed text-text-secondary">
                      {tool.summary}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
