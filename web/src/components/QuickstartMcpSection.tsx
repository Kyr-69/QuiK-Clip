import { useState } from 'react';
import { Check, Copy, Terminal, Wrench } from 'lucide-react';
import BlurText from '@/components/BlurText';
import ElectricBorder from '@/components/ElectricBorder';
import GlareHover from '@/components/GlareHover';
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
    <section id="mcp" className="bg-[#0B0B0D] py-20 sm:py-24">
      <div className="mx-auto max-w-6xl px-5 sm:px-8">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div>
            <span className="inline-flex items-center gap-2 font-mono text-xs uppercase tracking-[0.16em] text-[#9146FF]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#9146FF]" />
              For Developers &amp; AI Agents
            </span>
            <BlurText
              text="Want to automate it? Run from terminal or plug in an AI agent."
              animateBy="words"
              effect="blur"
              trigger="view"
              delay={35}
              className="mt-2 font-display text-3xl font-bold tracking-tight text-[#F4F4F5] sm:text-4xl"
            />
          </div>
          <p className="max-w-sm text-sm leading-relaxed text-[#A1A1AA]">
            Everything above runs with a single command—or connect QuiK-Clip to Hermes Agent over MCP to clip streams hands-free.
          </p>
        </div>

        {/* ElectricBorder (#9146FF) Tabbed Quickstart Card */}
        <div className="mt-10">
          <ElectricBorder
            color="#9146FF"
            glowColor="#9146FF"
            borderRadius={20}
            thickness={1.3}
            speed={0.8}
            chaos={0.25}
            intensity={0.95}
            glow={0.9}
            arcs={0.6}
            intro={false}
            theme="dark"
            className="w-full"
          >
            <div className="overflow-hidden rounded-[20px] border border-[#9146FF]/35 bg-[#121216]">
              {/* Tabs Header */}
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#1E1E24] bg-[#0E0E12] px-4 py-3 sm:px-6">
                <div className="flex flex-wrap items-center gap-1.5" role="tablist" aria-label="Quickstart code modes">
                  {QUICKSTART_TABS.map(tab => {
                    const selected = tab.id === activeTab.id;
                    return (
                      <button
                        key={tab.id}
                        type="button"
                        role="tab"
                        aria-selected={selected}
                        onClick={() => setActiveTabId(tab.id)}
                        className={`inline-flex cursor-pointer items-center gap-2 rounded-xl border px-3 py-1.5 font-mono text-xs transition-colors ${
                          selected
                            ? 'border-[#9146FF] bg-[#9146FF]/20 font-semibold text-white'
                            : 'border-transparent bg-transparent text-[#A1A1AA] hover:border-[#1E1E24] hover:bg-[#121216] hover:text-[#F4F4F5]'
                        }`}
                      >
                        <span>{tab.label}</span>
                        <span
                          className={`rounded px-1.5 py-0.5 text-[9px] ${
                            selected
                              ? 'bg-[#FF0033] text-white'
                              : 'bg-[#1E1E24] text-[#A1A1AA]'
                          }`}
                        >
                          {tab.badge}
                        </span>
                      </button>
                    );
                  })}
                </div>

                <button
                  type="button"
                  onClick={() => copyCode(activeTab.id, activeTab.code)}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[#1E1E24] bg-[#121216] px-3 py-1.5 font-mono text-xs text-[#F4F4F5] transition-colors hover:border-[#9146FF]"
                  aria-label="Copy code snippet to clipboard"
                >
                  {copiedId === activeTab.id ? (
                    <>
                      <Check className="h-3.5 w-3.5 text-[#FF0033]" />
                      <span>Copied</span>
                    </>
                  ) : (
                    <>
                      <Copy className="h-3.5 w-3.5 text-[#9146FF]" />
                      <span>Copy</span>
                    </>
                  )}
                </button>
              </div>

              {/* Active Tab Description & Code Block */}
              <div className="p-5 sm:p-6">
                <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                  <p className="text-sm text-[#A1A1AA]">{activeTab.description}</p>
                  <span className="inline-flex items-center gap-1.5 font-mono text-[11px] text-[#A1A1AA]">
                    <Terminal className="h-3.5 w-3.5 text-[#9146FF]" />
                    {activeTab.filename}
                  </span>
                </div>

                <pre className="overflow-x-auto rounded-xl border border-[#1E1E24] bg-[#0B0B0D] p-4 font-mono text-xs leading-relaxed text-[#F4F4F5] sm:p-5 sm:text-[13px]">
                  <code>{activeTab.code}</code>
                </pre>
              </div>
            </div>
          </ElectricBorder>
        </div>

        {/* 7 MCP Tools Reference Grid with GlareHover */}
        <div className="mt-14">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <Wrench className="h-4 w-4 text-[#9146FF]" />
              <h3 className="font-display text-xl font-bold text-[#F4F4F5]">
                Hermes MCP Server — 7 Ready-Made Agent Tools
              </h3>
            </div>
            <span className="font-mono text-xs text-[#A1A1AA]">
              Structured JSON returns · Safe <code className="text-[#FF4D6D]">&#123;&quot;error&quot;&#125;</code> contract
            </span>
          </div>

          <div className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {MCP_TOOLS.map(tool => (
              <GlareHover
                key={tool.name}
                width="100%"
                height="100%"
                background="#121216"
                borderRadius="16px"
                borderColor="#1E1E24"
                glareColor={tool.access === 'WRITE' ? '#FF0033' : '#9146FF'}
                glareOpacity={0.28}
                glareAngle={-35}
                glareSize={42}
                mode="hover"
                className="w-full text-left"
              >
                <div className="flex h-full w-full flex-col justify-between p-5">
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <code className="font-mono text-sm font-semibold text-[#F4F4F5]">
                        {tool.name}
                      </code>
                      <span
                        className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold ${
                          tool.access === 'WRITE'
                            ? 'border border-[#FF0033]/40 bg-[#FF0033]/15 text-[#FF6B81]'
                            : 'border border-[#9146FF]/40 bg-[#9146FF]/15 text-[#C4A1FF]'
                        }`}
                      >
                        {tool.access}
                      </span>
                    </div>

                    <div className="mt-2 truncate font-mono text-[11px] text-[#A1A1AA]">
                      {tool.signature}
                    </div>

                    <p className="mt-3 text-xs leading-relaxed text-[#A1A1AA]">
                      {tool.description}
                    </p>
                  </div>

                  <div className="mt-4 border-t border-[#1E1E24] pt-3 font-mono text-[10px] text-[#D4D4D8]">
                    → {tool.returns}
                  </div>
                </div>
              </GlareHover>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
