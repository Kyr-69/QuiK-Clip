import { useEffect, useRef, useState } from 'react';
import {
  AudioLines,
  Check,
  Copy,
  Crop,
  FolderSync,
  Layers,
  MonitorPlay,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Terminal
} from 'lucide-react';
import { ShinyText, SpotlightCard } from '@/components/reactbits';
import {
  MASTERING_UPGRADES,
  STUDIO_SURFACES,
  type StudioSurfaceSpec
} from '@/data/quikClipData';

const UPGRADE_SPOTLIGHTS = [
  'rgba(255, 0, 51, 0.13)',
  'rgba(245, 158, 11, 0.13)',
  'rgba(16, 185, 129, 0.13)',
  'rgba(145, 70, 255, 0.13)',
  'rgba(245, 158, 11, 0.13)',
  'rgba(255, 0, 51, 0.13)',
  'rgba(145, 70, 255, 0.14)'
] as const;

function formatUpgradeSpec(spec: string): string {
  return spec.replace(/\s*·\s*/g, ', ');
}

function StudioWorkbenchSchematic() {
  return (
    <div
      aria-label="Local Studio Web UI workbench layout overview"
      className="mt-5 rounded-xl bg-bg-base p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border-hairline pb-3">
        <span className="inline-flex items-center gap-1.5 font-mono text-xs text-text-secondary">
          <MonitorPlay className="h-3.5 w-3.5 shrink-0 text-accent-text" strokeWidth={1.6} aria-hidden="true" />
          <span translate="no">127.0.0.1:8765</span>
        </span>
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 rounded-md bg-gold-soft px-2 py-0.5 font-mono tabular text-xs font-medium text-gold">
            <Sparkles className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
            <span>Top-5 #1 96/100</span>
          </span>
          <span className="inline-flex items-center gap-1 rounded-md bg-bg-raised px-2 py-0.5 font-mono text-xs text-text-secondary">
            <ShieldCheck className="h-3 w-3 shrink-0 text-verified-text" strokeWidth={1.75} aria-hidden="true" />
            <span>Safe-Zone On</span>
          </span>
        </div>
      </div>

      {/* Dual-pane NLE canvas: 16:9 facecam selector + 9:16 safe-zone preview */}
      <div className="mt-3.5 grid grid-cols-1 gap-3 sm:grid-cols-[minmax(0,1.3fr)_minmax(0,0.7fr)]">
        {/* 16:9 Source frame with drag-to-select facecam handle */}
        <div className="flex min-w-0 flex-col justify-between rounded-lg bg-bg-surface p-3">
          <div className="flex items-center justify-between gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 font-medium text-text-primary">
              <Crop className="h-3.5 w-3.5 shrink-0 text-accent-text" strokeWidth={1.6} aria-hidden="true" />
              <span>16:9 Facecam crop</span>
            </span>
            <span translate="no" className="font-mono text-xs text-text-muted">
              --cam-box
            </span>
          </div>

          <div className="relative mt-2.5 aspect-video w-full overflow-hidden rounded-md bg-bg-base/90 p-2">
            {/* Subtle gameplay tracked center column */}
            <div className="mx-auto flex h-full w-[44%] flex-col items-center justify-start rounded border border-dashed border-border-hover bg-bg-raised/45 px-2 pt-2.5 text-center">
              <span className="font-mono text-xs text-text-muted">65% Tracked</span>
            </div>

            {/* Bottom-left draggable facecam selection box with corner handles */}
            <div className="absolute bottom-2 left-2 flex h-[44%] w-[36%] flex-col justify-between rounded border border-accent-border bg-accent-soft p-1.5">
              <span className="font-mono text-xs leading-none text-accent-text">Cam 35%</span>
              <div className="flex justify-between">
                <span className="h-1.5 w-1.5 rounded-xs bg-accent-text" aria-hidden="true" />
                <span className="h-1.5 w-1.5 rounded-xs bg-accent-text" aria-hidden="true" />
              </div>
            </div>
          </div>
        </div>

        {/* 9:16 Output preview with safe-zone bands */}
        <div className="flex min-w-0 flex-col justify-between rounded-lg bg-bg-surface p-3">
          <div className="flex items-center justify-between gap-2 text-xs">
            <span className="font-medium text-text-primary">9:16 Master</span>
            <span className="font-mono tabular text-xs text-gold">#1</span>
          </div>

          <div className="mt-2.5 flex flex-col gap-1.5 rounded-md bg-bg-base/90 p-2">
            <div className="rounded border border-accent-border/70 bg-accent-soft/60 px-2 py-2 text-center font-mono text-xs text-text-primary">
              Facecam 35%
            </div>
            <div className="rounded bg-gold-soft px-2 py-1 text-center font-mono text-xs font-medium text-gold">
              ASS Captions
            </div>
            <div className="rounded border border-dashed border-border-hover bg-bg-raised/50 px-2 py-3 text-center font-mono text-xs text-text-secondary">
              Gameplay 65%
            </div>
            <div className="rounded border border-dashed border-verified-border/70 bg-verified-soft/50 px-2 py-1 text-center font-mono text-xs text-verified-text">
              UI Safe Margin
            </div>
          </div>
        </div>
      </div>

      {/* Bottom studio action strip */}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-border-hairline pt-3 text-xs">
        <span className="inline-flex items-center gap-1.5 text-text-secondary">
          <SlidersHorizontal className="h-3.5 w-3.5 shrink-0 text-text-muted" strokeWidth={1.6} aria-hidden="true" />
          <span>Tweak &amp; Re-Render</span>
          <code translate="no" className="font-mono text-text-muted">
            /api/rerender
          </code>
        </span>
        <span className="inline-flex items-center gap-1.5 font-mono tabular text-verified-text">
          <AudioLines className="h-3.5 w-3.5 shrink-0" strokeWidth={1.6} aria-hidden="true" />
          <span>Audio QA -14.0 LUFS</span>
        </span>
      </div>
    </div>
  );
}

function ObsWatcherSchematic() {
  const queueStages = [
    {
      step: '01',
      label: 'OBS Hotkey Flushed',
      meta: 'Replay_21-42.mkv settled',
      tone: 'text-text-primary'
    },
    {
      step: '02',
      label: 'Local GPU Auto-Reframe',
      meta: 'Smart Split + -14 LUFS',
      tone: 'text-gold'
    },
    {
      step: '03',
      label: 'Publish Kit Exported',
      meta: '.mp4 .cover.jpg .post.txt .fcpxml .edl .kit.zip',
      tone: 'text-verified-text'
    }
  ] as const;

  return (
    <div
      aria-label="OBS Replay Buffer watcher pipeline overview"
      className="mt-5 rounded-xl bg-bg-base p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border-hairline pb-3">
        <span className="inline-flex items-center gap-1.5 font-mono text-xs text-text-secondary">
          <FolderSync className="h-3.5 w-3.5 shrink-0 text-stream-text" strokeWidth={1.6} aria-hidden="true" />
          <span translate="no">~/Videos/Replays</span>
        </span>
        <span className="rounded-md bg-stream-soft px-2 py-0.5 font-mono text-xs font-medium text-stream-text">
          Background watcher
        </span>
      </div>

      <ol className="mt-3.5 space-y-2.5">
        {queueStages.map(stage => (
          <li
            key={stage.step}
            className="flex min-w-0 items-start gap-3 rounded-lg bg-bg-surface px-3 py-2.5"
          >
            <span className="font-mono tabular shrink-0 pt-0.5 text-xs text-text-muted">
              {stage.step}
            </span>
            <div className="min-w-0 flex-1">
              <p className={`text-xs font-medium ${stage.tone}`}>{stage.label}</p>
              <p
                translate="no"
                className="mt-0.5 break-words font-mono text-xs leading-relaxed text-text-secondary"
              >
                {stage.meta}
              </p>
            </div>
          </li>
        ))}
      </ol>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-border-hairline pt-3 text-xs text-text-muted">
        <span className="inline-flex items-center gap-1.5 text-text-secondary">
          <Layers className="h-3.5 w-3.5 shrink-0 text-text-muted" strokeWidth={1.6} aria-hidden="true" />
          <span>Persistent watcher state</span>
        </span>
        <span className="font-mono text-text-secondary">NVENC / VAAPI / VideoToolbox</span>
      </div>
    </div>
  );
}

export function StudioAndObsSection() {
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [liveAnnouncement, setLiveAnnouncement] = useState('');
  const timeoutRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timeoutRef.current !== null) {
        window.clearTimeout(timeoutRef.current);
      }
    };
  }, []);

  const copyCommand = async (surface: StudioSurfaceSpec) => {
    try {
      await navigator.clipboard.writeText(surface.command);
    } catch {
      const textarea = document.createElement('textarea');
      textarea.value = surface.command;
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
    }
    setCopiedId(surface.id);
    setLiveAnnouncement(`${surface.title} command copied to clipboard.`);
    if (timeoutRef.current !== null) {
      window.clearTimeout(timeoutRef.current);
    }
    timeoutRef.current = window.setTimeout(() => {
      setCopiedId(current => (current === surface.id ? null : current));
      timeoutRef.current = null;
    }, 1800);
  };

  return (
    <section
      id="studio"
      aria-labelledby="studio-section-heading"
      className="border-b border-border-hairline bg-bg-base py-20 lg:py-28"
    >
      <div className="mx-auto max-w-6xl px-6">
        <span className="sr-only" aria-live="polite">
          {liveAnnouncement}
        </span>

        <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
          <div className="min-w-0 max-w-2xl">
            <span className="inline-flex items-center rounded-md border border-gold-border bg-gold-soft px-2.5 py-1">
              <ShinyText
                text="New in v3.3.0"
                color="#F59E0B"
                shineColor="#FFFBEB"
                speed={3.2}
                delay={1.6}
                className="font-mono text-xs font-medium"
              />
            </span>
            <h2
              id="studio-section-heading"
              className="font-display mt-3 text-[clamp(1.75rem,3vw,2.5rem)] font-semibold leading-[1.12] tracking-[-0.025em] text-text-primary"
            >
              Local Studio NLE, OBS Replay Watcher, and v3.3 mastering
            </h2>
          </div>
          <p className="max-w-sm text-sm leading-[1.55] text-text-secondary">
            Work visually in an offline browser studio or fire an OBS replay hotkey and get a
            broadcast-ready 9:16 Publish Kit seconds later.
          </p>
        </div>

        {/* Top 2-column Studio Surfaces */}
        <div className="mt-10 grid grid-cols-1 gap-6 lg:grid-cols-2">
          {STUDIO_SURFACES.map(surface => {
            const isStudioUi = surface.id === 'studio-ui';
            const isCopied = copiedId === surface.id;

            return (
              <article key={surface.id} className="min-w-0">
                <SpotlightCard
                  spotlightColor={
                    isStudioUi ? 'rgba(255, 0, 51, 0.14)' : 'rgba(145, 70, 255, 0.14)'
                  }
                  intensity={1}
                  borderGlow={0.85}
                  spotlightSize={320}
                  className="card-lift flex h-full min-w-0 flex-col justify-between rounded-2xl"
                >
                  <div className="min-w-0 p-5 sm:p-6">
                    {/* Clean top metadata row */}
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span
                        className={`inline-flex rounded-md border px-2.5 py-0.5 text-xs font-medium ${
                          isStudioUi
                            ? 'border-accent-border bg-accent-soft text-accent-text'
                            : 'border-stream-border bg-stream-soft text-stream-text'
                        }`}
                      >
                        {surface.badge}
                      </span>
                      <code translate="no" className="font-mono text-xs text-text-muted">
                        {surface.target}
                      </code>
                    </div>

                    <h3 className="font-display mt-3 text-xl font-semibold leading-snug tracking-[-0.015em] text-text-primary">
                      {surface.title}
                    </h3>

                    <p className="mt-2 text-sm font-medium leading-snug text-text-primary">
                      {surface.headline}
                    </p>
                    <p className="mt-2 text-sm leading-relaxed text-text-secondary">
                      {surface.summary}
                    </p>

                    {isStudioUi ? <StudioWorkbenchSchematic /> : <ObsWatcherSchematic />}

                    <dl className="mt-5 grid grid-cols-1 gap-3 border-t border-border-hairline pt-5 sm:grid-cols-2">
                      {surface.capabilities.map(cap => (
                        <div key={cap.label} className="min-w-0">
                          <dt className="text-xs font-semibold text-text-primary">{cap.label}</dt>
                          <dd className="mt-1 text-xs leading-relaxed text-text-secondary">
                            {cap.detail}
                          </dd>
                        </div>
                      ))}
                    </dl>
                  </div>

                  {/* Clean non-scrolling single-line command footer at 1440px, scrollable on 390px */}
                  <div className="flex min-w-0 flex-col gap-2.5 border-t border-border-hairline bg-bg-base/60 px-5 py-4 sm:px-6">
                    <div className="flex min-w-0 items-center justify-between gap-3">
                      <span className="inline-flex items-center gap-1.5 text-xs font-medium text-text-muted">
                        <Terminal className="h-3.5 w-3.5 shrink-0" strokeWidth={1.6} aria-hidden="true" />
                        <span>Launch command</span>
                      </span>
                      <button
                        type="button"
                        onClick={() => copyCommand(surface)}
                        className="inline-flex min-h-[44px] shrink-0 cursor-pointer touch-manipulation items-center justify-center gap-2 rounded-lg border border-border-hover bg-bg-raised px-3.5 text-xs font-medium text-text-primary transition-[color,background-color,border-color,transform] duration-150 hover:border-border-strong hover:bg-bg-elevated"
                      >
                        {isCopied ? (
                          <>
                            <Check className="h-4 w-4 shrink-0 text-verified-text" strokeWidth={1.75} aria-hidden="true" />
                            <span>Copied</span>
                          </>
                        ) : (
                          <>
                            <Copy className="h-4 w-4 shrink-0 text-text-secondary" strokeWidth={1.6} aria-hidden="true" />
                            <span>Copy command</span>
                          </>
                        )}
                      </button>
                    </div>
                    <pre
                      translate="no"
                      className="max-w-full min-w-0 overflow-x-auto rounded-lg bg-bg-surface/85 px-3 py-2.5 font-mono text-xs leading-relaxed text-text-primary"
                    >
                      <code>{surface.command}</code>
                    </pre>
                  </div>
                </SpotlightCard>
              </article>
            );
          })}
        </div>

        {/* 7-Item v3.3.0 Mastering & Output Upgrades Precision Grid */}
        <div className="mt-12">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 className="font-display text-lg font-semibold tracking-[-0.015em] text-text-primary sm:text-xl">
              v3.3.0 mastering and output upgrades
            </h3>
            <span className="font-mono tabular text-xs text-text-muted">
              {MASTERING_UPGRADES.length} single-pass upgrades
            </span>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {MASTERING_UPGRADES.map((upgrade, idx) => {
              const isCapstone = idx === MASTERING_UPGRADES.length - 1;

              return (
                <SpotlightCard
                  key={upgrade.id}
                  spotlightColor={UPGRADE_SPOTLIGHTS[idx % UPGRADE_SPOTLIGHTS.length]}
                  intensity={1}
                  borderGlow={0.8}
                  spotlightSize={250}
                  className={`card-lift flex min-w-0 flex-col justify-between rounded-xl p-5 ${
                    isCapstone
                      ? 'sm:col-span-2 lg:col-span-3 lg:flex-row lg:items-center lg:gap-8'
                      : ''
                  }`}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="rounded-md bg-bg-raised px-2 py-0.5 text-xs font-medium text-text-secondary">
                        {upgrade.badge}
                      </span>
                      <span className="font-mono text-xs text-gold">
                        {formatUpgradeSpec(upgrade.spec)}
                      </span>
                    </div>

                    <h4 className="font-display mt-3 text-base font-semibold leading-snug tracking-[-0.015em] text-text-primary">
                      {upgrade.label}
                    </h4>

                    <p className="mt-1.5 text-sm leading-relaxed text-text-secondary">
                      {upgrade.summary}
                    </p>
                  </div>

                  <div
                    className={`min-w-0 ${
                      isCapstone
                        ? 'mt-4 shrink-0 lg:mt-0 lg:border-l lg:border-border-hairline lg:pl-6'
                        : 'mt-4 border-t border-border-hairline pt-3'
                    }`}
                  >
                    <code
                      translate="no"
                      className="block max-w-full overflow-x-auto rounded-md bg-bg-base px-2.5 py-1.5 font-mono text-xs text-accent-text"
                    >
                      {upgrade.flagOrEnv}
                    </code>
                  </div>
                </SpotlightCard>
              );
            })}
          </div>
        </div>
      </div>
    </section>
  );
}
