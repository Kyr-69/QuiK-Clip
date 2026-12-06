import { useEffect, useRef, useState } from 'react';
import { Check, Copy, ExternalLink, Scale, Shield } from 'lucide-react';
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
    title: '100% Local Processing',
    body: (
      <>
        Video decoding, Whisper transcription, YOLOv11 tracking, FFmpeg rendering, and SQLite job
        state run strictly on your device. No videos, audio, transcripts, or clips are ever
        uploaded to QuiK-Clip servers.
      </>
    )
  },
  {
    title: 'Zero Telemetry & Zero Cookies',
    body: (
      <>
        Neither QuiK-Clip nor this website collects analytics, usage metrics, tracking pixels,
        cookies, or personal accounts.
      </>
    )
  },
  {
    title: 'User-Initiated Network Requests Only',
    body: (
      <>
        Outbound connections happen only when you pass a remote VOD URL to{' '}
        <code className="rounded border border-border-hairline bg-bg-raised px-1.5 py-0.5 font-mono text-[11px] text-text-primary">
          yt-dlp
        </code>
        , download Whisper/YOLO model weights on first run, or explicitly opt into a custom LLM
        endpoint via{' '}
        <code className="rounded border border-border-hairline bg-bg-raised px-1.5 py-0.5 font-mono text-[11px] text-text-primary">
          QUIK_CLIP_LLM_BASE_URL
        </code>{' '}
        (e.g. local Ollama or your chosen provider).
      </>
    )
  },
  {
    title: 'Self-Hosted Remote MCP',
    body: (
      <>
        If you self-host{' '}
        <code className="rounded border border-border-hairline bg-bg-raised px-1.5 py-0.5 font-mono text-[11px] text-text-primary">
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
          <div className="min-w-0">
            <p className="font-mono text-xs font-medium uppercase tracking-[0.12em] text-text-muted">
              PRIVACY &amp; LICENSE
            </p>
            <h2
              id="privacy-section-heading"
              className="mt-2 min-w-0 break-words text-3xl font-semibold tracking-[-0.02em] text-text-primary"
            >
              100% local privacy. MIT open source.
            </h2>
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
            className="flex scroll-mt-20 flex-col justify-between rounded-xl border border-border-hairline bg-bg-surface p-6"
          >
            <div>
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <span
                    className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border-hairline bg-bg-raised text-accent"
                    aria-hidden="true"
                  >
                    <Shield className="h-4 w-4" strokeWidth={1.75} />
                  </span>
                  <div>
                    <h3
                      id="privacy-policy-heading"
                      className="text-base font-semibold text-text-primary"
                    >
                      Privacy Policy
                    </h3>
                    <p className="text-xs text-text-muted">CLI, Studio UI, MCP Server &amp; Website</p>
                  </div>
                </div>
              </div>

              <dl className="mt-6 space-y-4">
                {PRIVACY_ITEMS.map(item => (
                  <div
                    key={item.title}
                    className="rounded-lg border border-border-hairline bg-bg-raised/60 p-4"
                  >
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
                className="inline-flex items-center gap-1.5 rounded-md font-medium text-text-secondary transition-colors duration-150 hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40"
              >
                <span>Privacy questions via GitHub Issues</span>
                <ExternalLink className="h-3.5 w-3.5 text-text-muted" strokeWidth={1.5} aria-hidden="true" />
              </a>
            </div>
          </article>

          <article
            id="license"
            aria-labelledby="license-heading"
            className="flex scroll-mt-20 flex-col justify-between rounded-xl border border-border-hairline bg-bg-surface p-6"
          >
            <div>
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <span
                    className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border-hairline bg-bg-raised text-accent"
                    aria-hidden="true"
                  >
                    <Scale className="h-4 w-4" strokeWidth={1.75} />
                  </span>
                  <div>
                    <h3
                      id="license-heading"
                      className="text-base font-semibold text-text-primary"
                    >
                      MIT License
                    </h3>
                    <p className="text-xs text-text-muted">Permissive open-source software</p>
                  </div>
                </div>
              </div>

              <p className="mt-5 text-sm leading-relaxed text-text-secondary">
                Completely free and open source — zero watermarks, zero paywalls, zero usage
                limits. Free for personal, creator, and commercial use.
              </p>

              <pre className="mt-4 rounded-lg border border-border-hairline bg-bg-raised p-4 font-mono text-xs leading-relaxed text-text-secondary whitespace-pre-wrap">
                {MIT_LICENSE_TEXT}
              </pre>
            </div>

            <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-border-hairline pt-4">
              <button
                type="button"
                onClick={copyLicense}
                aria-label={copied ? 'MIT license copied to clipboard' : 'Copy MIT license text'}
                className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border border-border-strong bg-bg-raised px-3 text-xs font-medium text-text-primary transition-colors duration-150 hover:bg-bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40"
              >
                {copied ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-text-primary" strokeWidth={1.75} aria-hidden="true" />
                    <span>Copied</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5 text-text-secondary" strokeWidth={1.5} aria-hidden="true" />
                    <span>Copy license</span>
                  </>
                )}
              </button>

              <a
                href={`${GITHUB_URL}/blob/main/LICENSE`}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-md text-xs font-medium text-text-secondary transition-colors duration-150 hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-text-primary/40"
              >
                <span>View LICENSE on GitHub</span>
                <ExternalLink className="h-3.5 w-3.5 text-text-muted" strokeWidth={1.5} aria-hidden="true" />
              </a>
            </div>
          </article>
        </div>
      </div>
    </section>
  );
}
