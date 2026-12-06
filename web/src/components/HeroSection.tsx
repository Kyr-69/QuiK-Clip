import { useState } from 'react';
import { Check, Copy, Terminal } from 'lucide-react';
import SoftAurora from '@/components/SoftAurora';
import BorderGlow from '@/components/BorderGlow';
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
      className="relative isolate flex min-h-[min(100svh,796px)] items-center overflow-hidden border-b border-border-hairline bg-bg-base pt-20 pb-12 sm:pt-24 sm:pb-14"
    >
      {/* Always-on warm crimson + ember horizon bloom fallback (first paint, non-WebGL2, reduced motion) */}
      <div
        className="hero-horizon-bloom pointer-events-none absolute inset-0 -z-20"
        aria-hidden="true"
      />

      {/* Living twilight broadcast horizon bloom */}
      <div
        className="pointer-events-none absolute inset-0 -z-10"
        style={{
          maskImage:
            'radial-gradient(ellipse 92% 78% at 54% 38%, rgba(0,0,0,0.95) 0%, rgba(0,0,0,0.48) 58%, transparent 100%)',
          WebkitMaskImage:
            'radial-gradient(ellipse 92% 78% at 54% 38%, rgba(0,0,0,0.95) 0%, rgba(0,0,0,0.48) 58%, transparent 100%)'
        }}
        aria-hidden="true"
      >
        <SoftAurora
          speed={0.45}
          scale={1.35}
          brightness={0.92}
          color1="#D9264E"
          color2="#F59E0B"
          noiseFrequency={2.2}
          noiseAmplitude={0.85}
          bandHeight={0.42}
          bandSpread={1.15}
          octaveDecay={0.14}
          layerOffset={0.18}
          colorSpeed={0.35}
          spectrum={0.04}
          tilt={-0.12}
          enableMouseInteraction={true}
          mouseInfluence={0.18}
          clickPulse={false}
          intro={false}
          opacity={0.72}
        />
      </div>

      {/* Bottom fade into obsidian canvas */}
      <div
        className="pointer-events-none absolute inset-x-0 bottom-0 -z-10 h-40 bg-gradient-to-t from-bg-base via-bg-base/80 to-transparent"
        aria-hidden="true"
      />

      <div className="mx-auto grid w-full max-w-6xl items-center gap-10 px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,308px)] lg:gap-14">
        <div className="flex min-w-0 flex-col items-start">
          <h1 className="font-display min-w-0 max-w-2xl break-words text-[clamp(2.4rem,4.9vw,4.15rem)] font-semibold leading-[1.03] tracking-[-0.035em] text-text-primary">
            Turn 16:9 streams into{' '}
            <RotatingText
              texts={['Shorts', 'TikToks', 'Reels']}
              rotationInterval={2600}
              staggerDuration={0.02}
              staggerFrom="first"
              mainClassName="inline-flex items-center rounded-xl border border-border-strong bg-bg-glass-strong px-3 py-0.5 text-text-primary align-baseline backdrop-blur-md overflow-hidden"
              splitLevelClassName="overflow-hidden"
            />{' '}
            locally
          </h1>

          <p className="mt-5 max-w-lg text-base leading-relaxed text-text-secondary sm:text-lg">
            Scores chat spikes, reframes facecams at 60 Hz, burns karaoke captions, and exports
            ready-to-post Publish Kits.
          </p>

          <div className="mt-7 flex flex-wrap items-center gap-3">
            <a
              href="#mcp"
              className="inline-flex h-11 items-center gap-2 rounded-xl bg-accent-btn px-5 text-sm font-medium text-text-primary transition-colors duration-150 hover:bg-accent-warm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
            >
              <span>Install with uvx</span>
            </a>

            <button
              type="button"
              onClick={handleCopyInstall}
              aria-label={copied ? 'Copied uvx command' : 'Copy uvx quik-clip-mcp command'}
              className="surface-glass inline-flex h-11 cursor-pointer items-center gap-2.5 rounded-xl px-4 font-mono text-xs text-text-primary transition-colors duration-150 hover:bg-bg-glass-strong focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
            >
              <Terminal className="h-4 w-4 text-text-muted" strokeWidth={1.5} aria-hidden="true" />
              <span>{UVX_CMD}</span>
              {copied ? (
                <Check className="h-4 w-4 text-text-primary" strokeWidth={1.5} aria-hidden="true" />
              ) : (
                <Copy className="h-4 w-4 text-text-muted" strokeWidth={1.5} aria-hidden="true" />
              )}
            </button>
          </div>

          <div className="mt-8 flex flex-wrap items-center gap-x-6 gap-y-2 border-t border-border-hairline pt-5 text-xs text-text-muted">
            <span className="font-mono tabular-nums text-text-secondary">
              <DecryptedText
                text="1080x1920 @ 30fps"
                animateOn="inViewHover"
                sequential
                speed={30}
                scrambleColor="var(--color-accent-ember)"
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
            <span>YOLOv11 and faster-whisper</span>
            <span>12-tool FastMCP server</span>
          </div>
        </div>

        <div className="mx-auto w-full max-w-[308px]">
          <BorderGlow
            borderRadius={18}
            glowRadius={28}
            glowIntensity={0.68}
            fillOpacity={0.22}
            animated={true}
            className="w-full"
          >
            <div className="p-2">
              <StudioPreviewFrame mode={activeMode} />
              <div
                className="mt-2 grid grid-cols-4 gap-1"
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
                      className={`cursor-pointer truncate rounded-lg border px-1.5 py-2 text-center text-xs transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary ${
                        active
                          ? 'border-accent-border bg-accent-soft font-medium text-text-primary'
                          : 'border-transparent text-text-muted hover:bg-bg-hover hover:text-text-secondary'
                      }`}
                    >
                      {mode.id === 'greenscreen' ? 'pip' : mode.id}
                    </button>
                  );
                })}
              </div>
            </div>
          </BorderGlow>
        </div>
      </div>
    </section>
  );
}
