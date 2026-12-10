import { lazy, Suspense, useEffect, useState } from 'react';
import { ArrowRight, Check, Copy, Scan, Terminal } from 'lucide-react';
import {
  GradientText,
  Magnet,
  ShinyText,
  StarBorder
} from '@/components/reactbits';
import {
  StudioPreviewFrame,
  type SafeZonePreset
} from '@/components/StudioPreviewFrame';
import {
  HERO_DEFAULT_MODE,
  PACKAGE_VERSION,
  REFRAME_MODES,
  type ReframeModeId
} from '@/data/quikClipData';

const LightRays = lazy(() => import('@/components/reactbits/LightRays'));

const UVX_CMD = 'uvx quik-clip-mcp';

const HERO_MODE_ORDER: ReframeModeId[] = ['track', 'split', 'blur', 'greenscreen'];

const SAFE_ZONE_ORDER: SafeZonePreset[] = ['universal', 'tiktok', 'shorts', 'reels'];

const SAFE_ZONE_LABELS: Record<SafeZonePreset, string> = {
  off: 'Off',
  universal: 'Universal',
  tiktok: 'TikTok',
  shorts: 'Shorts',
  reels: 'Reels'
};

const TELEMETRY_SPECS = [
  { value: `v${PACKAGE_VERSION}`, label: 'Latest release' },
  { value: '100% Local', label: 'GPU auto-encode' },
  { value: '0 Uploads', label: 'No cloud queue' },
  { value: 'MIT', label: 'Free open source' }
] as const;

interface HeroSectionProps {
  modeId?: ReframeModeId;
  onModeChange?: (modeId: ReframeModeId) => void;
}

export function HeroSection({ modeId, onModeChange }: HeroSectionProps) {
  const [internalModeId, setInternalModeId] = useState<ReframeModeId>(HERO_DEFAULT_MODE);
  const [safeZone, setSafeZone] = useState<SafeZonePreset>('off');
  const [copied, setCopied] = useState(false);
  const [raysMounted, setRaysMounted] = useState(false);

  useEffect(() => {
    const rafId = window.requestAnimationFrame(() => {
      setRaysMounted(true);
    });
    return () => window.cancelAnimationFrame(rafId);
  }, []);

  const activeModeId = modeId ?? internalModeId;
  const setHeroModeId = (next: ReframeModeId) => {
    setInternalModeId(next);
    onModeChange?.(next);
  };

  const orderedModes = HERO_MODE_ORDER.map(
    id => REFRAME_MODES.find(m => m.id === id) ?? REFRAME_MODES[0]
  );
  const activeMode =
    REFRAME_MODES.find(m => m.id === activeModeId) ??
    REFRAME_MODES.find(m => m.id === HERO_DEFAULT_MODE) ??
    REFRAME_MODES[0];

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

  const handleToggleSafeZone = () => {
    setSafeZone(prev => (prev === 'off' ? 'universal' : 'off'));
  };

  const handleCycleSafeZonePreset = () => {
    setSafeZone(prev => {
      if (prev === 'off') return 'universal';
      const idx = SAFE_ZONE_ORDER.indexOf(prev);
      return SAFE_ZONE_ORDER[(idx + 1) % SAFE_ZONE_ORDER.length];
    });
  };

  return (
    <section
      id="overview"
      className="hero-studio-backdrop relative isolate flex min-h-svh items-center overflow-x-clip border-b border-border-hairline pt-20 pb-12 sm:pt-24 sm:pb-14"
    >
      {/* Deferred broadcast stage LightRays anchored to upper-right monitor (preserves LCP + left copy contrast) */}
      {raysMounted && (
        <div
          className="pointer-events-none absolute inset-0 -z-10"
          style={{
            maskImage:
              'radial-gradient(ellipse 76% 84% at 82% 24%, rgba(0,0,0,0.92) 0%, rgba(0,0,0,0.42) 54%, transparent 100%)',
            WebkitMaskImage:
              'radial-gradient(ellipse 76% 84% at 82% 24%, rgba(0,0,0,0.92) 0%, rgba(0,0,0,0.42) 54%, transparent 100%)'
          }}
          aria-hidden="true"
        >
          <Suspense fallback={null}>
            <LightRays
              raysOrigin="top-right"
              raysColor="#FF2E54"
              raysSpeed={0.65}
              lightSpread={0.62}
              rayLength={2.4}
              rayDensity={1.15}
              raySharpness={0.35}
              glow={0.55}
              haze={0.18}
              intensity={0.78}
              opacity={0.46}
              followMouse={true}
              mouseInfluence={0.08}
              cursorShadow={false}
              clickPulse={false}
              intro={false}
            />
          </Suspense>
        </div>
      )}

      <div className="mx-auto grid w-full max-w-6xl items-center gap-10 px-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,316px)] lg:gap-14">
        <div className="flex min-w-0 flex-col items-start">
          <div className="inline-flex max-w-full flex-wrap items-center gap-2.5 rounded-lg border border-accent-border bg-bg-surface/90 px-3 py-1.5 text-xs shadow-[0_0_24px_-8px_var(--color-aura-crimson)]">
            <span className="font-mono font-medium tabular text-verified-text">
              v{PACKAGE_VERSION}
            </span>
            <span className="h-3 w-px bg-border-hover" aria-hidden="true" />
            <ShinyText
              color="#C7C3D4"
              shineColor="#F5F4F8"
              speed={3}
              delay={1.8}
              className="text-xs font-medium"
            >
              Local Studio UI, OBS Watcher &amp; 12-tool FastMCP
            </ShinyText>
          </div>

          <h1 className="font-display mt-5 min-w-0 max-w-2xl text-[clamp(2.35rem,4.6vw,3.9rem)] font-bold leading-[1.03] tracking-[-0.035em] text-text-primary">
            Turn raw streams into vertical{' '}
            <GradientText
              colors={['#FF4D6D', '#F59E0B', '#F5F4F8']}
              animationSpeed={7}
              className="align-baseline pb-[0.04em]"
            >
              Shorts, TikToks &amp; Reels
            </GradientText>{' '}
            — locally.
          </h1>

          <p className="mt-5 max-w-xl text-base leading-[1.58] text-text-secondary sm:text-lg">
            Scores chat and audio spikes, reframes facecams at 60 Hz, burns word-synced karaoke
            captions, and exports ready-to-post Publish Kits directly on your own GPU.
          </p>

          <div className="mt-7 flex flex-wrap items-center gap-3">
            <Magnet padding={44} magnetStrength={6} maxOffset={5}>
              <button
                type="button"
                onClick={handleCopyInstall}
                className="btn-primary inline-flex h-11 min-h-[44px] cursor-pointer items-center gap-2.5 rounded-lg px-4 font-mono text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
              >
                <Terminal className="h-4 w-4 shrink-0 text-text-primary" strokeWidth={1.75} aria-hidden="true" />
                <span>{copied ? `Copied ${UVX_CMD}` : UVX_CMD}</span>
                {copied ? (
                  <Check className="h-4 w-4 shrink-0 text-text-primary" strokeWidth={2} aria-hidden="true" />
                ) : (
                  <Copy className="h-4 w-4 shrink-0 text-text-primary/90" strokeWidth={1.75} aria-hidden="true" />
                )}
              </button>
            </Magnet>

            <a
              href="#mcp"
              className="btn-secondary inline-flex h-11 min-h-[44px] items-center gap-2 rounded-lg px-4 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
            >
              <span>Quickstart &amp; MCP</span>
              <ArrowRight className="h-4 w-4 shrink-0 text-text-secondary" strokeWidth={1.75} aria-hidden="true" />
            </a>

            <span className="sr-only" role="status" aria-live="polite">
              {copied ? 'Copied uvx quik-clip-mcp to clipboard' : ''}
            </span>
          </div>

          <dl className="mt-9 grid w-full max-w-xl grid-cols-2 gap-x-6 gap-y-4 border-t border-border-hairline pt-6 sm:grid-cols-4">
            {TELEMETRY_SPECS.map(spec => (
              <div key={spec.label} className="min-w-0">
                <dt className="text-xs text-text-muted">{spec.label}</dt>
                <dd className="mt-1 font-mono text-sm font-medium tabular text-text-primary">
                  {spec.value}
                </dd>
              </div>
            ))}
          </dl>
        </div>

        {/* Right column: 9:16 Studio Monitor framed in StarBorder */}
        <div className="mx-auto w-full max-w-[300px] sm:max-w-[316px]">
          <StarBorder
            as="div"
            color="#FF0033"
            trailColor="#F59E0B"
            radius={24}
            thickness={1.5}
            duration={5.5}
            glow={0.6}
            hover="brighten"
            backgroundColor="var(--color-bg-surface)"
            borderColor="var(--color-border-hover)"
            className="w-full p-2.5 shadow-[0_24px_64px_-20px_var(--color-shadow-deep)]"
          >
            <div className="mb-2 flex items-center justify-between px-1">
              <span className="font-mono text-xs font-medium text-text-secondary">
                9:16 Master Preview
              </span>
              <span className="font-mono text-xs tabular text-text-muted">
                {activeMode.framing.outputResolution}
              </span>
            </div>

            <StudioPreviewFrame mode={activeMode} safeZone={safeZone} />

            {/* Mode switcher tabs (>= 44px touch targets) */}
            <div
              className="mt-2.5 grid grid-cols-4 gap-1.5"
              role="tablist"
              aria-label="Preview clip layout mode"
            >
              {orderedModes.map(mode => {
                const active = mode.id === activeMode.id;
                const tabLabel = mode.id === 'greenscreen' ? 'pip' : mode.id;
                return (
                  <button
                    key={mode.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => setHeroModeId(mode.id)}
                    className={`flex min-h-[44px] cursor-pointer flex-col items-center justify-center rounded-lg border px-1.5 py-1 text-center transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary ${
                      active
                        ? 'border-accent-border bg-accent-soft text-text-primary'
                        : 'border-border-hairline bg-bg-raised text-text-secondary hover:border-border-hover hover:bg-bg-elevated hover:text-text-primary'
                    }`}
                  >
                    <span className="font-mono text-xs font-medium leading-tight">
                      {tabLabel}
                    </span>
                    {mode.isCliDefault && (
                      <span className="mt-0.5 text-[10px] font-medium leading-none text-verified-text">
                        CLI default
                      </span>
                    )}
                  </button>
                );
              })}
            </div>

            {/* Live Safe-Zone HUD Toggle & Platform Preset Cycler (>= 44px height) */}
            <div className="mt-2 flex items-center gap-1.5">
              <button
                type="button"
                onClick={handleToggleSafeZone}
                aria-pressed={safeZone !== 'off'}
                className={`inline-flex min-h-[44px] flex-1 cursor-pointer items-center justify-center gap-2 rounded-lg border px-3 text-xs font-medium transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary ${
                  safeZone !== 'off'
                    ? 'border-verified-border bg-verified-soft text-verified-text'
                    : 'border-border-hairline bg-bg-raised text-text-secondary hover:border-border-hover hover:bg-bg-elevated hover:text-text-primary'
                }`}
              >
                <Scan className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                <span>
                  Safe zone: {safeZone === 'off' ? 'Off' : SAFE_ZONE_LABELS[safeZone]}
                </span>
              </button>

              {safeZone !== 'off' && (
                <button
                  type="button"
                  onClick={handleCycleSafeZonePreset}
                  className="inline-flex min-h-[44px] shrink-0 cursor-pointer items-center justify-center rounded-lg border border-border-hover bg-bg-raised px-3 font-mono text-xs font-medium text-text-primary transition-colors duration-150 hover:border-border-strong hover:bg-bg-elevated focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
                >
                  Next platform
                </button>
              )}
            </div>
          </StarBorder>
        </div>
      </div>
    </section>
  );
}
