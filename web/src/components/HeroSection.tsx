import { useState } from 'react';
import { ArrowRight, Check, Copy } from 'lucide-react';
import DotGrid from '@/components/DotGrid';
import RotatingText from '@/components/RotatingText';
import DecryptedText from '@/components/DecryptedText';
import { StudioPreviewFrame } from '@/components/StudioPreviewFrame';
import { PACKAGE_VERSION, REFRAME_MODES, type ReframeModeId } from '@/data/quikClipData';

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
      className="relative isolate overflow-hidden border-b border-white/[0.08] bg-[#0B0B0D] pt-24 pb-16 sm:pt-28 sm:pb-20"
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
        <div className="flex flex-col items-start">
          <div className="mb-6 flex items-center gap-3 font-mono text-xs tabular-nums text-[#71717A]">
            <span className="inline-flex items-center gap-2 text-[#A1A1AA]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#FF0033]" aria-hidden="true" />
              <DecryptedText
                text={`v${PACKAGE_VERSION}`}
                animateOn="inViewHover"
                sequential
                speed={40}
                scrambleColor="#FF0033"
              />
            </span>
            <span aria-hidden="true">/</span>
            <span>MIT open source</span>
            <span aria-hidden="true">/</span>
            <span>Runs locally on GPU or CPU</span>
          </div>

          <h1 className="max-w-xl text-4xl font-semibold leading-[1.12] tracking-[-0.025em] text-[#F4F4F5] sm:text-5xl">
            Turn 16:9 streams into{' '}
            <RotatingText
              texts={['Shorts', 'TikToks', 'Reels']}
              rotationInterval={2600}
              staggerDuration={0.02}
              staggerFrom="first"
              mainClassName="inline-flex items-center rounded-lg border border-white/[0.1] bg-[#17171C] px-2.5 py-0.5 text-[#F4F4F5] align-baseline overflow-hidden"
              splitLevelClassName="overflow-hidden"
            />{' '}
            on your own machine
          </h1>

          <p className="mt-5 max-w-lg text-base leading-relaxed text-[#A1A1AA]">
            QuiK-Clip scores audio peaks, scene cuts, and Twitch or YouTube chat spikes, reframes
            your webcam and gameplay to 1080x1920, burns word-synced captions, and exports a
            Publish Kit with cover frame and CMX 3600 EDL.
          </p>

          <div className="mt-8 flex flex-wrap items-center gap-3">
            <a
              href="#mcp"
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-[#F4F4F5] px-4 text-sm font-medium text-[#0B0B0D] transition-colors duration-150 hover:bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F4F4F5]/50"
            >
              <span>Install with uvx</span>
              <ArrowRight className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
            </a>

            <button
              type="button"
              onClick={handleCopyInstall}
              className="inline-flex h-10 cursor-pointer items-center gap-2.5 rounded-lg border border-white/[0.1] bg-[#111114]/90 px-3.5 font-mono text-xs text-[#F4F4F5] backdrop-blur-sm transition-colors duration-150 hover:bg-[#17171C] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F4F4F5]/40"
            >
              <span className="text-[#71717A]">$</span>
              <span>{UVX_CMD}</span>
              {copied ? (
                <Check className="h-4 w-4 text-[#F4F4F5]" strokeWidth={1.5} aria-hidden="true" />
              ) : (
                <Copy className="h-4 w-4 text-[#71717A]" strokeWidth={1.5} aria-hidden="true" />
              )}
            </button>
          </div>

          <div className="mt-10 flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-white/[0.08] pt-6 font-mono text-xs tabular-nums text-[#71717A]">
            <DecryptedText
              text="1080x1920 @ 30fps"
              animateOn="inViewHover"
              sequential
              speed={30}
              scrambleColor="#9146FF"
            />
            <DecryptedText
              text="-14 LUFS AAC"
              animateOn="inViewHover"
              sequential
              speed={30}
              scrambleColor="#FF0033"
            />
            <span>YOLOv11 + faster-whisper</span>
            <span>11-tool FastMCP server</span>
          </div>
        </div>

        <div className="mx-auto w-full max-w-[320px]">
          <div className="rounded-2xl border border-white/[0.08] bg-[#111114]/95 p-2 backdrop-blur-sm">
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
                    className={`cursor-pointer truncate rounded-lg px-1.5 py-2 text-center font-mono text-[11px] transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#F4F4F5]/40 ${
                      active
                        ? 'bg-[#17171C] font-medium text-[#F4F4F5] ring-1 ring-inset ring-white/[0.12]'
                        : 'text-[#71717A] hover:bg-[#17171C]/60 hover:text-[#A1A1AA]'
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
