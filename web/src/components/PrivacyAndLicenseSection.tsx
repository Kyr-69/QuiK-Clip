import { useEffect, useRef, useState } from 'react';
import { Check, Copy, ExternalLink, Scale, Shield } from 'lucide-react';
import BlurText from '@/components/BlurText';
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
        <code className="rounded bg-bg-raised px-1.5 py-0.5 font-mono text-[11px] text-text-primary">
          yt-dlp
        </code>
        , download Whisper/YOLO model weights on first run, or explicitly opt into a custom LLM
        endpoint via{' '}
        <code className="rounded bg-bg-raised px-1.5 py-0.5 font-mono text-[11px] text-text-primary">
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
        <code className="rounded bg-bg-raised px-1.5 py-0.5 font-mono text-[11px] text-text-primary">
          quik-clip-mcp
        </code>{' '}
        over HTTP/SSE, Bearer keys and rendered media remain solely on your own infrastructure.
      </>
    )
  }
];

export function PrivacyAndLicenseSection() {
  const [copied, setCopied] = useState(false);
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
      className="border-t border-border-hairline bg-bg-base py-20"
    >
      <div className="mx-auto max-w-6xl px-6">
        <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
          <div className="min-w-0 max-w-2xl">
            <BlurText
              as="h2"
              id="privacy-section-heading"
              text="100% local privacy, MIT open source"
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
            Everything stays on your own hardware with zero tracking on this site, backed by a
            permissive MIT license for personal and commercial use.
          </p>
        </div>

        <div className="mt-10 grid gap-6 lg:grid-cols-2">
          <article
            id="privacy-policy"
            aria-labelledby="privacy-policy-heading"
            className="surface-glass-solid flex scroll-mt-20 flex-col justify-between rounded-2xl p-6"
          >
            <div>
              <div className="flex items-center gap-3">
                <span
                  className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent"
                  aria-hidden="true"
                >
                  <Shield className="h-4 w-4" strokeWidth={1.5} />
                </span>
                <div>
                  <h3
                    id="privacy-policy-heading"
                    className="font-display text-base font-semibold text-text-primary"
                  >
                    Privacy policy
                  </h3>
                  <p className="text-xs text-text-muted">CLI, Studio UI, MCP server, and website</p>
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
              <span>Effective December 2026</span>
              <a
                href={`${GITHUB_URL}/issues`}
                target="_blank"
                rel="noopener noreferrer"
                aria-label="Ask a privacy question on GitHub Issues"
                className="inline-flex items-center gap-1.5 rounded-md font-medium text-text-secondary transition-colors duration-150 hover:text-text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
              >
                <span>Privacy questions via GitHub Issues</span>
                <ExternalLink className="h-4 w-4 text-text-muted" strokeWidth={1.5} aria-hidden="true" />
              </a>
            </div>
          </article>

          <article
            id="license"
            aria-labelledby="license-heading"
            className="surface-glass-solid flex scroll-mt-20 flex-col justify-between rounded-2xl p-6"
          >
            <div>
              <div className="flex items-center gap-3">
                <span
                  className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent"
                  aria-hidden="true"
                >
                  <Scale className="h-4 w-4" strokeWidth={1.5} />
                </span>
                <div>
                  <h3
                    id="license-heading"
                    className="font-display text-base font-semibold text-text-primary"
                  >
                    MIT License
                  </h3>
                  <p className="text-xs text-text-muted">Permissive open-source software</p>
                </div>
              </div>

              <p className="mt-5 text-sm leading-relaxed text-text-secondary">
                Completely free and open source — zero watermarks, zero paywalls, zero usage
                limits. Free for personal, creator, and commercial use.
              </p>

              <pre className="mt-4 rounded-xl bg-bg-base/75 p-4 font-mono text-xs leading-relaxed text-text-secondary whitespace-pre-wrap">
                {MIT_LICENSE_TEXT}
              </pre>
            </div>

            <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-border-hairline pt-4">
              <button
                type="button"
                onClick={copyLicense}
                aria-label={copied ? 'MIT license copied to clipboard' : 'Copy MIT license text'}
                className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-border-strong bg-bg-raised px-3 text-xs font-medium text-text-primary transition-colors duration-150 hover:bg-bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
              >
                {copied ? (
                  <>
                    <Check className="h-4 w-4 text-text-primary" strokeWidth={1.5} aria-hidden="true" />
                    <span>Copied</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-4 w-4 text-text-secondary" strokeWidth={1.5} aria-hidden="true" />
                    <span>Copy license</span>
                  </>
                )}
              </button>

              <a
                href={`${GITHUB_URL}/blob/main/LICENSE`}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-md text-xs font-medium text-text-secondary transition-colors duration-150 hover:text-text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-primary"
              >
                <span>View LICENSE on GitHub</span>
                <ExternalLink className="h-4 w-4 text-text-muted" strokeWidth={1.5} aria-hidden="true" />
              </a>
            </div>
          </article>
        </div>
      </div>
    </section>
  );
}
