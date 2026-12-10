import { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Copy, ExternalLink, Scale, ShieldCheck } from 'lucide-react';
import { SpotlightCard } from '@/components/reactbits';
import { GITHUB_URL } from '@/data/quikClipData';

const MIT_LICENSE_TEXT = `MIT License

Copyright (c) 2026 kyrdevv

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.`;

const PRIVACY_ITEMS = [
  {
    title: '100% local processing',
    body: (
      <>
        Video decoding, Whisper transcription, YOLOv11 tracking, FFmpeg rendering, and SQLite job
        state run strictly on your device. No videos, audio, transcripts, or clips are ever
        uploaded to QuiK-Clip servers.
      </>
    )
  },
  {
    title: 'Zero telemetry and zero cookies',
    body: (
      <>
        Neither QuiK-Clip nor this website collects analytics, usage metrics, tracking pixels,
        cookies, or personal accounts.
      </>
    )
  },
  {
    title: 'User-initiated network requests only',
    body: (
      <>
        Outbound connections happen only when you pass a remote VOD URL to{' '}
        <code
          translate="no"
          className="rounded bg-bg-raised px-1.5 py-0.5 font-mono text-xs text-text-primary"
        >
          yt-dlp
        </code>
        , download Whisper/YOLO model weights on first run, or explicitly opt into a custom LLM
        endpoint via{' '}
        <code
          translate="no"
          className="rounded bg-bg-raised px-1.5 py-0.5 font-mono text-xs text-text-primary"
        >
          QUIK_CLIP_LLM_BASE_URL
        </code>{' '}
        (such as local Ollama or your chosen provider).
      </>
    )
  },
  {
    title: 'Self-hosted remote MCP',
    body: (
      <>
        If you self-host{' '}
        <code
          translate="no"
          className="rounded bg-bg-raised px-1.5 py-0.5 font-mono text-xs text-text-primary"
        >
          quik-clip-mcp
        </code>{' '}
        over HTTP/SSE, Bearer keys and rendered media remain solely on your own infrastructure.
      </>
    )
  }
];

const LICENSE_PERMISSIONS = [
  'Commercial and creator use permitted',
  'Modify, fork, and self-host freely',
  'Zero watermarks, paywalls, or usage caps',
  'Include copyright and MIT notice on redistribution'
] as const;

export function PrivacyAndLicenseSection() {
  const [copied, setCopied] = useState(false);
  const [liveAnnouncement, setLiveAnnouncement] = useState('');
  const timeoutRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timeoutRef.current !== null) {
        window.clearTimeout(timeoutRef.current);
      }
    };
  }, []);

  const copyLicense = async () => {
    try {
      await navigator.clipboard.writeText(MIT_LICENSE_TEXT);
    } catch {
      const textarea = document.createElement('textarea');
      textarea.value = MIT_LICENSE_TEXT;
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
    }
    setCopied(true);
    setLiveAnnouncement('MIT license copied to clipboard.');
    if (timeoutRef.current !== null) {
      window.clearTimeout(timeoutRef.current);
    }
    timeoutRef.current = window.setTimeout(() => {
      setCopied(false);
      timeoutRef.current = null;
    }, 1800);
  };

  return (
    <section
      id="privacy"
      aria-labelledby="privacy-section-heading"
      className="border-t border-border-hairline bg-bg-base py-20 lg:py-28"
    >
      <div className="mx-auto max-w-6xl px-6">
        <span className="sr-only" aria-live="polite">
          {liveAnnouncement}
        </span>

        <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-end">
          <div className="min-w-0 max-w-2xl">
            <h2
              id="privacy-section-heading"
              className="font-display text-[clamp(1.75rem,3vw,2.5rem)] font-semibold leading-[1.12] tracking-[-0.025em] text-text-primary"
            >
              100% local privacy, MIT open source
            </h2>
          </div>
          <p className="max-w-sm text-sm leading-[1.55] text-text-secondary">
            Everything stays on your own hardware with zero tracking on this site, backed by a
            permissive MIT license for personal and commercial use.
          </p>
        </div>

        <div className="mt-10 grid grid-cols-1 gap-6 lg:grid-cols-2">
          {/* Privacy Policy Card — emerald spotlight */}
          <article
            id="privacy-policy"
            aria-labelledby="privacy-policy-heading"
            className="min-w-0 scroll-mt-20"
          >
            <SpotlightCard
              spotlightColor="rgba(16, 185, 129, 0.15)"
              intensity={1}
              borderGlow={0.85}
              spotlightSize={320}
              className="card-lift flex h-full min-w-0 flex-col justify-between rounded-2xl p-5 sm:p-6"
            >
              <div className="min-w-0">
                <div className="flex items-center gap-3">
                  <span
                    className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-verified-border bg-verified-soft text-verified"
                    aria-hidden="true"
                  >
                    <ShieldCheck className="h-5 w-5" strokeWidth={1.6} />
                  </span>
                  <div className="min-w-0">
                    <h3
                      id="privacy-policy-heading"
                      className="font-display text-base font-semibold text-text-primary"
                    >
                      Local-first privacy policy
                    </h3>
                    <p className="text-xs text-text-muted">
                      CLI, Local Studio UI, OBS watcher, MCP server, and website
                    </p>
                  </div>
                </div>

                <dl className="mt-6 divide-y divide-border-hairline border-t border-border-hairline">
                  {PRIVACY_ITEMS.map(item => (
                    <div key={item.title} className="py-4 first:pt-4 last:pb-0">
                      <dt className="text-sm font-medium text-text-primary">{item.title}</dt>
                      <dd className="mt-1.5 text-xs leading-relaxed text-text-secondary">
                        {item.body}
                      </dd>
                    </div>
                  ))}
                </dl>
              </div>

              <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-border-hairline pt-4 text-xs text-text-muted">
                <span className="inline-flex items-center gap-1.5 font-medium text-verified-text">
                  Effective December 2026
                </span>
                <a
                  href={`${GITHUB_URL}/issues`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex min-h-[44px] items-center gap-1.5 rounded-lg px-2 font-medium text-text-secondary transition-colors duration-150 hover:text-text-primary"
                >
                  <span>Privacy questions via GitHub Issues</span>
                  <ExternalLink className="h-4 w-4 shrink-0 text-text-muted" strokeWidth={1.6} aria-hidden="true" />
                </a>
              </div>
            </SpotlightCard>
          </article>

          {/* MIT License Card — neutral spotlight + collapsible verbatim text */}
          <article
            id="license"
            aria-labelledby="license-heading"
            className="min-w-0 scroll-mt-20"
          >
            <SpotlightCard
              spotlightColor="rgba(245, 244, 248, 0.08)"
              intensity={1}
              borderGlow={0.85}
              spotlightSize={320}
              className="card-lift flex h-full min-w-0 flex-col justify-between rounded-2xl p-5 sm:p-6"
            >
              <div className="min-w-0">
                <div className="flex items-center gap-3">
                  <span
                    className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-verified-border bg-verified-soft text-verified"
                    aria-hidden="true"
                  >
                    <Scale className="h-5 w-5" strokeWidth={1.6} />
                  </span>
                  <div className="min-w-0">
                    <h3
                      id="license-heading"
                      className="font-display text-base font-semibold text-text-primary"
                    >
                      MIT License
                    </h3>
                    <p className="text-xs text-text-muted">
                      Permissive open-source software — Copyright (c) 2026 kyrdevv
                    </p>
                  </div>
                </div>

                <p className="mt-5 text-sm leading-relaxed text-text-secondary">
                  Completely free and open source — zero watermarks, zero paywalls, zero usage
                  limits. Free for personal, creator, and commercial use.
                </p>

                <ul className="mt-4 space-y-2 border-t border-border-hairline pt-4">
                  {LICENSE_PERMISSIONS.map(item => (
                    <li
                      key={item}
                      className="flex items-start gap-2.5 text-xs leading-relaxed text-text-secondary"
                    >
                      <Check
                        className="mt-0.5 h-3.5 w-3.5 shrink-0 text-verified-text"
                        strokeWidth={1.75}
                        aria-hidden="true"
                      />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>

                <details className="group mt-5 rounded-xl bg-bg-base/75 p-1">
                  <summary className="flex min-h-[44px] cursor-pointer list-none items-center justify-between gap-3 rounded-lg px-3.5 py-2.5 text-xs font-medium text-text-primary transition-colors duration-150 hover:bg-bg-hover [&::-webkit-details-marker]:hidden">
                    <span>View full MIT license text</span>
                    <ChevronDown
                      className="h-4 w-4 shrink-0 text-text-muted transition-transform duration-150 ease-out group-open:rotate-180"
                      strokeWidth={1.6}
                      aria-hidden="true"
                    />
                  </summary>
                  <div className="min-w-0 border-t border-border-hairline px-3.5 py-3">
                    <pre className="max-w-full overflow-x-auto whitespace-pre-wrap font-mono text-xs leading-relaxed text-text-secondary">
                      {MIT_LICENSE_TEXT}
                    </pre>
                  </div>
                </details>
              </div>

              <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-border-hairline pt-4">
                <button
                  type="button"
                  onClick={copyLicense}
                  className="inline-flex min-h-[44px] cursor-pointer touch-manipulation items-center gap-2 rounded-lg border border-border-hover bg-bg-raised px-3.5 text-xs font-medium text-text-primary transition-[color,background-color,border-color,transform] duration-150 hover:border-border-strong hover:bg-bg-elevated"
                >
                  {copied ? (
                    <>
                      <Check className="h-4 w-4 shrink-0 text-verified-text" strokeWidth={1.75} aria-hidden="true" />
                      <span>Copied</span>
                    </>
                  ) : (
                    <>
                      <Copy className="h-4 w-4 shrink-0 text-text-secondary" strokeWidth={1.6} aria-hidden="true" />
                      <span>Copy license</span>
                    </>
                  )}
                </button>

                <a
                  href={`${GITHUB_URL}/blob/main/LICENSE`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex min-h-[44px] items-center gap-1.5 rounded-lg px-2 text-xs font-medium text-text-secondary transition-colors duration-150 hover:text-text-primary"
                >
                  <span>View LICENSE on GitHub</span>
                  <ExternalLink className="h-4 w-4 shrink-0 text-text-muted" strokeWidth={1.6} aria-hidden="true" />
                </a>
              </div>
            </SpotlightCard>
          </article>
        </div>
      </div>
    </section>
  );
}
