import { useState } from 'react';
import { Check, Copy } from 'lucide-react';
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
    <section id="mcp" className="bg-[#0B0B0D] py-20">
      <div className="mx-auto max-w-6xl px-6">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div>
            <p className="inline-flex items-center gap-2 text-sm font-medium text-[#A1A1AA]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#9146FF]" aria-hidden="true" />
              CLI and FastMCP server
            </p>
            <h2 className="mt-2 text-3xl font-semibold tracking-[-0.02em] text-[#F4F4F5]">
              Run from terminal or attach to any MCP agent
            </h2>
          </div>
          <p className="max-w-sm text-sm leading-relaxed text-[#A1A1AA]">
            Ships as one relocatable wheel with bundled fonts and catalog, supporting stdio,
            Streamable HTTP, and SSE transports.
          </p>
        </div>

        <div className="mt-10 overflow-hidden rounded-xl border border-white/[0.08] bg-[#111114]">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.08] px-4 py-3">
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
                    className={`cursor-pointer rounded-lg px-3 py-1.5 text-xs font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F4F4F5]/40 ${
                      selected
                        ? 'bg-[#17171C] text-[#F4F4F5] ring-1 ring-inset ring-white/[0.12]'
                        : 'text-[#A1A1AA] hover:bg-[#17171C]/60 hover:text-[#F4F4F5]'
                    }`}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>

            <div className="flex items-center gap-3">
              <span className="hidden font-mono text-xs text-[#71717A] sm:inline">
                {activeTab.hint}
              </span>
              <button
                type="button"
                onClick={() => copyCode(activeTab.id, activeTab.code)}
                className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-white/[0.1] bg-[#17171C] px-3 text-xs font-medium text-[#F4F4F5] transition-colors duration-150 hover:bg-[#1F1F26] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F4F4F5]/40"
              >
                {copiedId === activeTab.id ? (
                  <>
                    <Check className="h-4 w-4 text-[#F4F4F5]" strokeWidth={1.5} aria-hidden="true" />
                    <span>Copied</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-4 w-4 text-[#A1A1AA]" strokeWidth={1.5} aria-hidden="true" />
                    <span>Copy</span>
                  </>
                )}
              </button>
            </div>
          </div>

          <pre className="overflow-x-auto bg-[#0B0B0D]/60 p-5 font-mono text-[13px] leading-relaxed text-[#E4E4E7]">
            <code>{activeTab.code}</code>
          </pre>
        </div>

        <div className="mt-12">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="text-base font-medium text-[#F4F4F5]">Exposed MCP surface</h3>
            <p className="font-mono text-xs tabular-nums text-[#71717A]">
              11 tools · 4 resources · 3 prompts
            </p>
          </div>

          <div className="mt-4 overflow-hidden rounded-xl border border-white/[0.08] bg-[#111114]">
            <div className="grid grid-cols-[minmax(160px,220px)_72px_minmax(0,1fr)] border-b border-white/[0.08] bg-[#0B0B0D]/50 px-5 py-3 text-xs font-medium text-[#71717A]">
              <span>Tool</span>
              <span>Access</span>
              <span>Purpose</span>
            </div>
            <div className="divide-y divide-white/[0.06]">
              {MCP_TOOLS.map(tool => (
                <div
                  key={tool.name}
                  className="grid grid-cols-1 gap-1 px-5 py-3 text-sm transition-colors duration-150 hover:bg-[#17171C]/50 sm:grid-cols-[minmax(160px,220px)_72px_minmax(0,1fr)] sm:items-center sm:gap-4"
                >
                  <span className="font-mono text-xs text-[#F4F4F5]">{tool.name}</span>
                  <span
                    className={`font-mono text-xs ${
                      tool.access === 'Write' ? 'text-[#F4F4F5]' : 'text-[#71717A]'
                    }`}
                  >
                    {tool.access}
                  </span>
                  <span className="text-xs text-[#A1A1AA]">{tool.summary}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
