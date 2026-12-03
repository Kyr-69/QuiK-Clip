import { useState } from 'react';
import { ArrowRight, Check, Copy } from 'lucide-react';
import DotGrid from '@/components/DotGrid';
import RotatingText from '@/components/RotatingText';
import DecryptedText from '@/components/DecryptedText';
import { StudioPreviewFrame } from '@/components/StudioPreviewFrame';
import { REFRAME_MODES, type ReframeModeId } from '@/data/quikClipData';

const UVX_CMD = 'uvx quik-clip-mcp';

export function HeroSection() {
  const [heroModeId, setHeroModeId] = useState<ReframeModeId>('greenscreen');
  const [copied, setCopied] = useState(false);

  const activeMode = REFRAME_MODES.find(m => m.id === heroModeId) ?? REFRAME_MODES[0];

  const handleCopyInstall = async () => {
    try {
      await navigator.clipboard.writeText(UVX_CMD);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = UVX_CMD;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  return (
    <section
      id="overview"
      className="relative isolate overflow-hidden border-b border-border-hairline bg-bg-base pt-24 pb-16 sm:pt-28 sm:pb-20"
    >
      {/* Interactive studio viewfinder DotGrid */}
      <div
        className="pointer-events-none absolute inset-0 -z-10"
        style={{
          maskImage:
            'radial-gradient(ellipse 85% 75% at 50% 42%, rgba(0,0,0,0.95) 0%, rgba(0,0,0,0.35) 65%, transparent 100%)',
          WebkitMaskImage:
            'radial-gradient(ellipse 85% 75% at 50% 42%, rgba(0,0,0,0.95) 0%, rgba(0,0,0,0.35) 65%, transparent 100%)'
        }}
        aria-hidden="true"
      >
        <DotGrid
          dotSize={3}
          gap={26}
          baseColor="#262630"
          activeColor="#FF0033"
          proximity={130}
          strength={0.55}
          shockRadius={180}
          shockStrength={3}
          glow={0.2}
          fade={0.35}
          opacity={0.85}
          intro={false}
          mouseInteraction={true}
          clickShock={true}
        />
      </div>

      <div className="mx-auto grid max-w-6xl items-center gap-12 px-6 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,320px)] lg:gap-16">
        <div className="flex min-w-0 flex-col items-start">
          <h1 className="min-w-0 max-w-xl break-words text-4xl font-semibold leading-[1.12] tracking-[-0.025em] text-text-primary sm:text-5xl">
            Turn 16:9 streams into{' '}
            <RotatingText
              texts={['Shorts', 'TikToks', 'Reels']}
              rotationInterval={2600}
              staggerDuration={0.02}
              staggerFrom="first"
              mainClassName="inline-flex items-center rounded-lg border border-border-strong bg-bg-raised px-2.5 py-0.5 text-text-primary align-baseline overflow-hidden"
              splitLevelClassName="overflow-hidden"
            />{' '}
            locally
          </h1>

          <p className="mt-5 max-w-lg text-base leading-relaxed text-text-secondary">
            Scores chat spikes, reframes facecams, burns captions, and exports Publish Kits.
          </p>

          <div className="mt-8 flex flex-wrap items-center gap-3">
            <a
              href="#mcp"
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-text-primary px-4 text-sm font-medium text-bg-base transition-colors duration-150 hover:bg-text-primary/90 active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40"
            >
              <span>Install with uvx</span>
              <ArrowRight className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
            </a>

            <button
              type="button"
              onClick={handleCopyInstall}
              className="inline-flex h-10 cursor-pointer items-center gap-2.5 rounded-lg border border-border-strong bg-bg-surface/90 px-3.5 font-mono text-xs text-text-primary backdrop-blur-sm transition-colors duration-150 hover:bg-bg-hover active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40"
            >
              <span className="text-text-muted">$</span>
              <span>{UVX_CMD}</span>
              {copied ? (
                <Check className="h-4 w-4 text-text-primary" strokeWidth={1.5} aria-hidden="true" />
              ) : (
                <Copy className="h-4 w-4 text-text-muted" strokeWidth={1.5} aria-hidden="true" />
              )}
            </button>
          </div>

          <div className="mt-10 flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-border-hairline pt-6 text-xs text-text-muted">
            <span className="font-mono tabular-nums text-text-secondary">
              <DecryptedText
                text="1080x1920 @ 30fps"
                animateOn="inViewHover"
                sequential
                speed={30}
                scrambleColor="var(--color-stream)"
              />
            </span>
            <span className="font-mono tabular-nums text-text-secondary">
              <DecryptedText
                text="-14 LUFS AAC"
                animateOn="inViewHover"
                sequential
                speed={30}
                scrambleColor="var(--color-accent)"
              />
            </span>
            <span>YOLOv11 + faster-whisper</span>
            <span>11-tool FastMCP server</span>
          </div>
        </div>

        <div className="mx-auto w-full max-w-[320px]">
          <div className="rounded-2xl border border-border-hairline bg-bg-surface/95 p-2 backdrop-blur-sm">
            <StudioPreviewFrame mode={activeMode} />
            <div
              className="mt-2 grid grid-cols-5 gap-1"
              role="tablist"
              aria-label="Preview clip layout mode"
            >
              {REFRAME_MODES.map(mode => {
                const active = mode.id === heroModeId;
                return (
                  <button
                    key={mode.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => setHeroModeId(mode.id)}
                    className={`cursor-pointer truncate rounded-lg border px-1.5 py-2 text-center text-[11px] transition-colors duration-150 active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40 ${
                      active
                        ? 'border-border-strong bg-bg-raised font-medium text-text-primary'
                        : 'border-transparent text-text-muted hover:bg-bg-hover hover:text-text-secondary'
                    }`}
                  >
                    {mode.id === 'greenscreen' ? 'pip' : mode.id}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
